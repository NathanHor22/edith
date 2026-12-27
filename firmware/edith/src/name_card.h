#pragma once
#include <stdbool.h>
#include <stdint.h>

// Two 4-bit ink coverage values per byte, high nibble first.
enum { NAME_W = 168, NAME_H = 50, NAME_STRIDE = NAME_W / 2 };
typedef struct {
    uint8_t bytes[4 + NAME_H * NAME_STRIDE]; // big-endian lifetime, then rows
    uint32_t started_ms, lifetime_ms;
    unsigned rows;
    bool visible;
} name_card_t;

typedef enum { NAME_ERROR, NAME_BEGIN, NAME_ROW, NAME_SHOW, NAME_CLEAR } name_result_t;
name_result_t name_receive(name_card_t *card, const char *line, uint32_t now);
bool name_expire(name_card_t *card, uint32_t now);
void name_clear(name_card_t *card);
