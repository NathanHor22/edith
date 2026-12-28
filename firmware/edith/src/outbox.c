// A small, encrypted, assignment-scoped snapshot in the existing NVS partition.
// Keep every receipt until the venue signs off on the entire ordered inventory.
#include "outbox.h"
#ifdef EDITH_ENROLLED
#include "mbedtls/gcm.h"
#include "mbedtls/md.h"
#include "mbedtls/platform_util.h"
#include "nvs.h"
#include "nvs_flash.h"
#include <string.h>

typedef struct {
    char owner[33];
    uint8_t count;
    approval_t items[OUTBOX_CAP];
} snapshot_t;

typedef struct {
    uint8_t iv[16], tag[16], ciphertext[sizeof(snapshot_t)];
} sealed_t;

// Avoid large automatic allocations on the display task.
static snapshot_t box;
static sealed_t sealed;
static nvs_handle_t handle;
static bool healthy;
static uint8_t key[32], prefix[12];
static uint32_t sequence;
static const char label[] = "edith-outbox-v1";

static bool crypt_box(bool writing) {
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 256);
    if (!rc && writing)
        rc = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, sizeof box,
            sealed.iv, sizeof sealed.iv, NULL, 0, (const uint8_t *)&box, sealed.ciphertext,
            sizeof sealed.tag, sealed.tag);
    else if (!rc)
        rc = mbedtls_gcm_auth_decrypt(&ctx, sizeof box, sealed.iv, sizeof sealed.iv,
            NULL, 0, sealed.tag, sizeof sealed.tag, sealed.ciphertext, (uint8_t *)&box);
    mbedtls_gcm_free(&ctx);
    return !rc;
}

static bool load_box(bool first_open) {
    size_t n = sizeof sealed;
    esp_err_t err = nvs_get_blob(handle, "records", &sealed, &n);
    if (first_open && err == ESP_ERR_NVS_NOT_FOUND) {
        // If we have ever committed a snapshot (including a cleared one),
        // a missing snapshot is a storage fault, not an invitation to reassign.
        uint8_t marker;
        return nvs_get_u8(handle, "used", &marker) == ESP_ERR_NVS_NOT_FOUND;
    }
    return err == ESP_OK && n == sizeof sealed && crypt_box(false) &&
           box.count <= OUTBOX_CAP && box.owner[32] == 0 &&
           (box.count ? strlen(box.owner) == 32 : !box.owner[0]);
}

bool outbox_open(char owner[33], const uint8_t secret[32], const uint8_t seed[16]) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    // Per-boot hardware entropy and a write counter. The enrollment secret
    // never goes in the snapshot. Never auto-format a shared partition.
    memcpy(prefix, seed, sizeof prefix);
    if (!md || mbedtls_md_hmac(md, secret, 32, (const uint8_t *)label, sizeof label - 1, key) ||
        nvs_flash_init() != ESP_OK || nvs_open("edith36", NVS_READWRITE, &handle) != ESP_OK ||
        !load_box(true)) return false;
    memcpy(owner, box.owner, sizeof box.owner);
    return healthy = true;
}

bool outbox_healthy(void) { return healthy; }
unsigned outbox_count(void) { return box.count; }
const approval_t *outbox_get(unsigned i) {
    return healthy && i < box.count ? &box.items[i] : NULL;
}

static bool commit(void) {
    healthy = false; // An uncertain commit requires a reboot and reconciliation.
    if (!++sequence) return false;
    memcpy(sealed.iv, prefix, sizeof prefix);
    memcpy(sealed.iv + sizeof prefix, &sequence, sizeof sequence);
    if (!crypt_box(true)) return false;
    uint8_t tag[16];
    memcpy(tag, sealed.tag, sizeof tag);
    if (nvs_set_blob(handle, "records", &sealed, sizeof sealed) != ESP_OK ||
        nvs_set_u8(handle, "used", 1) != ESP_OK || nvs_commit(handle) != ESP_OK ||
        !load_box(false) || memcmp(tag, sealed.tag, sizeof tag)) return false;
    return healthy = true;
}

bool outbox_append(const char owner[33], const approval_t *item) {
    if (!healthy || box.count >= OUTBOX_CAP || strlen(owner) != 32 ||
        (box.count && strcmp(owner, box.owner))) return false;
    for (unsigned i = 0; i < box.count; ++i)
        if (!strcmp(box.items[i].encounter, item->encounter)) return false;
    memcpy(box.owner, owner, sizeof box.owner);
    box.items[box.count++] = *item;
    return commit();
}

bool outbox_clear(void) {
    if (!healthy || !box.count) return healthy;
    mbedtls_platform_zeroize(&box, sizeof box);
    return commit();
}
#endif
