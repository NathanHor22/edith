// One trusted desk, one challenge, one operation.
#include "assignment.h"
#include "agenda.h"
#include "fleet_wifi.h"
#include "update.h"
#include "outbox.h"
#include "recovery.h"
#include "power.h"
#include "esp_app_desc.h"
#include "esp_heap_caps.h"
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
const char *assignment_voice(void) { return NULL; }
const char *assignment_partner(void) { return NULL; }
const char *assignment_encounter(void) { return NULL; }
void assignment_init(void) {}
void assignment_health(const char *challenge, uint32_t now) {
    (void)challenge; (void)now;
    puts("A LOCKED");
}
bool assignment_has_records(void) { return false; }
void assignment_hint(const char *hint) { (void)hint; }
bool assignment_suggest(const name_card_t *card, uint32_t now, bool available) {
    (void)card; (void)now; (void)available;
    return false;
}
bool assignment_empty(const name_card_t *card) { return !card->visible && !card->lifetime_ms; }
void assignment_tick(name_card_t *card) { (void)card; }
const intro_t *assignment_introduction(const name_card_t *card, uint32_t now, bool next, bool close) {
    (void)card; (void)now; (void)next; (void)close;
    return NULL;
}
bool assignment_allows(const char *line) { (void)line; return true; }
void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void)) {
    (void)line; (void)card; (void)redraw;
    puts("A LOCKED");
}
#else
#include "edith_unit.h"

static bool ready;
static bool enrolled;
static char owner[33];
const char *assignment_voice(void) {
    return ready && owner[0] && outbox_healthy() && recovery_healthy() ? owner : NULL;
}
static approval_t candidate;
const char *assignment_partner(void) { return candidate.peer; }
const char *assignment_encounter(void) { return candidate.encounter; }
static shortlist_t shortlist;
static intro_t *selected_intro, *suggestion;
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
    uint8_t address[6], hash[32], seed[16];
    char id[25];
    if (esp_efuse_mac_get_default(address) != ESP_OK ||
        mbedtls_sha256(address, sizeof address, hash, 0)) return;
    hex(hash, 12, id);
    if (strcmp(id, EDITH_UNIT_ID + 5)) return;
    // Before power_init takes ownership of the ADC.
    bootloader_random_enable();
    esp_fill_random(boot.seed, sizeof boot.seed);
    esp_fill_random(seed, sizeof seed);
    bootloader_random_disable();
    enrolled = true;
    fleet_init(unit_key, boot.seed);
    ready = outbox_open(owner, unit_key, seed) && recovery_open(owner, unit_key, seed);
    venue_erase(seed, sizeof seed);
}

// Read-only worker status. Never consume a handoff challenge, access a
// receipt, start a radio or wake the screen. The desk verifies a fresh nonce.
bool assignment_report(const char *challenge, uint32_t now, char output[256]) {
    if (!enrolled || strlen(challenge) != 32 || strspn(challenge, "0123456789abcdef") != 32) {
        return false;
    }
    int mv, charging;
    power_snapshot(now, &mv, &charging);
    char record[160], tag[65];
    int n = snprintf(record, sizeof record, "edith-health-v1 %s %.31s %" PRIu32 " %d %d %u %d",
                     challenge, esp_app_get_description()->version,
                     (uint32_t)(esp_timer_get_time() / 1000000), mv, charging,
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                     (int)(ready && outbox_healthy() && recovery_healthy()));
    bool ok = n > 0 && (size_t)n < sizeof record && mac(record, tag);
    if (ok) snprintf(output, 256, "A HEALTH %s %s", record, tag);
    venue_erase(tag, sizeof tag);
    return ok;
}

void assignment_health(const char *challenge, uint32_t now) {
    char output[256];
    puts(assignment_report(challenge, now, output) ? output : "A LOCKED");
    venue_erase(output, sizeof output);
}

bool assignment_has_records(void) {
    return !ready || !outbox_healthy() || outbox_count() != 0 ||
           !recovery_healthy() || recovery_pending() || notes_count();
}

bool assignment_empty(const name_card_t *card) {
    return !owner[0] && !card->visible && !card->lifetime_ms && !pending.until && !outbox_count();
}

static void close_challenge(name_card_t *card) {
    venue_erase(&pending, sizeof pending);
    if (!card->visible) name_clear(card);
}

void assignment_tick(name_card_t *card) {
    if (pending.until && esp_timer_get_time() >= pending.until) close_challenge(card);
}

static bool met_peer(const char *peer) {
    for (unsigned i = 0; i < outbox_count(); ++i) {
        const approval_t *record = outbox_get(i);
        if (record && !strcmp(record->peer, peer)) return true;
    }
    return false;
}

void assignment_hint(const char *hint) {
    suggestion = NULL;
    if (strlen(hint) != 48 || strspn(hint, "0123456789abcdef") != 48) return;
    uint8_t input[48], digest[32];
    char check[33];
    memcpy(input, hint, 16);
    for (unsigned i=0; i<shortlist.count; ++i) {
        intro_t *entry = &shortlist.entries[i];
        memcpy(input+16, entry->peer, 32);
        if (mbedtls_sha256(input, sizeof input, digest, 0)) return;
        hex(digest, 16, check);
        if (!memcmp(check, hint+16, 32)) { suggestion = entry; break; }
    }
}

bool assignment_suggest(const name_card_t *card, uint32_t now, bool available) {
    intro_t *entry = suggestion;
    suggestion = NULL;
    if (!entry || !available || !card->visible || now-card->started_ms >= card->lifetime_ms ||
        selected_intro || !outbox_healthy() || !shortlist_available(entry, now) ||
        met_peer(entry->peer)) return false;
    entry->dismissed_at = now;
    entry->dismissed = true;
    selected_intro = entry;
    return true;
}

const intro_t *assignment_introduction(const name_card_t *card, uint32_t now, bool next, bool close) {
    if (!card->visible || now - card->started_ms >= card->lifetime_ms || !outbox_healthy() || close)
        selected_intro = NULL;
    else if (next) {
        if (selected_intro) {
            selected_intro->dismissed = true;
            selected_intro->dismissed_at = now;
            selected_intro = NULL;
            return NULL;
        }
        selected_intro = NULL;
        for (unsigned i = 0; i < shortlist.count; ++i) {
            intro_t *entry = &shortlist.entries[i];
            if (shortlist_available(entry, now) && !met_peer(entry->peer)) {
                selected_intro = entry;
                break;
            }
        }
    }
    return selected_intro;
}

bool assignment_allows(const char *line) {
    return ready && outbox_healthy() && recovery_healthy() && (!owner[0] || !strcmp(owner, pending.id)) &&
           pending.until > esp_timer_get_time() &&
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
    fleet_clear();
    agenda_clear();
    venue_erase(&candidate, sizeof candidate);
    suggestion = NULL;
    venue_erase(&shortlist, sizeof shortlist);
    selected_intro = NULL;
    return radio_clear_idle() && edith_question_clear_idle() && venue_live_clear_idle();
}

static bool load_shortlist(const char *args, const name_card_t *card) {
    if (!card->visible || !owner[0] || strcmp(owner, pending.id)) return false;
    size_t len = strcspn(args, " ");
    if (!len || len > INTRO_CAP * INTRO_ROW || args[len] != ' ') return false;
    char payload[INTRO_CAP * INTRO_ROW + 1], message[288];
    memcpy(payload, args, len);
    payload[len] = 0;
    int wrote = snprintf(message, sizeof message, "edith-shortlist-v1\n%s\n%s\n%s",
                         pending.nonce, owner, payload);
    if (wrote <= 0 || (size_t)wrote >= sizeof message || !authorized(message, args + len + 1) ||
        !shortlist_decode(&shortlist, payload, owner)) return false;
    suggestion = NULL;
    selected_intro = NULL;
    puts("A SHORTLIST OK");
    return true;
}

static bool issue(const char *grant, name_card_t *card, bool (*redraw)(void)) {
    if ((owner[0] && strcmp(owner, pending.id)) || card->visible || card->rows != NAME_H) return false;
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

static bool persist(void) {
    bool ok = outbox_append(owner, &candidate);
    venue_erase(&candidate, sizeof candidate);
    return ok;
}

static bool arm_link(const char *args, const name_card_t *card, bool meeting, bool save) {
    const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    uint32_t elapsed = now - card->started_ms;
    if (!card->visible || !owner[0] || strcmp(owner, pending.id) ||
        elapsed >= card->lifetime_ms || card->lifetime_ms - elapsed < (meeting ? 135000 : 70000) ||
        strlen(args) != 2 + EDL_SIZE + 1 + (save ? 42 : 0) + 64 ||
        args[1] != ' ' || args[2 + EDL_SIZE] != ' ')
        return false;
    char message[288], ticket[EDL_SIZE + 1] = {0};
    memcpy(ticket, args + 2, EDL_SIZE);
    const char *purpose = save ? "edith-save-v1" : meeting ? "edith-meet-v1" : "edith-link-v1";
    int used = snprintf(message, sizeof message, "%s\n%s\n%s\n%c\n%s", purpose,
             pending.nonce, owner, args[0], ticket);
    const char *grant = args + 3 + EDL_SIZE;
    approval_t record = {0};
    bool ok = true;
    if (save) {
        // 32 hex peer ID, 8 hex consent version, one share-mask digit.
        uint8_t digest[32];
        ok = outbox_count() < OUTBOX_CAP && grant[41] == ' ' &&
             strspn(grant, "0123456789abcdef") == 41 && grant[40] <= '7' &&
             memcmp(owner, grant, 32) && !mbedtls_sha256((const uint8_t *)ticket, EDL_SIZE, digest, 0);
        if (ok) {
            memcpy(record.peer, grant, 32);
            hex(digest, 16, record.encounter);
            record.share = (uint8_t)(grant[40] - '0');
            ok = sscanf(grant + 32, "%8" SCNx32, &record.version) == 1 && record.version;
        }
        snprintf(message + used, sizeof message - used, "\n%.41s", grant);
        grant += 42;
    }
    ok = ok && authorized(message, grant) &&
         radio_arm(args[0], ticket, now, meeting, save ? persist : NULL);
    if (ok) candidate = record;
    venue_erase(ticket, sizeof ticket);
    venue_erase(message, sizeof message);
    if (ok) puts("A ARMED");
    return ok;
}

static bool receipt_id(const approval_t *row, char id[33]) {
    uint8_t hash[32];
    char pair[66];
    snprintf(pair, sizeof pair, "%s\n%s", row->encounter, owner);
    if (mbedtls_sha256((const uint8_t *)pair, 65, hash, 0)) return false;
    hex(hash, 16, id);
    return true;
}

static bool read_row(const char *args) {
    if (notes_count()) return false; // reconcile private notes before preparing a return
    // Only a fresh grant for this assignment, event and index can export a row.
    size_t n = strspn(args, "abcdefghijklmnopqrstuvwxyz0123456789-");
    if (n < 3 || n > 64 || args[n] != ' ' || strlen(args + n + 1) != 67 ||
        strspn(args + n + 1, "0123456789") != 2 || args[n + 3] != ' ') return false;
    unsigned i = (args[n + 1] - '0') * 10 + args[n + 2] - '0';
    char message[288];
    snprintf(message, sizeof message, "edith-read-v1\n%s\n%.*s\n%s\n%.2s",
             pending.nonce, (int)n, args, pending.id, args + n + 1);
    if (!authorized(message, args + n + 4) || i > outbox_count()) return false;
    if (i == outbox_count()) {
        puts("A END");
        return true;
    }
    const approval_t *row = outbox_get(i);
    char id[33], tag[65];
    if (!row || !receipt_id(row, id)) return false;
    // Sign the same canonical v1 receipt as the venue. The event is supplied
    // by the authenticated desk so the badge never has to store its name.
    static const char *fields[] = {"", "email", "phone", "email,phone", "linkedin",
        "email,linkedin", "linkedin,phone", "email,linkedin,phone"};
    if (row->share >= 8) return false;
    uint8_t key[32], raw[32];
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    snprintf(message, sizeof message, "edith-compact-receipt-v1\n%.*s\n%s", (int)n, args, owner);
    if (!md || mbedtls_md_hmac(md, unit_key, sizeof unit_key, (uint8_t *)message, strlen(message), key))
        return false;
    int len = snprintf(message, sizeof message, "edith-receipt-v1\n%s\n%.*s\n%s\n%s\n%s\napprove\n%" PRIu32 "\n%s",
                       id, (int)n, args, row->encounter, owner, row->peer, row->version, fields[row->share]);
    bool ok = len > 0 && (size_t)len < sizeof message &&
              !mbedtls_md_hmac(md, key, sizeof key, (uint8_t *)message, len, raw);
    venue_erase(key, sizeof key);
    if (!ok) return false;
    hex(raw, sizeof raw, tag);
    venue_erase(raw, sizeof raw);
    printf("A ROW %s %s %s %" PRIu32 " %u %s\n", id, row->encounter, row->peer,
           row->version, (unsigned)row->share, tag);
    return true;
}

static bool inventory(char digest[65]) {
    char ids[OUTBOX_CAP * 32 + 1];
    uint8_t hash[32];
    for (unsigned i = 0; i < outbox_count(); ++i) {
        const approval_t *row = outbox_get(i);
        if (!row || !receipt_id(row, ids + 32 * i)) return false;
    }
    if (mbedtls_sha256((uint8_t *)ids, outbox_count() * 32, hash, 0)) return false;
    hex(hash, sizeof hash, digest);
    return true;
}

static bool wipe(const char *args, name_card_t *card, bool (*redraw)(void)) {
    size_t n = strspn(args, "abcdefghijklmnopqrstuvwxyz0123456789-");
    if (n < 3 || n > 64 || args[n] != ' ') return false;
    const char *op = args + n + 1;
    if (strlen(op) != 104 || strncmp(op, "return-", 7) ||
        strspn(op + 7, "0123456789abcdef") != 32 || op[39] != ' ') return false;
    char message[288], proof[65];
    int used = snprintf(message, sizeof message, "edith-clear-v1\n%s\n%.*s\n%s\n%.39s",
             pending.nonce, (int)n, args, pending.id, op);
    if (outbox_count()) {
        char digest[65];
        if (!inventory(digest)) return false;
        snprintf(message + used, sizeof message - used, "\n%s", digest);
    }
    if (!authorized(message, op + 40) || !clear_idle() || !edith_question_return() ||
        !outbox_clear()) return false;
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
    if (!ready || !outbox_healthy() || !recovery_healthy()) {
        puts("A LOCKED");
        return;
    }
    bool empty = assignment_empty(card);
#ifdef EDITH_UPDATES
    if (!strncmp(line, "A BOOT ", 7) || !strncmp(line, "A CONFIRM ", 10)) {
        if (!empty || !update_command(line)) puts("A ERR");
        return;
    }
#endif
    if (update_locked()) {
        puts("A BUSY");
        return;
    }
    if (fleet_command(line, empty)) return;
    if (!strncmp(line, "A HELLO ", 8)) {
        close_challenge(card);
        if (identify(line + 8, card)) return;
    } else if (pending.until > esp_timer_get_time()) {
        if (!strncmp(line, "A SHOW ", 7)) ok = issue(line + 7, card, redraw);
        else if (!strncmp(line, "A LINK ", 7)) ok = arm_link(line + 7, card, false, false);
        else if (!strncmp(line, "A MEET ", 7)) ok = arm_link(line + 7, card, true, false);
        else if (!strncmp(line, "A SAVE ", 7)) ok = arm_link(line + 7, card, true, true);
        else if (!strncmp(line, "A SHORTLIST ", 12)) ok = load_shortlist(line + 12, card);
        else if (!strncmp(line, "A READ ", 7)) ok = read_row(line + 7);
        else if (!strncmp(line, "A WIPE ", 7)) ok = wipe(line + 7, card, redraw);
    }
    close_challenge(card);
    if (!ok) puts("A ERR");
}
#endif
