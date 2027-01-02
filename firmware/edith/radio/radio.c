#include "radio.h"
#include "scout.h"
#include "freertos/FreeRTOS.h"
#include "fleet_wifi.h"
#include "peer_link.h"
#include "../pair/edith_pair.h"
#include <stdatomic.h>
#include <inttypes.h>
#include <string.h>
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "host/ble_hs.h"
#include "host/ble_sm.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#if !CONFIG_BT_NIMBLE_SM_SC || defined(CONFIG_BT_NIMBLE_SM_LEGACY) || defined(CONFIG_BT_NIMBLE_SM_SC_DEBUG_KEYS)
#error "Configure a fresh build with sdkconfig.defaults for BLE Secure Connections"
#endif

// A fresh address and 64-bit alias per window. The alias is public and has no
// authority. It is never a registration, pairing proof or meeting receipt.
static const char *TAG = "radio";
static const ble_uuid128_t service = BLE_UUID128_INIT(
    0x10,0x39,0xfa,0xf1,0xdb,0xa4,0x0a,0xb3,0xcc,0x41,0x31,0x64,0xb0,0x9d,0x05,0xed);
static const ble_uuid128_t identity = BLE_UUID128_INIT(
    0x11,0x39,0xfa,0xf1,0xdb,0xa4,0x0a,0xb3,0xcc,0x41,0x31,0x64,0xb0,0x9d,0x05,0xed);
static const ble_uuid128_t proof = BLE_UUID128_INIT(
    0x12,0x39,0xfa,0xf1,0xdb,0xa4,0x0a,0xb3,0xcc,0x41,0x31,0x64,0xb0,0x9d,0x05,0xed);
enum { WINDOW_MS = 45000, MAX_NEARBY = 12 };
static uint8_t alias[8];
static uint32_t deadline, lease_end, sample_end;
static bool background;
static scout_t sample;
static portMUX_TYPE sample_lock = portMUX_INITIALIZER_UNLOCKED;
static atomic_bool running, ready, start_adv, host_returned;
static bool stopping;
static atomic_int connection = ATOMIC_VAR_INIT(BLE_HS_CONN_HANDLE_NONE);
// Only the host task touches the live ticket after radio_find, until it exits.
static edl_t trial;
static edl_role_t role;
static atomic_bool verified, failed;
static bool connecting, passkey_used, showing_result;
static uint16_t proof_handle;
// Only the badge loop owns the meeting. The BLE host exchanges one monotonic
// decision in each direction on the verified connection. No USB approval path.
static meet_flow_t flow;
static bool meeting, coexist, nearby, holding;
static uint32_t next_sample;
static atomic_uint last_vote;
static bool (*persist)(void);
static uint16_t match_code;
static uint32_t next_poll;
static atomic_bool polling;
static atomic_uchar local_vote, peer_vote;
enum { VOTE_FRAME = 0x35 };
static int gap_event(struct ble_gap_event *event, void *arg);
static struct sighting {
    uint8_t id[8], count;
    uint32_t since, last;
} peers[MAX_NEARBY];

static int read_alias(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctx, void *arg) {
    if (!atomic_load(&running) || ctx->op != BLE_GATT_ACCESS_OP_READ_CHR)
        return BLE_ATT_ERR_READ_NOT_PERMITTED;
    return os_mbuf_append(ctx->om, alias, sizeof alias) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

static void fail_trial(void) {
    if ((meeting || !atomic_load(&verified)) && !atomic_exchange(&failed, true) && !atomic_load(&verified))
        ESP_LOGW(TAG, "link unconfirmed");
}

static bool secure(uint16_t conn) {
    struct ble_gap_conn_desc desc;
    return role && !atomic_load(&failed) && atomic_load(&connection) == conn &&
           ble_gap_conn_find(conn, &desc) == 0 && desc.sec_state.encrypted &&
           desc.sec_state.authenticated && desc.sec_state.key_size == 16;
}

static void complete(void) {
    if (edl_done(&trial) && !atomic_load(&failed)) {
        atomic_store(&verified, true);
        ESP_LOGI(TAG, "peer verified");
    }
}

static bool receive(struct os_mbuf *om) {
    uint8_t token[EDL_PROOF];
    return om && OS_MBUF_PKTLEN(om) == sizeof token &&
           os_mbuf_copydata(om, 0, sizeof token, token) == 0 &&
           edl_receive(&trial, token, sizeof token);
}

static bool receive_vote(struct os_mbuf *om) {
    uint8_t vote[2];
    if (!om || OS_MBUF_PKTLEN(om) != sizeof vote ||
        os_mbuf_copydata(om, 0, sizeof vote, vote) || vote[0] != VOTE_FRAME ||
        !meet_vote_valid(atomic_load(&peer_vote), vote[1], atomic_load(&local_vote))) return false;
    atomic_store(&peer_vote, vote[1]);
    atomic_store(&last_vote, (uint32_t)(esp_timer_get_time() / 1000));
    return true;
}

static int access_proof(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctx, void *arg) {
    if (role != EDL_PERIPHERAL || !secure(conn)) return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    if (meeting && atomic_load(&verified)) {
        uint8_t vote[] = {VOTE_FRAME, atomic_load(&local_vote)};
        if (ctx->op == BLE_GATT_ACCESS_OP_WRITE_CHR && receive_vote(ctx->om)) return 0;
        if (ctx->op == BLE_GATT_ACCESS_OP_READ_CHR && !os_mbuf_append(ctx->om, vote, sizeof vote)) return 0;
        fail_trial();
        return BLE_ATT_ERR_UNLIKELY;
    }
    if (ctx->op == BLE_GATT_ACCESS_OP_WRITE_CHR && receive(ctx->om)) {
        complete();
        return 0;
    }
    if (ctx->op == BLE_GATT_ACCESS_OP_READ_CHR && edl_out(&trial) &&
        !os_mbuf_append(ctx->om, edl_out(&trial), EDL_PROOF) && edl_sent(&trial)) return 0;
    fail_trial();
    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_chr_def chars[] = {
    {.uuid=&identity.u, .access_cb=read_alias, .flags=BLE_GATT_CHR_F_READ},
    {.uuid=&proof.u, .access_cb=access_proof, .min_key_size=16,
     .flags=BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_READ_AUTHEN |
            BLE_GATT_CHR_F_WRITE_AUTHEN | BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_WRITE_ENC}, {0}
};
static const struct ble_gatt_svc_def services[] = {
    {.type=BLE_GATT_SVC_TYPE_PRIMARY, .uuid=&service.u, .characteristics=chars}, {0}
};

static int read_vote(uint16_t conn, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    if (error->status || !secure(conn) || !attr || !receive_vote(attr->om)) fail_trial();
    atomic_store(&polling, false);
    return 0;
}

static int wrote_vote(uint16_t conn, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    if (error->status || !secure(conn) || ble_gattc_read(conn, proof_handle, read_vote, NULL))
        fail_trial();
    return 0;
}

static int wrote(uint16_t conn, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg);

static bool send_proof(uint16_t conn) {
    const uint8_t *out = edl_out(&trial);
    return out && !ble_gattc_write_flat(conn, proof_handle, out, EDL_PROOF, wrote, NULL);
}

static int read_proof(uint16_t conn, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    if (error->status || !secure(conn) || !attr || !receive(attr->om) || !send_proof(conn))
        fail_trial();
    return 0;
}

static int wrote(uint16_t conn, const struct ble_gatt_error *error, struct ble_gatt_attr *attr, void *arg) {
    if (error->status || !secure(conn) || !edl_sent(&trial)) fail_trial();
    else if (edl_done(&trial)) complete();
    else if (ble_gattc_read(conn, proof_handle, read_proof, NULL)) fail_trial();
    return 0;
}

static int found(uint16_t conn, const struct ble_gatt_error *error,
                 const struct ble_gatt_chr *chr, void *arg) {
    if (!secure(conn)) fail_trial();
    else if (!error->status && chr && !proof_handle) proof_handle = chr->val_handle;
    else if (error->status != BLE_HS_EDONE || !proof_handle || !send_proof(conn)) fail_trial();
    return 0;
}

// The controller supplies single legacy PDUs. Restrict parsing to our exact AD
// layout and reject duplicate callbacks within a single advertising interval.
static void sighting(const struct ble_gap_disc_desc *p) {
    if (p->length_data != 29 || p->rssi < -64 || p->rssi > 0) return;
    const uint8_t *d = p->data;
    if (memcmp(d, "\x02\x01\x06\x19\x21", 5) || memcmp(d+5, service.value, 16)) return;
    const uint8_t *id = d+21;
    if (role == EDL_CENTRAL) {
        if (connecting || memcmp(id, trial.alias, 8)) return;
    } else if (memcmp(id, alias, 8) == 0) return;
    uint32_t now = (uint32_t)(esp_timer_get_time()/1000);
    if (background) {
        portENTER_CRITICAL(&sample_lock);
        scout_seen(&sample, id, p->rssi, now);
        portEXIT_CRITICAL(&sample_lock);
        return;
    }
    struct sighting *s = NULL;
    for (size_t i=0; i<MAX_NEARBY; i++) {
        struct sighting *v = &peers[i];
        if (v->count && !memcmp(v->id, id, 8)) { s=v; break; }
        if (!s && (!v->count || now-v->last > 8000)) s=v;
    }
    if (!s) return;
    if (!s->count || memcmp(s->id, id, 8) || now-s->since > 8000) {
        memcpy(s->id, id, 8);
        s->count=0;
        s->since=now;
    } else if (now-s->last < 150) return;
    s->last=now;
    if (s->count < 3 && ++s->count == 3) {
        ESP_LOGI(TAG, "nearby badge, three sightings (no contact saved)");
        if (role == EDL_CENTRAL) {
            connecting = true;
            const struct ble_gap_conn_params params = {
                .scan_itvl=48, .scan_window=48, .itvl_min=12, .itvl_max=16,
                .supervision_timeout=300, .max_ce_len=0x100
            };
            if (ble_gap_disc_cancel() ||
                ble_gap_connect(BLE_OWN_ADDR_RANDOM, &p->addr, 6000, &params, gap_event, NULL))
                fail_trial();
        }
    }
}

static int gap_event(struct ble_gap_event *event, void *arg) {
    switch (event->type) {
    case BLE_GAP_EVENT_DISC:
        sighting(&event->disc);
        break;
    case BLE_GAP_EVENT_CONNECT:
        if (!event->connect.status) {
            atomic_store(&connection, event->connect.conn_handle);
            ESP_LOGI(TAG, "discovery link open");
            if (role == EDL_CENTRAL && ble_gap_security_initiate(event->connect.conn_handle))
                fail_trial();
        } else if (role) fail_trial();
        else atomic_store(&start_adv, true);
        break;
    case BLE_GAP_EVENT_PASSKEY_ACTION:
        if (role) {
            struct ble_sm_io io = {.action=event->passkey.params.action, .passkey=trial.passkey};
            uint8_t expected = role == EDL_CENTRAL ? BLE_SM_IOACT_INPUT : BLE_SM_IOACT_DISP;
            if (passkey_used || io.action != expected || atomic_load(&failed)) fail_trial();
            else {
                passkey_used = true;
                if (ble_sm_inject_io(event->passkey.conn_handle, &io)) fail_trial();
            }
        }
        break;
    case BLE_GAP_EVENT_ENC_CHANGE:
        if (role) {
            uint16_t conn = event->enc_change.conn_handle;
            if (event->enc_change.status || !passkey_used || !secure(conn) ||
                !edl_secure(&trial, true, true, 16)) fail_trial();
            else if (role == EDL_CENTRAL &&
                     ble_gattc_disc_chrs_by_uuid(conn, 1, UINT16_MAX, &proof.u, found, NULL))
                fail_trial();
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        atomic_store(&connection, BLE_HS_CONN_HANDLE_NONE);
        if (role) fail_trial();
        else atomic_store(&start_adv, true);
        ESP_LOGI(TAG, "discovery link closed");
        break;
    default: break;
    }
    return 0;
}

static void synced(void) {
    ble_addr_t address;
    int rc = ble_hs_id_gen_rnd(0, &address);
    if (!rc) rc = ble_hs_id_set_rnd(address.val);
    if (rc) { ESP_LOGE(TAG, "private address unavailable (%d)", rc); return; }
    atomic_store(&ready, true);
    atomic_store(&start_adv, true);
}

static void host(void *arg) {
    nimble_port_run();
    atomic_store(&host_returned, true);
    nimble_port_freertos_deinit();
}

bool radio_active(void) { return atomic_load(&running); }
bool radio_verified(void) { return radio_active() && atomic_load(&verified); }

meet_view_t radio_meeting(void) { return flow.view; }

bool radio_arm(char side, const char *ticket, uint32_t now, bool meet, bool (*save)(void)) {
    if (radio_active() || !edl_arm(&trial, side, ticket, now)) return false;
    meeting = meet;
    persist = save;
    return true;
}

bool radio_clear_idle(void) {
    if (radio_active()) return false;
    edl_clear(&trial);
    meeting = false;
    persist = NULL;
    match_code = 0;
    flow = (meet_flow_t){0};
    memset(alias, 0, sizeof alias);
    memset(peers, 0, sizeof peers);
    return true;
}

bool radio_coexist(void) { return coexist && radio_active(); }

bool radio_near(uint32_t now) {
    int conn = atomic_load(&connection);
    if (!radio_coexist() || !radio_verified() || atomic_load(&failed) || stopping ||
        conn == BLE_HS_CONN_HANDLE_NONE || (int32_t)(now - atomic_load(&last_vote)) > 1000) return false;
    if ((int32_t)(now - next_sample) >= 0) {
        int8_t rssi;
        nearby = !ble_gap_conn_rssi((uint16_t)conn, &rssi) && rssi >= -75 && rssi < 0;
        next_sample = now + 500;
    }
    return nearby;
}

void radio_hold(uint32_t now, bool active) {
    if (!radio_coexist() || flow.view.state != MEET_SAVED || stopping) return;
    if (active) deadline = now + 2500;
    else if (holding) deadline = now + 300;
    holding = active;
}

static void start_window(uint32_t now, bool memory, const uint8_t *token) {
    if (radio_active()) return;
    background = token != NULL;
    coexist = background || (memory && meeting && persist);
    nearby = holding = false;
    next_sample = now;
    atomic_store(&last_vote, now - 2000);
    if (!coexist) fleet_pause();
    memset(peers, 0, sizeof peers);
    stopping=false;
    atomic_store(&ready, false);
    atomic_store(&start_adv, false);
    atomic_store(&host_returned, false);
    atomic_store(&connection, BLE_HS_CONN_HANDLE_NONE);
    atomic_store(&failed, false);
    atomic_store(&verified, false);
    connecting = passkey_used = showing_result = false;
    proof_handle = 0;
    role = edl_begin(&trial, now);
    meeting = meeting && role != EDL_NONE;
    match_code = meeting ? edp_code(trial.proof[0]) : 0;
    atomic_store(&polling, false);
    atomic_store(&local_vote, 0);
    atomic_store(&peer_vote, 0);
    if (nimble_port_init() != ESP_OK) {
        edl_clear(&trial);
        ESP_LOGE(TAG, "BLE init failed");
        return;
    }
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_sc_only = 1;
    ble_hs_cfg.sm_bonding = 0;
    ble_hs_cfg.sm_mitm = role != EDL_NONE;
    ble_hs_cfg.sm_io_cap = role == EDL_CENTRAL ? BLE_HS_IO_KEYBOARD_ONLY :
                           role == EDL_PERIPHERAL ? BLE_HS_IO_DISPLAY_ONLY : BLE_HS_IO_NO_INPUT_OUTPUT;
    if (background) {
        memcpy(alias, token, sizeof alias);
        memset(&sample, 0, sizeof sample);
        sample_end = now + 5000;
    } else esp_fill_random(alias, sizeof alias);
    if (role == EDL_PERIPHERAL) memcpy(alias, trial.alias, sizeof alias);
    if (!background) ESP_LOGI(TAG, "window %02x%02x%02x%02x%02x%02x%02x%02x", alias[0], alias[1],
             alias[2], alias[3], alias[4], alias[5], alias[6], alias[7]);
    ble_hs_cfg.sync_cb=synced;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    if (ble_gatts_count_cfg(services) || ble_gatts_add_svcs(services)) {
        ESP_LOGE(TAG, "discovery service unavailable");
        nimble_port_deinit();
        edl_clear(&trial);
        return;
    }
    deadline=now+(background ? 120000u : WINDOW_MS);
    atomic_store(&running, true);
    nimble_port_freertos_init(host);
}

void radio_find(uint32_t now, bool memory) { start_window(now, memory, NULL); }

bool radio_background(void) { return radio_active() && background; }

void radio_scout_stop(uint32_t now) {
    if (radio_background()) deadline = lease_end = now;
}

void radio_scout(uint32_t now, const char *token) {
    uint8_t id[8];
    if (!scout_parse(token, id) || trial.role != EDL_NONE || meeting) return;
    if (radio_active() && !background) return;
    if (radio_background() && memcmp(id, alias, 8)) {
        radio_scout_stop(now); // next lease starts with a new address
        return;
    }
    lease_end = now + 12000;
    start_window(now, false, id);
}

bool radio_report(uint32_t now, uint8_t *output) {
    if (!radio_background() || stopping || (int32_t)(now - sample_end) < 0 ||
        (int32_t)(now - lease_end) >= 0 || (int32_t)(now - deadline) >= 0) return false;
    sample_end = now + 5000;
    portENTER_CRITICAL(&sample_lock);
    bool ok = scout_best(&sample, output + 12, now);
    portEXIT_CRITICAL(&sample_lock);
    if (!ok) return false;
    memcpy(output, "NEAR", 4);
    memcpy(output + 4, alias, 8);
    return true;
}

static void meeting_tick(uint32_t now, bool plus, bool minus) {
    if (flow.view.state == MEET_IDLE) {
        meet_start(&flow, now, match_code);
        flow.persist = persist;
        flow.view.durable = persist != NULL;
        next_poll = now;
        // Reserve a full approval window and a full undo window even after
        // slow discovery. The signed assignment must outlive both.
        deadline = now + 65000;
        plus = minus = false;
    }
    int conn = atomic_load(&connection);
    bool live = conn != BLE_HS_CONN_HANDLE_NONE && !atomic_load(&failed);
    meet_step(&flow, now, atomic_load(&peer_vote), live, plus, minus);
    atomic_store(&local_vote, flow.local);
    if (meet_terminal(&flow) && !showing_result) {
        showing_result = true;
        deadline = now + 2500;
    }
    if (live && role == EDL_CENTRAL && (int32_t)(now - next_poll) >= 0 &&
        !atomic_exchange(&polling, true)) {
        uint8_t vote[] = {VOTE_FRAME, flow.local};
        next_poll = now + 160;
        if (ble_gattc_write_flat(conn, proof_handle, vote, sizeof vote, wrote_vote, NULL)) fail_trial();
    }
}

void radio_tick(uint32_t now, bool plus, bool minus) {
    if (!radio_active()) {
        edl_expire(&trial, now);
        return;
    }
    if (stopping) {
        if (!atomic_load(&host_returned)) return;
        int rc=nimble_port_deinit();
        atomic_store(&running, false);
        radio_clear_idle();
        ESP_LOGI(TAG, "discovery ended, deinit %d", rc);
        return;
    }
    if (meeting && atomic_load(&verified) && (int32_t)(deadline - now) > 0) {
        meeting_tick(now, plus, minus);
    } else if (!showing_result && (atomic_load(&failed) || atomic_load(&verified))) {
        showing_result = true;
        uint32_t hold = atomic_load(&verified) ? 5000 : 0;
        if ((int32_t)(deadline - now) > (int32_t)hold) deadline = now + hold;
    }
    if (background && (int32_t)(now - lease_end) >= 0) deadline = now;
    int32_t left=(int32_t)(deadline-now);
    if (left<=0) {
        if (ble_gap_disc_active()) ble_gap_disc_cancel();
        if (ble_gap_conn_active()) ble_gap_conn_cancel();
        if (ble_gap_adv_active()) ble_gap_adv_stop();
        int link=atomic_load(&connection);
        if (link!=BLE_HS_CONN_HANDLE_NONE && left > -1500) {
            ble_gap_terminate(link, BLE_ERR_REM_USER_CONN_TERM);
            return;
        }
        if (!atomic_load(&host_returned) && nimble_port_stop()!=0) {
            ESP_LOGE(TAG, "BLE stop deferred");
            deadline=now+1000;
            return;
        }
        // Give the host task a chance to exit before tearing down its resources.
        stopping=true;
        return;
    }
    if (!atomic_load(&ready) || !atomic_exchange(&start_adv, false)) return;
    uint8_t ad[29]={2,1,6,25,0x21};
    memcpy(ad+5,service.value,16);
    memcpy(ad+21,alias,8);
    const struct ble_gap_adv_params adv = {
        .conn_mode=background ? BLE_GAP_CONN_MODE_NON : BLE_GAP_CONN_MODE_UND, .disc_mode=BLE_GAP_DISC_MODE_GEN,
        .itvl_min=role == EDL_PERIPHERAL ? 160 : 480, .itvl_max=role == EDL_PERIPHERAL ? 200 : 640
    };
    int rc=0;
    if (role != EDL_CENTRAL) {
        rc=ble_gap_adv_set_data(ad,sizeof ad);
        if (!rc) rc=ble_gap_adv_start(BLE_OWN_ADDR_RANDOM, NULL, left, &adv, gap_event,NULL);
    }
    if (rc) { ESP_LOGE(TAG, "advertising error %d", rc); deadline=now; return; }
    if (role != EDL_PERIPHERAL && !ble_gap_disc_active()) {
        const struct ble_gap_disc_params scan={.passive=1, .itvl=480,
            .window=role == EDL_CENTRAL ? 320 : background ? 160 : 96};
        rc=ble_gap_disc(BLE_OWN_ADDR_RANDOM, left, &scan, gap_event,NULL);
        if (rc) { ESP_LOGE(TAG, "scan error %d", rc); deadline=now; return; }
    }
    ESP_LOGI(TAG, "discovery active %d ms", (int)left);
}
