#include "radio.h"
#include <stdatomic.h>
#include <inttypes.h>
#include <string.h>
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

// A fresh address and 64-bit alias per window. The alias is public and has no
// authority. It is never a registration, pairing proof or meeting receipt.
static const char *TAG = "radio";
static const ble_uuid128_t service = BLE_UUID128_INIT(
    0x10,0x39,0xfa,0xf1,0xdb,0xa4,0x0a,0xb3,0xcc,0x41,0x31,0x64,0xb0,0x9d,0x05,0xed);
static const ble_uuid128_t identity = BLE_UUID128_INIT(
    0x11,0x39,0xfa,0xf1,0xdb,0xa4,0x0a,0xb3,0xcc,0x41,0x31,0x64,0xb0,0x9d,0x05,0xed);
enum { WINDOW_MS = 45000, MAX_NEARBY = 12 };
static uint8_t alias[8];
static uint32_t deadline;
static atomic_bool running, ready, start_adv, host_returned;
static bool stopping;
static atomic_int connection = ATOMIC_VAR_INIT(BLE_HS_CONN_HANDLE_NONE);
static struct sighting {
    uint8_t id[8], count;
    uint32_t since, last;
} peers[MAX_NEARBY];

static int read_alias(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctx, void *arg) {
    if (!atomic_load(&running) || ctx->op != BLE_GATT_ACCESS_OP_READ_CHR)
        return BLE_ATT_ERR_READ_NOT_PERMITTED;
    return os_mbuf_append(ctx->om, alias, sizeof alias) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

static const struct ble_gatt_chr_def chars[] = {
    {.uuid=&identity.u, .access_cb=read_alias, .flags=BLE_GATT_CHR_F_READ}, {0}
};
static const struct ble_gatt_svc_def services[] = {
    {.type=BLE_GATT_SVC_TYPE_PRIMARY, .uuid=&service.u, .characteristics=chars}, {0}
};

// The controller supplies single legacy PDUs. Restrict parsing to our exact AD
// layout and reject duplicate callbacks within a single advertising interval.
static void sighting(const struct ble_gap_disc_desc *p) {
    if (p->length_data != 29 || p->rssi < -64 || p->rssi > 0) return;
    const uint8_t *d = p->data;
    if (memcmp(d, "\x02\x01\x06\x19\x21", 5) || memcmp(d+5, service.value, 16)) return;
    const uint8_t *id = d+21;
    if (memcmp(id, alias, 8) == 0) return;
    uint32_t now = (uint32_t)(esp_timer_get_time()/1000);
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
    if (s->count < 3 && ++s->count == 3)
        ESP_LOGI(TAG, "nearby badge, three sightings (no contact saved)");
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
        } else atomic_store(&start_adv, true);
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        atomic_store(&connection, BLE_HS_CONN_HANDLE_NONE);
        atomic_store(&start_adv, true);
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

bool radio_clear_idle(void) {
    if (radio_active()) return false;
    memset(alias, 0, sizeof alias);
    memset(peers, 0, sizeof peers);
    return true;
}

void radio_find(uint32_t now) {
    if (radio_active()) return;
    memset(peers, 0, sizeof peers);
    stopping=false;
    atomic_store(&ready, false);
    atomic_store(&start_adv, false);
    atomic_store(&host_returned, false);
    atomic_store(&connection, BLE_HS_CONN_HANDLE_NONE);
    if (nimble_port_init() != ESP_OK) { ESP_LOGE(TAG, "BLE init failed"); return; }
    esp_fill_random(alias, sizeof alias);
    ESP_LOGI(TAG, "window %02x%02x%02x%02x%02x%02x%02x%02x", alias[0], alias[1],
             alias[2], alias[3], alias[4], alias[5], alias[6], alias[7]);
    ble_hs_cfg.sync_cb=synced;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    if (ble_gatts_count_cfg(services) || ble_gatts_add_svcs(services)) {
        ESP_LOGE(TAG, "discovery service unavailable");
        nimble_port_deinit();
        return;
    }
    deadline=now+WINDOW_MS;
    atomic_store(&running, true);
    nimble_port_freertos_init(host);
}

void radio_tick(uint32_t now) {
    if (!radio_active()) return;
    if (stopping) {
        if (!atomic_load(&host_returned)) return;
        int rc=nimble_port_deinit();
        atomic_store(&running, false);
        ESP_LOGI(TAG, "discovery ended, deinit %d", rc);
        return;
    }
    int32_t left=(int32_t)(deadline-now);
    if (left<=0) {
        if (ble_gap_disc_active()) ble_gap_disc_cancel();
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
        .conn_mode=BLE_GAP_CONN_MODE_UND, .disc_mode=BLE_GAP_DISC_MODE_GEN,
        .itvl_min=480, .itvl_max=640
    };
    int rc=ble_gap_adv_set_data(ad,sizeof ad);
    if (!rc) rc=ble_gap_adv_start(BLE_OWN_ADDR_RANDOM, NULL, left, &adv, gap_event,NULL);
    if (rc) { ESP_LOGE(TAG, "advertising error %d", rc); deadline=now; return; }
    if (!ble_gap_disc_active()) {
        const struct ble_gap_disc_params scan={.passive=1, .itvl=480, .window=96};
        rc=ble_gap_disc(BLE_OWN_ADDR_RANDOM, left, &scan, gap_event,NULL);
        if (rc) { ESP_LOGE(TAG, "scan error %d", rc); deadline=now; return; }
    }
    ESP_LOGI(TAG, "discovery active %d ms", (int)left);
}
