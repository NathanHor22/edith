#include "fleet_wifi.h"

#ifndef EDITH_ENROLLED
void fleet_pause(void) {}
void fleet_tick(uint32_t now, bool busy) { (void)now; (void)busy; }
#else
#include "assignment.h"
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
    int64_t expires, wake, deadline, nap, poll;
    unsigned rest, failures;
    uint8_t request[32], response[32], last[8];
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
    session.nap = 0;
    if (session.expires && session.wake < esp_timer_get_time())
        session.wake = esp_timer_get_time() + 500000;
}

void fleet_clear(void) {
    fleet_pause();
    venue_erase(&session, sizeof session);
    venue_erase(challenge, sizeof challenge);
    until = 0;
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
    snprintf(address, sizeof address, IPSTR, IP2STR(&info.ip));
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
    if (got != 52 || memcmp(packet, "E38?", 4) ||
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
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int r = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, session.response, 256);
    if (!r) r = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, n,
        packet + 4, 12, packet, 52, (uint8_t *)body, reply, 16, reply + n);
    mbedtls_gcm_free(&ctx);
    venue_erase(body, sizeof body);
    return !r && sendto(fd, reply, n + 16, 0, (struct sockaddr *)&peer, peer_size) == (int)n + 16;
}

void fleet_tick(uint32_t now, bool busy) {
    int64_t t = esp_timer_get_time();
    if (until && until <= t) {
        until = 0;
        venue_erase(challenge, sizeof challenge);
    }
    if (!session.expires) return;
    if (t >= session.expires) {
        fleet_clear();
        return;
    }
    if (busy) {
        if (initialized) fleet_pause();
        return;
    }
    if (t < session.wake) return;
    if (!initialized) {
        session.deadline = t + 14000000;
        if (start_station()) return;
    } else if (session.nap) {
        if (t >= session.nap) {
            fleet_pause();
            session.wake = t + (int64_t)session.rest * 1000000;
        }
        return;
    } else if (!(atomic_load(&events) & LOST) && t < session.deadline) {
        if (fd < 0) {
            if (!(atomic_load(&events) & ONLINE)) return;
            if (listen_station()) {
                session.deadline = t + 40000000;
                return;
            }
        } else {
            if (t < session.poll) return;
            session.poll = t + 50000;
            if (answer(now)) {
                session.failures = 0;
                session.deadline = t + 40000000;
                if (session.rest) session.nap = t + 500000;
            }
            return;
        }
    }
    // Loss, failed association or a silent controller. Release Wi-Fi during
    // exponential backoff. Only a verified poll resets the failure count.
    fleet_pause();
    session.wake = t + (1000000LL << session.failures) + esp_random() % 1000000;
    if (session.failures < 6) session.failures++;
}

// Trusted USB only. The boot seed and counter survive session cleanup.
// A failed provision consumes the challenge but preserves the previous link.
static bool configure(const char *args) {
    const char *end = strrchr(args, ' ');
    if (!end || end - args < 29 || end - args > 201 || strlen(end + 1) != 64 ||
        strspn(args, "0123456789") != 5 || args[5] != ' ' ||
        strspn(args + 6, "0123456789") != 3 || args[9] != ' ') return false;
    const char *sep = strchr(args + 10, ' ');
    unsigned ttl, rest;
    if (!sep || sep >= end || sscanf(args, "%5u %3u", &ttl, &rest) != 2 ||
        ttl < 60 || ttl > 86400 || (rest && (rest < 15 || rest > 120))) return false;
    uint8_t raw[32], request[32], response[32];
    char message[256], tag[65];
    wifi_config_t wifi = {0};
    wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    wifi.sta.pmf_cfg.capable = true;
    int n = snprintf(message, sizeof message, "edith-wifi-v1\n%s\n%.*s",
                     challenge, (int)(end - args), args);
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
    if (ok) {
        fleet_clear();
        session.wifi = wifi;
        session.rest = rest;
        session.expires = esp_timer_get_time() + (int64_t)ttl * 1000000;
        memcpy(session.request, request, sizeof request);
        memcpy(session.response, response, sizeof response);
    }
    venue_erase(&wifi, sizeof wifi);
    venue_erase(request, sizeof request);
    venue_erase(response, sizeof response);
    venue_erase(tag, sizeof tag);
    venue_erase(raw, sizeof raw);
    return ok;
}

bool fleet_command(const char *line) {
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
    } else if (!strncmp(line, "A JOIN ", 7)) {
        bool ok = until > esp_timer_get_time() && configure(line + 7);
        until = 0;
        venue_erase(challenge, sizeof challenge);
        puts(ok ? "A JOINING" : "A ERR");
    } else if (!strcmp(line, "A NET")) {
        if (fd >= 0) printf("A NET %s\n", address);
        else if (!session.expires) puts("A NET OFF");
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
