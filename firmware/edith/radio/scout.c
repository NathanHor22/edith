#include "scout.h"
#include <string.h>

bool scout_parse(const char *token, uint8_t id[8]) {
    static const char hex[] = "0123456789abcdef";
    if (strlen(token) != 16) return false;
    for (unsigned i=0; i<8; ++i) {
        const char *a = strchr(hex, token[2*i]), *b = strchr(hex, token[2*i+1]);
        if (!a || !b) return false;
        id[i] = (uint8_t)((a-hex)*16 + (b-hex));
    }
    return true;
}

void scout_seen(scout_t *s, const uint8_t id[8], int strength, uint32_t now) {
    if (strength < -64 || strength >= 0) return;
    unsigned i = 0;
    while (i < s->used && memcmp(s->peers[i].id, id, 8)) ++i;
    if (i == sizeof s->peers / sizeof s->peers[0]) { s->overflow = true; return; }
    if (i == s->used) {
        memcpy(s->peers[i].id, id, 8);
        ++s->used;
    } else if (now - s->peers[i].last < 150 || s->peers[i].count >= 32) return;
    s->peers[i].last = now;
    s->peers[i].sum += strength;
    ++s->peers[i].count;
}

bool scout_best(scout_t *s, uint8_t id[8], uint32_t now) {
    int first = -100, second = -100;
    unsigned best = 0;
    for (unsigned i=0; i<s->used; ++i) {
        if (now - s->peers[i].last > 3000) continue;
        int mean = s->peers[i].sum / s->peers[i].count;
        if (mean > first) { second = first; first = mean; best = i; }
        else if (mean > second) second = mean;
    }
    bool ok = !s->overflow && first >= -60 && first-second >= 6 && s->peers[best].count >= 3;
    if (ok) memcpy(id, s->peers[best].id, 8);
    memset(s, 0, sizeof *s);
    return ok;
}
