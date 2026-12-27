#include "name_card.h"
#include "checksum.h"
#include <string.h>

void name_clear(name_card_t *card) {
    volatile uint8_t *p = (volatile uint8_t *)card;
    for (size_t i = 0; i < sizeof *card; i++) p[i] = 0;
}

bool name_expire(name_card_t *card, uint32_t now) {
    if (!card->lifetime_ms) return false;
    uint32_t elapsed = now - card->started_ms;
    if (elapsed < card->lifetime_ms && (card->visible || elapsed < 10000)) return false;
    bool redraw = card->visible;
    name_clear(card);
    return redraw;
}

static bool decode(const char *hex, uint8_t *out, size_t count) {
    for (size_t i = 0; i < count * 2; i++) {
        unsigned char c = (unsigned char)hex[i];
        if (c >= '0' && c <= '9') c -= '0';
        else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
        else return false;
        if (i % 2) out[i / 2] |= c;
        else out[i / 2] = (uint8_t)(c << 4);
    }
    return true;
}

static uint32_t number(const uint8_t *p) {
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

name_result_t name_receive(name_card_t *card, const char *line, uint32_t now) {
    if (!strcmp(line, "I CLEAR")) {
        name_clear(card);
        return NAME_CLEAR;
    }
    // Staff must deliberately clear the last card before showing another.
    if (card->visible) return NAME_ERROR;
    name_expire(card, now);
    size_t len = strlen(line);
    if (!card->lifetime_ms && len == 16 && !memcmp(line, "I BEGIN ", 8) &&
        decode(line + 8, card->bytes, 4)) {
        uint32_t seconds = number(card->bytes);
        if (seconds && seconds <= 86400) {
            card->started_ms = now;
            card->lifetime_ms = seconds * 1000;
            return NAME_BEGIN;
        }
    } else if (card->lifetime_ms && len == 9 + 2 * NAME_STRIDE &&
               !memcmp(line, "I ROW ", 6) && line[8] == ' ' && card->rows < NAME_H) {
        uint8_t row;
        if (decode(line + 6, &row, 1) && row == card->rows &&
            decode(line + 9, card->bytes + 4 + row * NAME_STRIDE, NAME_STRIDE)) {
            card->rows++;
            return NAME_ROW;
        }
    } else if (card->rows == NAME_H && len == 15 && !memcmp(line, "I SHOW ", 7)) {
        uint8_t check[4];
        if (decode(line + 7, check, 4) && number(check) == edith_crc32(card->bytes, sizeof card->bytes)) {
            for (size_t i = 4; i < sizeof card->bytes; i++) {
                if (card->bytes[i]) {
                    card->visible = true;
                    return NAME_SHOW;
                }
            }
        }
    }
    name_clear(card);
    return NAME_ERROR;
}
