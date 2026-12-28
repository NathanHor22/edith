#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { INTRO_CAP = 5, INTRO_ROW = 39, INTRO_COOLDOWN_MS = 15 * 60 * 1000 };
typedef struct {
    char peer[33];
    uint16_t code;
    uint8_t symbol, reason, topic;
    bool dismissed;
    uint32_t dismissed_at;
} intro_t;

typedef struct {
    intro_t entries[INTRO_CAP];
    unsigned count;
} shortlist_t;

// A failed decode leaves the active list intact.
bool shortlist_decode(shortlist_t *list, const char *payload, const char *owner);
bool shortlist_available(const intro_t *intro, uint32_t now);
