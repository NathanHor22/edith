#include "recovery.h"
#include "store.h"
#include "mbedtls/gcm.h"
#include "mbedtls/md.h"
#include "mbedtls/platform_util.h"
#include "mbedtls/sha256.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "nvs.h"
#include <unistd.h>
#define FOLDER "/sd/EDITH044"
#define allocate(n) heap_caps_malloc(n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)
#else
#include "host/recovery_platform.h"
#endif

typedef struct {
    uint8_t iv[12], tag[16], data[sizeof(recovery_t)];
} marker_t;

static nvs_handle_t handle;
static recovery_t current;
static uint8_t wrapping_key[32], prefix[8];
static uint32_t sequence;
static atomic_bool healthy;
static const char purpose[] = "edith-question-marker-v1";

static bool seal_audio(bool encrypt, const uint8_t key[32], const uint8_t iv[12],
                  uint8_t tag[16], const uint8_t *in, uint8_t *out, size_t n) {
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 256);
    if (!rc && encrypt)
        rc = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, n, iv, 12,
                                      NULL, 0, in, out, 16, tag);
    else if (!rc)
        rc = mbedtls_gcm_auth_decrypt(&ctx, n, iv, 12, NULL, 0, tag, 16, in, out);
    mbedtls_gcm_free(&ctx);
    return rc == 0;
}

static bool valid(const recovery_t *r) {
    const char hex[] = "0123456789abcdef";
    return r->bytes >= 46 && r->bytes <= 640044 && r->remaining_ms && r->remaining_ms <= 3600000 &&
           !r->owner[32] && strspn(r->owner, hex) == 32 &&
           !r->session[24] && strspn(r->session, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") == 24 &&
           !r->id[32] && strspn(r->id, hex) == 32 && !r->hash[64] && strspn(r->hash, hex) == 64;
}

static bool load(bool boot) {
    marker_t marker;
    size_t n = sizeof marker;
    esp_err_t result = nvs_get_blob(handle, "pending", &marker, &n);
    if (boot && result == ESP_ERR_NVS_NOT_FOUND) return true;
    return result == ESP_OK && n == sizeof marker &&
           seal_audio(false, wrapping_key, marker.iv, marker.tag, marker.data,
                 (uint8_t *)&current, sizeof current) && valid(&current);
}

bool recovery_open(char owner[33], const uint8_t secret[32], const uint8_t seed[16]) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    atomic_store(&healthy, false);
    mbedtls_platform_zeroize(&current, sizeof current);
    memcpy(prefix, seed, sizeof prefix);
    sequence = 0;
    if (!md || mbedtls_md_hmac(md, secret, 32, (const uint8_t *)purpose, sizeof purpose - 1,
                              wrapping_key) ||
        nvs_open("edith44", NVS_READWRITE, &handle) != ESP_OK || !load(true)) return false;
    if (current.bytes) {
        if (owner[0] && strcmp(owner, current.owner)) return false;
        memcpy(owner, current.owner, sizeof current.owner);
    }
    atomic_store(&healthy, true);
    return true;
}

bool recovery_healthy(void) { return healthy; }
const recovery_t *recovery_pending(void) { return healthy && current.bytes ? &current : NULL; }

bool recovery_commit(const recovery_t *r) {
    if (!healthy || current.bytes || !valid(r)) return false;
    // An uncertain flash write locks the badge until boot reconciliation.
    atomic_store(&healthy, false);
    marker_t marker;
    if (!++sequence) return false;
    memcpy(marker.iv, prefix, sizeof prefix);
    memcpy(marker.iv + sizeof prefix, &sequence, sizeof sequence);
    if (!seal_audio(true, wrapping_key, marker.iv, marker.tag, (const uint8_t *)r,
               marker.data, sizeof *r) ||
        nvs_set_blob(handle, "pending", &marker, sizeof marker) != ESP_OK ||
        nvs_commit(handle) != ESP_OK || !load(false) || memcmp(&current, r, sizeof current))
        return false;
    atomic_store(&healthy, true);
    return true;
}

bool recovery_forget(void) {
    if (!healthy || !current.bytes) return healthy;
    atomic_store(&healthy, false);
    size_t n = 0;
    if (nvs_erase_key(handle, "pending") != ESP_OK || nvs_commit(handle) != ESP_OK ||
        nvs_get_blob(handle, "pending", NULL, &n) != ESP_ERR_NVS_NOT_FOUND) return false;
    mbedtls_platform_zeroize(&current, sizeof current);
    atomic_store(&healthy, true);
    return true;
}

typedef struct {
    const recovery_t *record;
    uint8_t *cipher, *plain;
    bool writing, removing;
} transfer_t;

static bool verify(transfer_t *job) {
    const recovery_t *r = job->record;
    uint8_t tag[16], sha[32];
    memcpy(tag, r->tag, sizeof tag);
    if (!seal_audio(false, r->key, r->iv, tag, job->cipher, job->plain, r->bytes) ||
        mbedtls_sha256(job->plain, r->bytes, sha, 0)) return false;
    const char hex[] = "0123456789abcdef";
    for (unsigned i = 0; i < sizeof sha; ++i)
        if (r->hash[2*i] != hex[sha[i] >> 4] || r->hash[2*i+1] != hex[sha[i] & 15]) return false;
    return true;
}

static bool file_transfer(void *arg) {
    transfer_t *job = arg;
    const recovery_t *r = job->record;
    char path[64];
    snprintf(path, sizeof path, FOLDER "/%02X%02X%02X%02X.BIN", r->iv[0], r->iv[1], r->iv[2], r->iv[3]);
    if (job->writing) {
        struct stat st;
        if (stat(FOLDER, &st) && mkdir(FOLDER, 0700)) return false;
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
        if (fd < 0) return false;
        bool ok = write(fd, job->cipher, r->bytes) == (int)r->bytes && fsync(fd) == 0;
        if (close(fd) || !ok) return false;
        memset(job->cipher, 0, r->bytes);
    }
    int fd = open(path, O_RDONLY);
    if (fd < 0) return false;
    uint8_t tail;
    bool ok = read(fd, job->cipher, r->bytes) == (int)r->bytes && read(fd, &tail, 1) == 0;
    if (close(fd) || !ok || !verify(job)) return false;
    // The card may have been swapped. Never unlink by filename alone.
    return !job->removing || unlink(path) == 0;
}

static bool transfer(recovery_t *write_to, const recovery_t *r, const uint8_t *audio, uint8_t **out) {
    if (!valid(r)) return false;
    transfer_t job = { r, allocate(r->bytes), allocate(r->bytes), write_to != NULL, !out && !write_to };
    bool ok = job.cipher && job.plain;
    if (ok && write_to) {
        esp_fill_random(write_to->key, sizeof write_to->key);
        esp_fill_random(write_to->iv, sizeof write_to->iv);
        ok = seal_audio(true, r->key, r->iv, write_to->tag, audio, job.cipher, r->bytes);
    }
    if (ok) ok = store_card('q', file_transfer, &job);
    free(job.cipher);
    if (ok && out) *out = job.plain;
    else if (job.plain) {
        mbedtls_platform_zeroize(job.plain, r->bytes);
        free(job.plain);
    }
    return ok;
}

bool recovery_stage(recovery_t *r, const uint8_t *audio) {
    return healthy && !current.bytes && transfer(r, r, audio, NULL);
}

uint8_t *recovery_read(const recovery_t *r) {
    uint8_t *audio = NULL;
    transfer(NULL, r, NULL, &audio);
    return audio;
}

void recovery_remove(const recovery_t *r) {
    transfer(NULL, r, NULL, NULL);
}
