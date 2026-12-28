#include "update.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"

#if !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE
#error "Install the matching rollback bootloader before enabling Edith updates"
#endif

static bool trial, operational;
static int64_t started;

void update_init(bool healthy) {
    esp_ota_img_states_t state;
    operational = healthy;
    started = esp_timer_get_time();
    trial = esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
            state == ESP_OTA_IMG_PENDING_VERIFY;
    // Only a working, enrolled build with the release verifier can pass a trial.
#ifndef EDITH_UPDATES
    if (trial) esp_restart();
#endif
}

#ifndef EDITH_UPDATES
bool update_locked(void) { return false; }
void update_tick(bool healthy) { (void)healthy; }
#else
#include "edith_unit.h"
#include "edith_verifier.h"
#include "venue_protocol.h"
#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_partition.h"
#include "esp_random.h"
#include "driver/usb_serial_jtag.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include <errno.h>
#include <fcntl.h>
#include "mbedtls/constant_time.h"
#include "mbedtls/gcm.h"
#include "mbedtls/md.h"
#include "mbedtls/pk.h"
#include "mbedtls/sha256.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { PORT = 39340, MAX_WIRE = 2 * 1024 * 1024, MIN_WIRE = 1024 };
static struct {
    uint8_t *packet, key[32];
    char digest[65], aad[96];
    uint32_t size, received;
    int64_t until;
} transfer;
static int listener = -1, client = -1;
static char confirmation[33];
static int64_t proof_until;

static void hex(const uint8_t *data, size_t count, char *out) {
    const char *digits = "0123456789abcdef";
    for (size_t i = 0; i < count; ++i) {
        *out++ = digits[data[i] >> 4];
        *out++ = digits[data[i] & 15];
    }
    *out = 0;
}

static bool sign(const uint8_t *key, const char *message, uint8_t digest[32]) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return md && !mbedtls_md_hmac(md, key, 32, (const uint8_t *)message, strlen(message), digest);
}

static bool check(const uint8_t *key, const char *message, const char *tag) {
    uint8_t hash[32];
    char expected[65];
    if (strlen(tag) != 64 || !sign(key, message, hash)) return false;
    hex(hash, 32, expected);
    return !mbedtls_ct_memcmp(expected, tag, 64);
}

static bool layout(const esp_partition_t *part) {
    return part && part->size == 0x3f0000 &&
        ((part->address == 0x20000 && part->subtype == ESP_PARTITION_SUBTYPE_APP_OTA_0) ||
         (part->address == 0x410000 && part->subtype == ESP_PARTITION_SUBTYPE_APP_OTA_1));
}

bool update_locked(void) { return trial || listener >= 0; }

void update_abort(void) {
    if (client >= 0) close(client);
    if (listener >= 0) close(listener);
    client = listener = -1;
    if (transfer.packet) {
        venue_erase(transfer.packet, transfer.size);
        free(transfer.packet);
    }
    venue_erase(&transfer, sizeof transfer);
}

// The USB desk checks this signed proof again after the candidate boots.
// A challenge for acceptance is valid for this boot and only ten seconds.
bool update_command(const char *line) {
    const esp_partition_t *running = esp_ota_get_running_partition();
    if (!operational || !layout(running) || listener >= 0) return false;
    if (!strncmp(line, "A BOOT ", 7)) {
        const char *nonce = line + 7;
        uint8_t digest[32], challenge[16], tag[32];
        char image[65], record[224], proof[65];
        esp_ota_img_states_t state;
        if (strlen(nonce) != 32 || strspn(nonce, "0123456789abcdef") != 32 ||
            esp_ota_get_state_partition(running, &state) != ESP_OK ||
            esp_partition_get_sha256(running, digest) != ESP_OK) return false;
        hex(digest, 32, image);
        esp_fill_random(challenge, sizeof challenge);
        hex(challenge, sizeof challenge, confirmation);
        proof_until = esp_timer_get_time() + 10000000;
        int n = snprintf(record, sizeof record, "edith-boot-v1 %s %s %u %s %s", nonce,
            confirmation, (unsigned)(running->subtype - ESP_PARTITION_SUBTYPE_APP_OTA_0),
            trial ? "trial" : state == ESP_OTA_IMG_VALID ? "valid" :
            state == ESP_OTA_IMG_UNDEFINED ? "baseline" : "blocked", image);
        if (n < 1 || (size_t)n >= sizeof record || !sign(unit_key, record, tag)) return false;
        hex(tag, 32, proof);
        printf("A BOOT %s %s\n", record, proof);
        return true;
    }
    if (trial && !strncmp(line, "A CONFIRM ", 10) && esp_timer_get_time() < proof_until &&
        esp_timer_get_time() - started >= 30000000) {
        char message[80];
        snprintf(message, sizeof message, "edith-confirm-v1\n%s", confirmation);
        proof_until = 0;
        if (!check(unit_key, message, line + 10) || !esp_ota_check_rollback_is_possible() ||
            esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) return false;
        trial = false;
        puts("A CONFIRMED");
        return true;
    }
    return false;
}

bool update_arm(const char *args, const uint8_t request[32], const uint8_t response[32],
                const char *address) {
    const char *digits = "0123456789abcdef";
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t state;
    if (update_locked() || !operational || !usb_serial_jtag_is_connected() ||
        !layout(running) || running != esp_ota_get_boot_partition() ||
        esp_ota_get_state_partition(running, &state) != ESP_OK ||
        (state != ESP_OTA_IMG_VALID && state != ESP_OTA_IMG_UNDEFINED) ||
        strlen(args) != 138 || strspn(args, digits) != 8 || args[8] != ' ' ||
        strspn(args + 9, digits) != 64 || args[73] != ' ') return false;
    uint32_t size = strtoul(args, NULL, 16);
    if (size < MIN_WIRE || size > MAX_WIRE) return false;
    snprintf(transfer.aad, sizeof transfer.aad, "edith-install-v1\n%.73s", args);
    if (!check(request, transfer.aad, args + 74) ||
        !sign(response, "edith-image-v1", transfer.key)) return false;

    memcpy(transfer.digest, args + 9, 64);
    transfer.size = size;
    transfer.packet = heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(PORT),
                                .sin_addr.s_addr = inet_addr(address)};
    listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (!transfer.packet || listener < 0 || fcntl(listener, F_SETFL, O_NONBLOCK) ||
        bind(listener, (struct sockaddr *)&local, sizeof local) || listen(listener, 1)) {
        update_abort();
        return false;
    }
    transfer.until = esp_timer_get_time() + 35000000;
    return true;
}

// Strict release versions. Compare integers, never lexicographic strings.
static int version(const char text[32]) {
    if (!memchr(text, 0, 32)) return -1;
    int v = 0;
    for (int i = 0; i < 3; i++) {
        size_t n = strspn(text, "0123456789");
        if (!n || n > 3 || (n > 1 && *text == '0') || text[n] != (i == 2 ? 0 : '.')) return -1;
        v = 1000 * v + (int)strtol(text, NULL, 10);
        text += n + 1;
    }
    return v;
}

static bool approved(const uint8_t *image, size_t size, const uint8_t *sig, size_t sig_len) {
    esp_app_desc_t desc;
    if (size < MIN_WIRE || image[0] != 0xe9 || image[12] != 9 || image[13] || image[23] != 1)
        return false;
    memcpy(&desc, image + 32, sizeof desc);
    int current = version(esp_app_get_description()->version);
    if (desc.magic_word != ESP_APP_DESC_MAGIC_WORD || memcmp(desc.project_name, "edith", 6) ||
        current < 0 || version(desc.version) <= current) return false;
    uint8_t hash[32];
    char digest[65], manifest[224];
    if (mbedtls_sha256(image, size - 32, hash, 0) || memcmp(hash, image + size - 32, 32))
        return false;
    hex(hash, 32, digest);
    if (strcmp(transfer.digest, digest)) return false;
    int n = snprintf(manifest, sizeof manifest,
        "edith-release-v1\nwaveshare-esp32-s3-lcd-1-54\n%s\n%s\n%u\n%s",
        EDITH_UNIT_ID, desc.version, (unsigned)size, digest);
    if (n < 1 || (size_t)n >= sizeof manifest ||
        mbedtls_sha256((const uint8_t *)manifest, n, hash, 0)) return false;
    mbedtls_pk_context pk;
    mbedtls_pk_init(&pk);
    bool ok = !mbedtls_pk_parse_public_key(&pk, edith_verifier, sizeof edith_verifier) &&
              mbedtls_pk_can_do(&pk, MBEDTLS_PK_ECDSA) &&
              !mbedtls_pk_verify(&pk, MBEDTLS_MD_SHA256, hash, sizeof hash, sig, sig_len);
    mbedtls_pk_free(&pk);
    return ok;
}

static bool install(const uint8_t *image, size_t size) {
    const esp_partition_t *dest = esp_ota_get_next_update_partition(NULL);
    if (!layout(dest) || dest == esp_ota_get_running_partition() || size > dest->size ||
        !usb_serial_jtag_is_connected()) return false;
    esp_ota_handle_t handle;
    if (esp_ota_begin(dest, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK) return false;
    for (size_t offset = 0; offset < size; offset += 16384) {
        size_t left = size - offset;
        if (!usb_serial_jtag_is_connected() ||
            esp_ota_write(handle, image + offset, left > 16384 ? 16384 : left) != ESP_OK) {
            esp_ota_abort(handle);
            return false;
        }
        vTaskDelay(1);
    }
    uint8_t verify[32];
    return esp_ota_end(handle) == ESP_OK && esp_partition_get_sha256(dest, verify) == ESP_OK &&
           !memcmp(verify, image + size - 32, 32) && usb_serial_jtag_is_connected() &&
           esp_ota_set_boot_partition(dest) == ESP_OK;
}

static bool open_release(void) {
    // No flash writes until the complete transfer, envelope tag, image digest,
    // board, version and signed per-unit manifest have all been verified.
    size_t n = transfer.size - 12 - 16;
    uint8_t *plain = heap_caps_malloc(n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!plain) return false;
    uint8_t *packet = transfer.packet;
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, transfer.key, 256);
    if (!rc) rc = mbedtls_gcm_auth_decrypt(&ctx, n, packet, 12,
        (uint8_t *)transfer.aad, strlen(transfer.aad), packet + 12 + n, 16, packet + 12, plain);
    mbedtls_gcm_free(&ctx);
    bool ok = false;
    if (!rc && plain[0] >= 8 && plain[0] <= 72) {
        size_t offset = 1 + plain[0];
        ok = approved(plain + offset, n - offset, plain + 1, plain[0]) &&
             install(plain + offset, n - offset);
    }
    venue_erase(plain, n);
    free(plain);
    return ok;
}

void update_tick(bool healthy) {
    int64_t t = esp_timer_get_time();
    if (trial && (!healthy || !operational || t - started >= 90000000)) {
        // The rollback-enabled bootloader discards an unconfirmed app on reset.
        esp_ota_mark_app_invalid_rollback_and_reboot();
        esp_restart();
    }
    if (listener < 0) return;
    if (!healthy || t >= transfer.until || !usb_serial_jtag_is_connected()) {
        update_abort();
        return;
    }
    if (client < 0) {
        client = accept(listener, NULL, NULL);
        if (client < 0) return;
    }
    size_t remaining = transfer.size - transfer.received;
    int got = recv(client, transfer.packet + transfer.received,
                   remaining > 16384 ? 16384 : remaining, MSG_DONTWAIT);
    if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return;
    if (got <= 0) {
        update_abort();
        return;
    }
    transfer.received += got;
    if (transfer.received == transfer.size) {
        bool ok = open_release();
        update_abort();
        if (ok) esp_restart();
    }
}
#endif
