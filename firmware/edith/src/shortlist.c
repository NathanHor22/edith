#include "shortlist.h"
#include <string.h>

static int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

bool shortlist_decode(shortlist_t *list, const char *payload, const char *owner) {
    shortlist_t parsed = {0};
    size_t len = strlen(payload);
    if (strcmp(payload, "-")) {
        if (!len || len % INTRO_ROW || len > INTRO_CAP * INTRO_ROW) return false;
        for (; parsed.count < len / INTRO_ROW; payload += INTRO_ROW, ++parsed.count) {
            intro_t *entry = &parsed.entries[parsed.count];
            if (strspn(payload, "0123456789abcdef") < 32 || !memcmp(payload, owner, 32))
                return false;
            memcpy(entry->peer, payload, 32);
            unsigned code = 0;
            for (unsigned i = 32; i < 36; ++i) {
                if (payload[i] < '0' || payload[i] > '9') return false;
                code = 10 * code + (unsigned)(payload[i] - '0');
            }
            int symbol = hex_digit(payload[36]);
            int reason = hex_digit(payload[37]);
            int topic = hex_digit(payload[38]);
            if (!code || symbol < 0 || symbol > 4 || reason < 0 || reason > 8 ||
                topic < 0 || topic > 11) return false;
            entry->code = (uint16_t)code;
            entry->symbol = (uint8_t)symbol;
            entry->reason = (uint8_t)reason;
            entry->topic = (uint8_t)topic;
            for (unsigned i = 0; i < parsed.count; ++i)
                if (parsed.entries[i].code == entry->code ||
                    !strcmp(parsed.entries[i].peer, entry->peer)) return false;
        }
    }
    *list = parsed;
    return true;
}

bool shortlist_available(const intro_t *intro, uint32_t now) {
    return !intro->dismissed || now - intro->dismissed_at >= INTRO_COOLDOWN_MS;
}
