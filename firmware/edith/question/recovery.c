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
    recovery_t question;
    recovery_wifi_t wifi;
} checkpoint_t;

typedef struct {
    uint8_t iv[12], tag[16], data[sizeof(checkpoint_t)];
} marker_t;

static nvs_handle_t handle;
static checkpoint_t current;
static bool claimable;
static uint8_t wrapping_key[32], prefix[8];
static uint32_t sequence;
static atomic_bool healthy;
static const char purpose[] = "edith-question-marker-v1";

typedef struct {
    recovery_t clip;
    uint32_t order, slot;
} note_t;
typedef struct {
    uint8_t iv[12], tag[16], data[sizeof(note_t)];
} note_marker_t;
static note_t notes[NOTE_CAPACITY];
static atomic_uint count;
static uint8_t note_key[32];
static const char note_purpose[] = "edith-private-note-marker-v1";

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

static bool valid_wifi(const recovery_wifi_t *w) {
    return w->remaining_ms && w->remaining_ms <= 3720000 && w->ssid[0] &&
           !w->password[63] && strlen((const char *)w->password) >= 8 &&
           !w->seed[32] && strspn(w->seed, "0123456789abcdef") == 32;
}

static bool load(bool boot) {
    marker_t marker;
    size_t n = sizeof marker;
    esp_err_t result = nvs_get_blob(handle, "pending", &marker, &n);
    mbedtls_platform_zeroize(&current, sizeof current);
    if (boot && result == ESP_ERR_NVS_NOT_FOUND) return true;
    // 0.44 wrote just the question. Accept only those two exact sizes.
    size_t header = sizeof marker - sizeof marker.data;
    return result == ESP_OK && (n == header + sizeof(recovery_t) || n == sizeof marker) &&
           seal_audio(false, wrapping_key, marker.iv, marker.tag, marker.data,
                      (uint8_t *)&current, n - header) && valid(&current.question) &&
           (n != sizeof marker || valid_wifi(&current.wifi));
}

static void slot_name(char name[12], unsigned slot) {
    snprintf(name, 12, "note%u", slot);
}

static bool load_notes(char owner[33]) {
    unsigned found = 0;
    for (unsigned i = 0; i < NOTE_CAPACITY; ++i) {
        char name[12];
        slot_name(name, i);
        note_marker_t m;
        size_t n = sizeof m;
        esp_err_t rc = nvs_get_blob(handle, name, &m, &n);
        if (rc == ESP_ERR_NVS_NOT_FOUND) continue;
        note_t *entry = &notes[i];
        if (rc != ESP_OK || n != sizeof m ||
            !seal_audio(false, note_key, m.iv, m.tag, m.data, (uint8_t *)entry, sizeof *entry) ||
            entry->slot != i || !entry->order || !valid(&entry->clip) ||
            (owner[0] && strcmp(owner, entry->clip.owner))) return false;
        memcpy(owner, entry->clip.owner, 33);
        ++found;
    }
    count = found;
    return true;
}

bool recovery_open(char owner[33], const uint8_t secret[32], const uint8_t seed[16]) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    atomic_store(&healthy, false);
    claimable = false;
    count = 0;
    mbedtls_platform_zeroize(notes, sizeof notes);
    mbedtls_platform_zeroize(&current, sizeof current);
    memcpy(prefix, seed, sizeof prefix);
    sequence = 0;
    if (!md || mbedtls_md_hmac(md, secret, 32, (const uint8_t *)purpose, sizeof purpose - 1,
                              wrapping_key) ||
        mbedtls_md_hmac(md, secret, 32, (const uint8_t *)note_purpose,
                        sizeof note_purpose - 1, note_key) ||
        nvs_open("edith44", NVS_READWRITE, &handle) != ESP_OK || !load(true) ||
        !load_notes(owner)) return false;
    if (current.question.bytes) {
        if (owner[0] && strcmp(owner, current.question.owner)) return false;
        memcpy(owner, current.question.owner, sizeof current.question.owner);
        claimable = current.wifi.remaining_ms != 0;
    }
    atomic_store(&healthy, true);
    return true;
}

bool recovery_healthy(void) { return healthy; }
unsigned notes_count(void) { return count; }

static note_t *oldest(void) {
    note_t *first = NULL;
    for (unsigned i = 0; i < NOTE_CAPACITY; ++i)
        if (notes[i].order && (!first || notes[i].order < first->order)) first = &notes[i];
    return first;
}

const recovery_t *notes_first(void) {
    note_t *first = healthy ? oldest() : NULL;
    return first ? &first->clip : NULL;
}

#ifndef ESP_PLATFORM
// Host tests create pre-upgrade receipts to exercise the recovery path.
bool notes_commit(const recovery_t *r) {
    if (!healthy || !valid(r) || count >= NOTE_CAPACITY ||
        (current.question.bytes && strcmp(current.question.owner, r->owner))) return false;
    unsigned slot = NOTE_CAPACITY;
    uint32_t last = 0;
    for (unsigned i = 0; i < NOTE_CAPACITY; ++i) {
        if (!notes[i].order) { slot = i; continue; }
        if (strcmp(notes[i].clip.owner, r->owner) || !strcmp(notes[i].clip.id, r->id)) return false;
        if (notes[i].order > last) last = notes[i].order;
    }
    if (slot >= NOTE_CAPACITY || last == UINT32_MAX) return false;
    char name[12];
    slot_name(name, slot);
    note_t next = {*r, last + 1, slot};
    note_marker_t m, check;
    size_t n = sizeof check;
    healthy = false;
    if (!++sequence) return false;
    memcpy(m.iv, prefix, sizeof prefix);
    memcpy(m.iv + sizeof prefix, &sequence, sizeof sequence);
    bool ok = seal_audio(true, note_key, m.iv, m.tag, (const uint8_t *)&next, m.data, sizeof next) &&
              nvs_set_blob(handle, name, &m, sizeof m) == ESP_OK && nvs_commit(handle) == ESP_OK &&
              nvs_get_blob(handle, name, &check, &n) == ESP_OK && n == sizeof m &&
              !memcmp(&m, &check, sizeof m);
    if (ok) {
        notes[slot] = next;
        ++count;
        healthy = true;
    }
    mbedtls_platform_zeroize(&next, sizeof next);
    return ok;
}
#endif

bool notes_ack(const char *owner, const char *id, const char *hash) {
    note_t *first = oldest();
    if (!healthy || !first || strcmp(first->clip.owner, owner) ||
        strcmp(first->clip.id, id) || strcmp(first->clip.hash, hash)) return false;
    char name[12];
    slot_name(name, first->slot);
    healthy = false;
    size_t n = 0;
    if (nvs_erase_key(handle, name) != ESP_OK || nvs_commit(handle) != ESP_OK ||
        nvs_get_blob(handle, name, NULL, &n) != ESP_ERR_NVS_NOT_FOUND) return false;
    mbedtls_platform_zeroize(first, sizeof *first);
    --count;
    healthy = true;
    return true;
}
const recovery_t *recovery_pending(void) {
    return healthy && current.question.bytes ? &current.question : NULL;
}

static bool persist(const checkpoint_t *next) {
    // An uncertain flash write locks the badge until boot reconciliation.
    atomic_store(&healthy, false);
    marker_t marker;
    if (!++sequence) return false;
    memcpy(marker.iv, prefix, sizeof prefix);
    memcpy(marker.iv + sizeof prefix, &sequence, sizeof sequence);
    size_t bytes = next->wifi.remaining_ms ? sizeof *next : sizeof next->question;
    size_t total = sizeof marker - sizeof marker.data + bytes;
    if (!seal_audio(true, wrapping_key, marker.iv, marker.tag, (const uint8_t *)next,
                    marker.data, bytes) ||
        nvs_set_blob(handle, "pending", &marker, total) != ESP_OK ||
        nvs_commit(handle) != ESP_OK || !load(false) || memcmp(&current, next, bytes))
        return false;
    atomic_store(&healthy, true);
    return true;
}

bool recovery_commit(const recovery_t *r, const recovery_wifi_t *wifi) {
    if (!healthy || current.question.bytes || !valid(r) || (wifi && !valid_wifi(wifi)))
        return false;
    checkpoint_t next = {.question = *r};
    if (wifi) next.wifi = *wifi;
    bool ok = persist(&next);
    mbedtls_platform_zeroize(&next, sizeof next);
    return ok;
}

bool recovery_claim_wifi(recovery_wifi_t *out) {
    mbedtls_platform_zeroize(out, sizeof *out);
    if (!healthy || !claimable || !current.question.bytes) return false;
    claimable = false;
    // Consume before the first radio operation. A second reset still has
    // the question and can use the supervised 0.44 path at the desk.
    recovery_wifi_t saved = current.wifi;
    checkpoint_t next = {.question = current.question};
    bool ok = persist(&next);
    if (ok) *out = saved;
    mbedtls_platform_zeroize(&saved, sizeof saved);
    mbedtls_platform_zeroize(&next, sizeof next);
    return ok;
}

bool recovery_forget(void) {
    if (!healthy || !current.question.bytes) return healthy;
    claimable = false;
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
    return healthy && !current.question.bytes && transfer(r, r, audio, NULL);
}

uint8_t *recovery_read(const recovery_t *r) {
    uint8_t *audio = NULL;
    transfer(NULL, r, NULL, &audio);
    return audio;
}

void recovery_remove(const recovery_t *r) {
    transfer(NULL, r, NULL, NULL);
}
