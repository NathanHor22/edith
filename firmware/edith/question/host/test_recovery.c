#include "recovery.h"
#include "store.h"
#include "mbedtls/sha256.h"
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "recovery_platform.h"

static uint8_t flash[512], secret[32] = {42}, seed[16];
static size_t used;
static uint8_t saved_notes[NOTE_CAPACITY][512];
static size_t sizes[NOTE_CAPACITY];
static unsigned slot(const char *key) {
    assert(!strncmp(key,"note",4) && strlen(key)==5 && key[4]>='0' && key[4]<'0'+NOTE_CAPACITY);
    return key[4]-'0';
}
bool missing;
static bool short_write, sync_error, flash_error;
static unsigned serial;

int nvs_open(const char *name, int mode, int *handle) {
    assert(!strcmp(name, "edith44") && mode == NVS_READWRITE);
    *handle = 1;
    return ESP_OK;
}
int nvs_get_blob(int handle, const char *key, void *dst, size_t *n) {
    if (strcmp(key, "pending")) {
        unsigned i = slot(key);
        if (!sizes[i]) return ESP_ERR_NVS_NOT_FOUND;
        assert(dst && *n >= sizes[i]);
        memcpy(dst, saved_notes[i], sizes[i]);
        *n = sizes[i];
        return ESP_OK;
    }
    assert(handle && !strcmp(key, "pending"));
    if (!used) return ESP_ERR_NVS_NOT_FOUND;
    assert(*n >= used && dst);
    memcpy(dst, flash, used);
    *n = used;
    return ESP_OK;
}
int nvs_set_blob(int handle, const char *key, const void *src, size_t n) {
    if (strcmp(key, "pending")) {
        unsigned i = slot(key);
        assert(n <= sizeof saved_notes[i]);
        memcpy(saved_notes[i], src, n);
        sizes[i] = n;
        return ESP_OK;
    }
    assert(handle && !strcmp(key, "pending") && n <= sizeof flash);
    memcpy(flash, src, n);
    used = n;
    return ESP_OK;
}
int nvs_commit(int handle) {
    assert(handle);
    return flash_error ? -1 : ESP_OK;
}
int nvs_erase_key(int handle, const char *key) {
    if (strcmp(key, "pending")) {
        sizes[slot(key)] = 0;
        return ESP_OK;
    }
    assert(handle && !strcmp(key, "pending") && used);
    if (flash_error) return -1;
    used = 0;
    return ESP_OK;
}
void esp_fill_random(void *buf, size_t len) {
    uint8_t *p = buf;
    while (len--) { ++serial; *p++ = (uint8_t)(serial ^ (serial >> 8)); }
}
int test_write(int fd, const void *data, unsigned bytes) {
    return _write(fd, data, short_write ? bytes - 1 : bytes);
}
int test_fsync(int fd) { return sync_error ? -1 : _commit(fd); }
bool store_card(char cmd, bool (*fn)(void *), void *ctx) {
    assert(cmd == 'q');
    return !missing && fn(ctx);
}
bool boot(char owner[33]) {
    ++seed[0];
    return recovery_open(owner, secret, seed);
}
static void path_for(const recovery_t *r, char path[64]) {
    snprintf(path, 64, FOLDER "/%02X%02X%02X%02X.BIN", r->iv[0], r->iv[1], r->iv[2], r->iv[3]);
}
static void test_size(unsigned bytes) {
    char owner[33] = {0}, path[64];
    recovery_t r = {bytes, 1500, "aabbccddeeff00112233445566778899", "abcdefghijklmnopqrstuvwx",
                    "0123456789abcdef0123456789abcdef"};
    uint8_t *audio = malloc(bytes), *cipher = malloc(bytes);
    assert(audio && cipher);
    memset(audio, 0x55, bytes);
    memcpy(audio, "OggS", 4);
    uint8_t sha[32];
    assert(!mbedtls_sha256(audio, bytes, sha, 0));
    for (unsigned i = 0; i < 32; ++i) sprintf(r.hash + 2*i, "%02x", sha[i]);
    assert(boot(owner) && !owner[0] && !recovery_pending());
    missing = true;
    assert(!recovery_stage(&r, audio) && !used);
    missing = false;
    short_write = true;
    assert(!recovery_stage(&r, audio) && !used);
    path_for(&r, path);
    assert(!_unlink(path));
    short_write = false;
    sync_error = true;
    assert(!recovery_stage(&r, audio) && !used);
    path_for(&r, path);
    assert(!_unlink(path));
    sync_error = false;

    // Simulate power loss between card readback and publication in NVS.
    assert(recovery_stage(&r, audio));
    path_for(&r, path);
    assert(boot(owner) && !owner[0] && !recovery_pending());
    serial -= 44; // force a filename collision
    assert(!recovery_stage(&r, audio));
    recovery_remove(&r);
    assert(_access(path, 0) != 0);

    assert(recovery_stage(&r, audio));
    path_for(&r, path);
    flash_error = true;
    assert(!recovery_commit(&r, NULL) && !recovery_healthy() && !recovery_pending());
    flash_error = false;
    assert(boot(owner) && !strcmp(owner, r.owner));
    assert(!memcmp(recovery_pending(), &r, sizeof r));
    assert(!recovery_commit(&r, NULL) && !recovery_stage(&r, audio));
    owner[0] = 'f';
    assert(!boot(owner) && !recovery_healthy());
    owner[0] = 0;
    secret[0] ^= 1;
    assert(!boot(owner));
    secret[0] ^= 1;
    flash[used - 1] ^= 1;
    assert(!boot(owner));
    flash[used - 1] ^= 1;
    assert(boot(owner));
    missing = true;
    assert(!recovery_read(recovery_pending()) && recovery_pending());
    missing = false;

    int fd = open(path, O_RDWR);
    assert(fd >= 0 && read(fd, cipher, bytes) == (int)bytes && !_close(fd));
    assert(memcmp(cipher, audio, 16));
    for (unsigned i = 0; i + 32 <= used; ++i)
        assert(memcmp(flash+i, r.key, 32) && memcmp(flash+i, owner, 32));
    fd = open(path, O_WRONLY);
    cipher[0] ^= 1;
    assert(_write(fd, cipher, 1) == 1 && !_close(fd));
    assert(!recovery_read(&r));
    recovery_remove(&r);
    assert(!_access(path, 0)); // foreign or damaged file must not be deleted
    cipher[0] ^= 1;
    fd = open(path, O_WRONLY);
    assert(_write(fd, cipher, bytes) == (int)bytes && _write(fd, cipher, 1) == 1 && !_close(fd));
    assert(!recovery_read(&r));
    fd = open(path, O_WRONLY | O_TRUNC);
    assert(_write(fd, cipher, bytes - 1) == (int)bytes - 1 && !_close(fd));
    assert(!recovery_read(&r));
    fd = open(path, O_WRONLY);
    assert(_write(fd, cipher, bytes) == (int)bytes && !_close(fd));
    recovery_t bad = r;
    bad.hash[0] ^= 1;
    assert(!recovery_read(&bad));
    for (int i = 0; i < 2; ++i) {
        assert(boot(owner));
        uint8_t *result = recovery_read(recovery_pending());
        assert(result && !memcmp(result, audio, bytes));
        free(result);
    }
    flash_error = true;
    assert(!recovery_forget() && !recovery_healthy());
    flash_error = false;
    missing = true;
    assert(boot(owner) && recovery_forget() && !used);
    owner[0] = 0;
    missing = false;
    assert(boot(owner) && !owner[0] && !recovery_pending());
    recovery_remove(&r);
    assert(_access(path, 0) != 0);
    free(cipher);
    free(audio);
}

static void test_one_use_network(void) {
    recovery_t r = {12000, 800, "aabbccddeeff00112233445566778899", "abcdefghijklmnopqrstuvwx",
                    "0123456789abcdef0123456789abcdef",
                    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"};
    recovery_wifi_t wifi = {60211, "test-access-point", "test-only-password",
                            "00001111222233334444555566667777", 0, {0}};
    recovery_wifi_t readback, empty = {0};
    char owner[33] = {0};
    assert(boot(owner) && !recovery_claim_wifi(&readback));
    assert(recovery_commit(&r, NULL));
    size_t legacy = used;
    assert(boot(owner) && !recovery_claim_wifi(&readback));
    assert(recovery_forget());
    wifi.remaining_ms = 3720001;
    assert(!recovery_commit(&r, &wifi) && !used);
    wifi.remaining_ms = 60211;
    assert(recovery_commit(&r, &wifi) && used > legacy);
    for (size_t i = 0; i + 16 <= used; ++i)
        assert(memcmp(flash+i, wifi.password, 16) && memcmp(flash+i, wifi.ssid, 16) &&
               memcmp(flash+i, wifi.seed, 16));
    assert(!recovery_claim_wifi(&readback)); // no same-boot access
    flash[used-1] ^= 1;
    assert(!boot(owner) && !recovery_claim_wifi(&readback));
    flash[used-1] ^= 1;
    owner[0] = 'f';
    assert(!boot(owner) && !recovery_claim_wifi(&readback));
    owner[0] = 0;
    assert(boot(owner) && recovery_claim_wifi(&readback));
    assert(used == legacy && !memcmp(&wifi, &readback, sizeof wifi));
    assert(!memcmp(recovery_pending(), &r, sizeof r));
    assert(!recovery_claim_wifi(&readback) && !memcmp(&empty, &readback, sizeof empty));
    assert(boot(owner) && !recovery_claim_wifi(&readback) && recovery_pending());
    assert(recovery_forget());

    assert(recovery_commit(&r, &wifi) && boot(owner));
    flash_error = true;
    assert(!recovery_claim_wifi(&readback) && !recovery_healthy());
    assert(!memcmp(&readback, &empty, sizeof empty));
    flash_error = false;
    assert(boot(owner) && !recovery_claim_wifi(&readback) && recovery_pending());
    assert(recovery_forget());
    assert(recovery_commit(&r, &wifi) && recovery_forget());
    owner[0] = 0;
    assert(boot(owner) && !owner[0] && !recovery_claim_wifi(&readback));
    puts("One-use encrypted network, legacy records and failure before association passed");
}

void test_wireless(void);

int main(void) {
    test_size(46);
    test_size(50128);
    test_size(640044);
    puts("Encrypted card recovery, reboot, card faults, assignment binding and retirement passed");
    test_one_use_network();
    test_wireless();
    return 0;
}
