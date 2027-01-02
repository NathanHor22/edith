#pragma once
#include <stdbool.h>
#include <stdint.h>

// One 5 s sample per wearer. Overflow and close ties are ambiguous.
typedef struct {
    struct { uint8_t id[8], count; uint32_t last; int sum; } peers[24];
    unsigned used;
    bool overflow;
} scout_t;

bool scout_parse(const char *token, uint8_t id[8]);
void scout_seen(scout_t *sample, const uint8_t id[8], int strength, uint32_t now);
bool scout_best(scout_t *sample, uint8_t id[8], uint32_t now);
