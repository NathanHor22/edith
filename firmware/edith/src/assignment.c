// One trusted desk, one challenge, one operation. No event state in flash.
#include "assignment.h"
#include "checksum.h"
#include "edith_question.h"
#include "radio.h"
#include "peer_link.h"
#include "venue_live.h"
#include "venue_protocol.h"
#include "bootloader_random.h"
#include "esp_mac.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "mbedtls/constant_time.h"
#include "mbedtls/md.h"
#include "mbedtls/sha256.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#ifndef EDITH_ENROLLED
void assignment_init(void) {}
void assignment_tick(name_card_t *card) { (void)card; }
bool assignment_allows(const char *line) { (void)line; return true; }
void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void)) {
    (void)line; (void)card; (void)redraw;
    puts("A LOCKED");
}
#else
#include "edith_unit.h"

static bool ready;
static char owner[33];
static struct {
    uint8_t seed[16];
    uint64_t counter;
} boot;
static struct {
    char id[33], nonce[33];
    int64_t until;
} pending;

static void hex(const uint8_t *data, size_t n, char *out) {
    static const char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        *out++ = digits[data[i] >> 4];
        *out++ = digits[data[i] & 15];
    }
    *out = 0;
}

static bool mac(const char *message, char tag[65]) {
    uint8_t raw[32];
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!md || mbedtls_md_hmac(md, unit_key, sizeof unit_key, (const uint8_t *)message,
                              strlen(message), raw)) return false;
    hex(raw, sizeof raw, tag);
    venue_erase(raw, sizeof raw);
    return true;
}

static bool authorized(const char *message, const char *grant) {
    char expected[65];
    bool ok = strlen(grant) == 64 && mac(message, expected) &&
              mbedtls_ct_memcmp(grant, expected, 64) == 0;
    venue_erase(expected, sizeof expected);
    return ok;
}

void assignment_init(void) {
    uint8_t address[6], hash[32];
    char id[25];
    if (esp_efuse_mac_get_default(address) != ESP_OK ||
        mbedtls_sha256(address, sizeof address, hash, 0)) return;
    hex(hash, 12, id);
    if (strcmp(id, EDITH_UNIT_ID + 5)) return;
    // Before power_init takes ownership of the ADC.
    bootloader_random_enable();
    esp_fill_random(boot.seed, sizeof boot.seed);
    bootloader_random_disable();
    ready = true;
}

static void close_challenge(name_card_t *card) {
    venue_erase(&pending, sizeof pending);
    if (!card->visible) name_clear(card);
}

void assignment_tick(name_card_t *card) {
    if (pending.until && esp_timer_get_time() >= pending.until) close_challenge(card);
}

bool assignment_allows(const char *line) {
    return ready && !owner[0] && pending.until > esp_timer_get_time() &&
           (!strncmp(line, "I BEGIN ", 8) || !strncmp(line, "I ROW ", 6));
}

static bool identify(const char *args, name_card_t *card) {
    const char *alphabet = "0123456789abcdef";
    if (strlen(args) != 65 || args[32] != ' ' || strspn(args, alphabet) != 32 ||
        strspn(args + 33, alphabet) != 32 || (owner[0] && memcmp(owner, args, 32))) return false;
    uint8_t hash[32];
    if (!++boot.counter || mbedtls_sha256((const uint8_t *)&boot, sizeof boot, hash, 0)) return false;
    memcpy(pending.id, args, 32);
    hex(hash, 16, pending.nonce);
    const char *state = !owner[0] ? "empty" : card->visible ? "bound" : "expired";
    char message[192], proof[65];
    snprintf(message, sizeof message, "edith-id-v1\n%s\n%s\n%s\n%s\n%s",
             EDITH_UNIT_ID, pending.id, args + 33, pending.nonce, state);
    if (!mac(message, proof)) return false;
    pending.until = esp_timer_get_time() + 10000000;
    printf("A ID %s %s %s\n", pending.nonce, state, proof);
    return true;
}

static bool clear_idle(void) {
    return radio_clear_idle() && edith_question_clear_idle() && venue_live_clear_idle();
}

static bool issue(const char *grant, name_card_t *card, bool (*redraw)(void)) {
    if (owner[0] || card->visible || card->rows != NAME_H) return false;
    uint8_t hash[32];
    if (mbedtls_sha256(card->bytes + 4, sizeof card->bytes - 4, hash, 0)) return false;
    char digest[65], message[192];
    hex(hash, sizeof hash, digest);
    snprintf(message, sizeof message, "edith-show-v1\n%s\n%s\n%" PRIu32 "\n%s",
             pending.nonce, pending.id, card->lifetime_ms / 1000, digest);
    if (!authorized(message, grant) || !clear_idle()) return false;
    char show[16];
    snprintf(show, sizeof show, "I SHOW %08" PRIx32, edith_crc32(card->bytes, sizeof card->bytes));
    if (name_receive(card, show, (uint32_t)(esp_timer_get_time() / 1000)) != NAME_SHOW) return false;
    if (!redraw()) {
        name_clear(card);
        return false;
    }
    memcpy(owner, pending.id, sizeof owner);
    puts("A SHOWN");
    return true;
}

static bool arm_link(const char *args, const name_card_t *card, bool meeting) {
    const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    uint32_t elapsed = now - card->started_ms;
    if (!card->visible || !owner[0] || strcmp(owner, pending.id) ||
        elapsed >= card->lifetime_ms || card->lifetime_ms - elapsed < (meeting ? 135000 : 70000) ||
        strlen(args) != 2 + EDL_SIZE + 1 + 64 || args[1] != ' ' || args[2 + EDL_SIZE] != ' ')
        return false;
    char message[224], ticket[EDL_SIZE + 1] = {0};
    memcpy(ticket, args + 2, EDL_SIZE);
    snprintf(message, sizeof message, "%s\n%s\n%s\n%c\n%s", meeting ? "edith-meet-v1" : "edith-link-v1",
             pending.nonce, owner, args[0], ticket);
    bool ok = authorized(message, args + 3 + EDL_SIZE) && radio_arm(args[0], ticket, now, meeting);
    venue_erase(ticket, sizeof ticket);
    venue_erase(message, sizeof message);
    if (ok) puts("A ARMED");
    return ok;
}

static bool wipe(const char *args, name_card_t *card, bool (*redraw)(void)) {
    size_t n = strspn(args, "abcdefghijklmnopqrstuvwxyz0123456789-");
    if (n < 3 || n > 64 || args[n] != ' ') return false;
    const char *op = args + n + 1;
    if (strlen(op) != 104 || strncmp(op, "return-", 7) ||
        strspn(op + 7, "0123456789abcdef") != 32 || op[39] != ' ') return false;
    char message[224], proof[65];
    snprintf(message, sizeof message, "edith-clear-v1\n%s\n%.*s\n%s\n%.39s",
             pending.nonce, (int)n, args, pending.id, op);
    if (!authorized(message, op + 40) || !clear_idle()) return false;
    name_clear(card);
    venue_erase(owner, sizeof owner);
    if (!redraw()) {
        // RAM is clear, but a failed panel may still retain the old image.
        puts("A PANEL");
        return true;
    }
    snprintf(message, sizeof message, "edith-wipe-v1\n%.*s\n%s\n%s\n%.39s",
             (int)n, args, pending.id, EDITH_UNIT_ID, op);
    close_challenge(card);
    if (!mac(message, proof)) return false;
    venue_erase(message, sizeof message);
    printf("A WIPED %s\n", proof);
    venue_erase(proof, sizeof proof);
    return true;
}

void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void)) {
    bool ok = false;
    if (!ready) {
        puts("A LOCKED");
        return;
    }
    if (!strncmp(line, "A HELLO ", 8)) {
        close_challenge(card);
        if (identify(line + 8, card)) return;
    } else if (pending.until > esp_timer_get_time()) {
        if (!strncmp(line, "A SHOW ", 7)) ok = issue(line + 7, card, redraw);
        else if (!strncmp(line, "A LINK ", 7)) ok = arm_link(line + 7, card, false);
        else if (!strncmp(line, "A MEET ", 7)) ok = arm_link(line + 7, card, true);
        else if (!strncmp(line, "A WIPE ", 7)) ok = wipe(line + 7, card, redraw);
    }
    close_challenge(card);
    if (!ok) puts("A ERR");
}
#endif
