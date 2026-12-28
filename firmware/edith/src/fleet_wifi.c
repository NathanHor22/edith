#include "fleet_wifi.h"
#include "update.h"
#include "qa_link.h"

#ifndef EDITH_ENROLLED
void fleet_snapshot(recovery_wifi_t *out) { *out = (recovery_wifi_t){0}; }
void fleet_pause(void) {}
void fleet_tick(uint32_t now, bool busy, uint32_t assignment_ms) {
    (void)now; (void)busy; (void)assignment_ms;
}
#else
#include "assignment.h"
#include "edith_question.h"
#include "fleet_policy.h"
#include "power.h"
#include "venue_protocol.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "lwip/sockets.h"
#include "mbedtls/constant_time.h"
#include "mbedtls/gcm.h"
#include "mbedtls/md.h"
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

// Only the badge loop owns this station. Callbacks set flags, never join,
// block the UI waiting for a DHCP lease or touch the USB/session buffers.
enum { PORT = 39338, ONLINE = 1, LOST = 2 };
static atomic_int events;
static const uint8_t *root, *boot_seed;
static uint64_t serial;
static char challenge[33];
static int64_t until;
static struct {
    wifi_config_t wifi;
    fleet_policy_t policy;
    int64_t poll;
    uint32_t initial_view;
    bool armed_once;
    char recovery_seed[33];
    uint8_t request[32], response[32], last[8];
    uint8_t voice_in[32], voice_out[32];
} session;
static esp_netif_t *station;
static esp_event_handler_instance_t on_loss, on_ip;
static bool initialized, started;
static int fd = -1;
static char address[16];

static void hex(const uint8_t *src, size_t n, char *dst) {
    static const char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        *dst++ = digits[src[i] >> 4];
        *dst++ = digits[src[i] & 15];
    }
    *dst = 0;
}

static bool decode(const char *s, size_t n, uint8_t *out, size_t min, size_t max) {
    const char *digits = "0123456789abcdef";
    if (n < min * 2 || n > max * 2 || n % 2 || strspn(s, digits) != n) return false;
    for (size_t i = 0; i < n; i += 2) {
        uint8_t x = (strchr(digits, s[i]) - digits) * 16 + (strchr(digits, s[i+1]) - digits);
        if (!x) return false;
        *out++ = x;
    }
    return true;
}

static bool sign(const uint8_t *key, const void *p, size_t n, uint8_t digest[32]) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return md && !mbedtls_md_hmac(md, key, 32, p, n, digest);
}

void fleet_init(const uint8_t key[32], const uint8_t seed[16]) {
    root = key;
    boot_seed = seed;
}

static void event(void *ctx, esp_event_base_t base, int32_t id, void *data) {
    (void)ctx; (void)id; (void)data;
    atomic_fetch_or(&events, base == IP_EVENT ? ONLINE : LOST);
}

void fleet_pause(void) {
    qa_close();
#ifdef EDITH_UPDATES
    update_abort();
#endif
    if (fd >= 0) close(fd);
    fd = -1;
    address[0] = 0;
    if (on_loss) esp_event_handler_instance_unregister(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, on_loss);
    if (on_ip) esp_event_handler_instance_unregister(IP_EVENT, IP_EVENT_STA_GOT_IP, on_ip);
    on_loss = on_ip = NULL;
    if (started) {
        esp_wifi_disconnect();
        esp_wifi_stop();
    }
    if (station) esp_netif_destroy_default_wifi(station);
    if (initialized) esp_wifi_deinit();
    station = NULL;
    started = initialized = false;
    if (session.policy.expires) fleet_stop(&session.policy, esp_timer_get_time());
}

void fleet_clear(void) {
    if (session.policy.recovery_until) edith_question_suspend_recovery();
    fleet_pause();
    venue_erase(&session, sizeof session);
    venue_erase(challenge, sizeof challenge);
    until = 0;
}

// Main loop only, when an authenticated Q&A offer is accepted. The normal
// JOIN command and health-only rest sessions never authorize persistence.
void fleet_snapshot(recovery_wifi_t *out) {
    venue_erase(out, sizeof *out);
    if (!session.recovery_seed[0] || session.policy.recovery_until || session.policy.rest) return;
    memcpy(out->ssid, session.wifi.sta.ssid, sizeof out->ssid);
    memcpy(out->password, session.wifi.sta.password, sizeof out->password);
    memcpy(out->seed, session.recovery_seed, sizeof out->seed);
    out->channel = session.wifi.sta.channel;
}

static bool voice_keys(const char *seed, uint8_t in[32], uint8_t out[32]) {
    char message[64];
    int n = snprintf(message, sizeof message, "edith-voice-in-v1\n%s", seed);
    bool ok = sign(root, message, n, in);
    n = snprintf(message, sizeof message, "edith-voice-out-v1\n%s", seed);
    ok = ok && sign(root, message, n, out);
    venue_erase(message, sizeof message);
    return ok;
}

void fleet_resume_pending(void) {
    recovery_wifi_t saved;
    if (!assignment_voice() || session.policy.expires || !recovery_claim_wifi(&saved)) return;
    // Restore only the request/response keys for the original Q&A bridge.
    // No name display, health counters, update keys or new recording grant.
    if (voice_keys(saved.seed, session.voice_in, session.voice_out)) {
        session.wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
        session.wifi.sta.pmf_cfg.capable = true;
        memcpy(session.wifi.sta.ssid, saved.ssid, sizeof saved.ssid);
        memcpy(session.wifi.sta.password, saved.password, sizeof saved.password);
        // 0.45 left this byte unused. Unknown values request a normal scan.
        if (saved.channel >= 1 && saved.channel <= 13) session.wifi.sta.channel = saved.channel;
        fleet_recover(&session.policy, esp_timer_get_time(), saved.remaining_ms);
    } else fleet_clear();
    venue_erase(&saved, sizeof saved);
}

static bool start_station(void) {
    esp_err_t result = esp_netif_init();
    if (result != ESP_OK && result != ESP_ERR_INVALID_STATE) return false;
    result = esp_event_loop_create_default();
    if (result != ESP_OK && result != ESP_ERR_INVALID_STATE) return false;
    wifi_mode_t mode;
    if (esp_wifi_get_mode(&mode) != ESP_ERR_WIFI_NOT_INIT) return false;
    esp_log_level_set("wifi", ESP_LOG_ERROR);
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    init.nvs_enable = false;
    if (esp_wifi_init(&init) != ESP_OK) return false;
    initialized = true;
    atomic_store(&events, 0);
    const esp_netif_config_t net = ESP_NETIF_DEFAULT_WIFI_STA();
    station = esp_netif_new(&net);
    if (!station || esp_netif_attach_wifi_station(station) != ESP_OK ||
        esp_wifi_set_default_wifi_sta_handlers() != ESP_OK ||
        esp_event_handler_instance_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED,
                                            event, NULL, &on_loss) != ESP_OK ||
        esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                            event, NULL, &on_ip) != ESP_OK ||
        esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_STA, &session.wifi) != ESP_OK ||
        esp_wifi_start() != ESP_OK) return false;
    started = true;
    return esp_wifi_set_ps(WIFI_PS_MIN_MODEM) == ESP_OK && esp_wifi_connect() == ESP_OK;
}

static bool listen_station(void) {
    esp_netif_ip_info_t info;
    if (esp_netif_get_ip_info(station, &info) != ESP_OK || !info.ip.addr) return false;
    // Receive link-local address resolution during the short wake window.
    // After two misses return to modem sleep and the normal outage policy.
    if (((session.policy.expected_poll && session.policy.backoff < 2) ||
         (session.policy.recovery_until && session.policy.attempts == 1)) &&
        esp_wifi_set_ps(WIFI_PS_NONE) != ESP_OK) return false;
    // A channel hint starts the next scan here without pinning a BSSID.
    // Only an opted-in pending question can carry it across a restart.
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) session.wifi.sta.channel = ap.primary;
    snprintf(address, sizeof address, IPSTR, IP2STR(&info.ip));
    if (session.policy.recovery_until) return true; // no health or update socket after restart
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(PORT),
                                .sin_addr.s_addr = info.ip.addr};
    fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    return fd >= 0 && !bind(fd, (struct sockaddr *)&local, sizeof local);
}

// Read at most one datagram per tick. No remote configuration, commands,
// names or meeting records. Only authenticated polls can postpone idle sleep.
static bool answer(uint32_t now) {
    struct sockaddr_in peer;
    socklen_t peer_size = sizeof peer;
    uint8_t packet[53], expected[32];
    int got = recvfrom(fd, packet, sizeof packet, MSG_DONTWAIT,
                       (struct sockaddr *)&peer, &peer_size);
    if (got != 52) return false;
    bool trace = !memcmp(packet, "E39?", 4);
    if ((!trace && memcmp(packet, "E38?", 4)) ||
        memcmp(packet + 4, session.last, 8) <= 0 ||
        !sign(session.request, packet, 20, expected) ||
        mbedtls_ct_memcmp(expected, packet + 20, 32)) return false;
    // A strictly increasing big-endian sequence makes the first 12 nonce
    // bytes unique under this session's response key, even after a nap.
    memcpy(session.last, packet + 4, 8);
    char nonce[33], body[256];
    hex(packet + 4, 16, nonce);
    if (!assignment_report(nonce, now, body)) return false;
    uint8_t reply[256 + 16];
    size_t n = strlen(body);
    if (trace) {
        // Only the encrypted extension carries usage counters. A 038
        // bridge still gets the original signed health record unchanged.
        const fleet_policy_t *p = &session.policy;
        int64_t t = esp_timer_get_time();
        uint32_t counters[] = {
            htonl((uint32_t)((t - p->begin) / 1000)), htonl(fleet_active_ms(p, t)),
            htonl(power_view_ms() - session.initial_view), htonl(power_host_absent_ms(now)),
            htonl(p->attempts), htonl(p->faults), htonl(p->join_ms), htonl(power_scaling())
        };
        if (n + sizeof counters > sizeof body) return false;
        memcpy(body + n, counters, sizeof counters);
        n += sizeof counters;
    }
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int r = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, session.response, 256);
    if (!r) r = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, n,
        packet + 4, 12, packet, 52, (uint8_t *)body, reply, 16, reply + n);
    mbedtls_gcm_free(&ctx);
    venue_erase(body, sizeof body);
    return !r && sendto(fd, reply, n + 16, 0, (struct sockaddr *)&peer, peer_size) == (int)n + 16;
}

void fleet_tick(uint32_t now, bool busy, uint32_t assignment_ms) {
    int64_t t = esp_timer_get_time();
    if (until && until <= t) {
        until = 0;
        venue_erase(challenge, sizeof challenge);
    }
    fleet_policy_t *p = &session.policy;
    if (!p->expires) return;
    if (p->recovery_until ? fleet_recovery_done(p, t, recovery_pending() != NULL, qa_draining())
                          : t >= p->expires) {
        fleet_clear();
        return;
    }
    if (busy) {
        if (initialized) fleet_pause();
        return;
    }
    if (t < p->wake) return;
    if (!initialized) {
        fleet_start(p, t);
        if (start_station()) return;
    } else if (p->nap) {
        if (t >= p->nap) fleet_pause();
        return;
    } else if (!(atomic_load(&events) & LOST) && t < p->deadline) {
        if (!address[0]) {
            if (!(atomic_load(&events) & ONLINE)) return;
            if (listen_station()) {
                fleet_joined(p, esp_timer_get_time());
                return;
            }
        } else {
            if (p->recovery_until) {
                if (fleet_sleep_due(p, t)) {
                    if (esp_wifi_set_ps(WIFI_PS_MIN_MODEM) != ESP_OK) {
                        fleet_pause();
                        return;
                    }
                    p->awake_until = 0;
                }
                if (qa_tick(address, assignment_voice(), (uint64_t)p->expires / 1000,
                            session.voice_in, session.voice_out, true))
                    fleet_answered(p, esp_timer_get_time());
                return;
            }
            if (!p->rest && !update_locked()) {
                uint64_t end = (uint64_t)p->expires / 1000;
                uint64_t returned = (uint64_t)t / 1000 + assignment_ms;
                if (qa_tick(address, assignment_ms ? assignment_voice() : NULL,
                            returned < end ? returned : end, session.voice_in, session.voice_out, false))
                    fleet_answered(p, esp_timer_get_time());
            }
            if (t < session.poll) return;
            session.poll = t + 50000;
            if (answer(now)) fleet_answered(p, esp_timer_get_time());
            return;
        }
    }
    // Loss, failed association or a silent controller. Release Wi-Fi during
    // exponential backoff. Only a verified poll resets the failure count.
    if (!address[0]) session.wifi.sta.channel = 0;
    fleet_pause();
    fleet_retry(p, esp_timer_get_time(), esp_random());
}

// Trusted USB only. The boot seed and counter survive session cleanup.
// A failed provision consumes the challenge but preserves the previous link.
static bool configure(const char *args, bool resume) {
    const char *end = strrchr(args, ' ');
    if (!end || end - args < 29 || end - args > 201 || strlen(end + 1) != 64 ||
        strspn(args, "0123456789") != 5 || args[5] != ' ' ||
        strspn(args + 6, "0123456789") != 3 || args[9] != ' ') return false;
    const char *sep = strchr(args + 10, ' ');
    unsigned ttl, rest;
    if (!sep || sep >= end || sscanf(args, "%5u %3u", &ttl, &rest) != 2 ||
        ttl < 60 || ttl > 86400 || (rest && (resume || rest < 15 || rest > 120))) return false;
    uint8_t raw[32], request[32], response[32], voice_in[32], voice_out[32];
    char message[256], tag[65];
    wifi_config_t wifi = {0};
    wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    wifi.sta.pmf_cfg.capable = true;
    int n = snprintf(message, sizeof message, "%s\n%s\n%.*s",
                     resume ? "edith-wifi-auto-v1" : "edith-wifi-v1", challenge, (int)(end - args), args);
    bool ok = n > 0 && (size_t)n < sizeof message && sign(root, message, n, raw);
    venue_erase(message, sizeof message);
    if (ok) {
        hex(raw, sizeof raw, tag);
        ok = !mbedtls_ct_memcmp(tag, end + 1, 64) &&
             decode(args + 10, sep - args - 10, wifi.sta.ssid, 1, 32) &&
             decode(sep + 1, end - sep - 1, wifi.sta.password, 8, 63);
    }
    n = snprintf(message, sizeof message, "edith-poll-v1\n%s", challenge);
    ok = ok && sign(root, message, n, request);
    n = snprintf(message, sizeof message, "edith-reply-v1\n%s", challenge);
    ok = ok && sign(root, message, n, response);
    ok = ok && voice_keys(challenge, voice_in, voice_out);
    if (ok) {
        char seed[33];
        memcpy(seed, challenge, sizeof seed);
        fleet_clear();
        if (resume) memcpy(session.recovery_seed, seed, sizeof seed);
        venue_erase(seed, sizeof seed);
        session.wifi = wifi;
        session.initial_view = power_view_ms();
        fleet_begin(&session.policy, esp_timer_get_time(), ttl, rest);
        memcpy(session.request, request, sizeof request);
        memcpy(session.response, response, sizeof response);
        memcpy(session.voice_in, voice_in, sizeof voice_in);
        memcpy(session.voice_out, voice_out, sizeof voice_out);
    }
    venue_erase(&wifi, sizeof wifi);
    venue_erase(request, sizeof request);
    venue_erase(response, sizeof response);
    venue_erase(voice_in, sizeof voice_in);
    venue_erase(voice_out, sizeof voice_out);
    venue_erase(tag, sizeof tag);
    venue_erase(raw, sizeof raw);
    return ok;
}

bool fleet_command(const char *line, bool empty) {
#ifdef EDITH_UPDATES
    if (!strncmp(line, "A UPDATE ", 9)) {
        int64_t t = esp_timer_get_time();
        if (empty && fd >= 0 && !session.armed_once && !session.policy.rest &&
            session.policy.expires - t > 50000000 &&
            update_arm(line + 9, session.request, session.response, address)) {
            session.armed_once = true;
            session.policy.deadline = t + 40000000;
            puts("A LISTENING");
        } else puts("A ERR");
        return true;
    }
#else
    (void)empty;
#endif
    if (!strcmp(line, "A SEED")) {
        uint8_t data[32] = "wifi-v1", digest[32];
        memcpy(data + 8, boot_seed, 16);
        ++serial;
        memcpy(data + 24, &serial, 8);
        until = 0;
        if (serial && sign(root, data, sizeof data, digest)) {
            hex(digest, 16, challenge);
            until = esp_timer_get_time() + 10000000;
            printf("A SEED %s\n", challenge);
        } else puts("A ERR");
        venue_erase(data, sizeof data);
        venue_erase(digest, sizeof digest);
    } else if (!strncmp(line, "A JOIN ", 7) || !strncmp(line, "A AUTO ", 7)) {
        bool ok = until > esp_timer_get_time() && configure(line + 7, line[2] == 'A');
        until = 0;
        venue_erase(challenge, sizeof challenge);
        puts(ok ? "A JOINING" : "A ERR");
    } else if (!strcmp(line, "A NET")) {
        if (address[0]) printf("A NET %s\n", address);
        else if (!session.policy.expires) puts("A NET OFF");
        else puts(initialized ? "A NET JOINING" : "A NET SLEEP");
    } else if (!strcmp(line, "A REJOIN") && fd >= 0) {
        puts(esp_wifi_disconnect() == ESP_OK ? "A DROPPED" : "A ERR");
    } else if (!strcmp(line, "A OFF")) {
        fleet_clear();
        puts("A OFF");
    } else return false;
    return true;
}
#endif
