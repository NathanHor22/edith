#include "card.h"
#include "../../b01/font.h"
#include <string.h>

#define BG    0x0843 // B01 palette
#define WHITE 0xffff
#define MINT  0x5ff2
#define SOFT  0xa639
#define AMBER 0xfd20

typedef struct {
    uint16_t *buf;
    int y0, rows;
} strip_t;

// Fills the part of the rectangle that falls inside the strip.
static void rect(const strip_t *s, int x, int y, int w, int h, uint16_t c) {
    int top = y > s->y0 ? y : s->y0, end = y + h < s->y0 + s->rows ? y + h : s->y0 + s->rows;
    int left = x > 0 ? x : 0, right = x + w < CARD_W ? x + w : CARD_W;
    for (int r = top; r < end; r++)
        for (int i = left; i < right; i++)
            s->buf[(r - s->y0) * CARD_W + i] = c;
}

static int width(const char *t, int scale) {
    return ((int)strlen(t) * 6 - 1) * scale;
}

static void text(const strip_t *s, const char *t, int x, int y, int scale, uint16_t c) {
    for (; *t; t++, x += 6 * scale) {
        if (*t == '+' || *t == '-') {
            rect(s, x, y + 3 * scale, 5 * scale, scale, c);
            if (*t == '+') rect(s, x + 2 * scale, y + scale, scale, 5 * scale, c);
            continue;
        }
        if (*t == '\'') { // the B01 font has no apostrophe
            rect(s, x + 2 * scale, y, scale, 2 * scale, c);
            continue;
        }
        int k = glyph_index(*t);
        if (k < 0) continue;
        for (int r = 0; r < 7; r++)
            for (int j = 0; j < 5; j++)
                if (font[k][r] & (16 >> j)) rect(s, x + j * scale, y + r * scale, scale, scale, c);
    }
}

static void centred(const strip_t *s, const char *t, int y, int scale, uint16_t c) {
    text(s, t, (CARD_W - width(t, scale)) / 2, y, scale, c);
}

// Outlined label, 26 px tall, text at scale 2.
static void tag(const strip_t *s, int x, int y, const char *t, uint16_t c) {
    int w = width(t, 2) + 16;
    rect(s, x, y, w, 2, c);
    rect(s, x, y + 24, w, 2, c);
    rect(s, x, y, 2, 26, c);
    rect(s, x + w - 2, y, 2, 26, c);
    text(s, t, x + 8, y + 6, 2, c);
}

void card_render(uint16_t *buf, int y0, int rows) {
    strip_t s = {buf, y0, rows};
    rect(&s, 0, y0, CARD_W, rows, BG);
    centred(&s, "EDITH", 20, 3, MINT);
    rect(&s, 96, 54, 48, 2, MINT);
    centred(&s, "NATHAN", 80, 5, WHITE); // sample name for the demo
    centred(&s, "EVEN IN DENIAL", 136, 2, SOFT);
    centred(&s, "I'M THE HERO", 156, 2, SOFT);
    tag(&s, 35, 192, "DEMO", AMBER); // 62 px wide
    tag(&s, 107, 192, "OFFLINE", SOFT);
}

void card_prompt(uint16_t *buf, int y0, int rows, const char *heading, const char *action,
                 const char *detail, int recording) {
    strip_t s = {buf, y0, rows};
    uint16_t accent = recording ? 0xfaa9 : MINT;
    rect(&s, 0, y0, CARD_W, rows, BG);
    centred(&s, "EDITH", 18, 2, SOFT);
    rect(&s, 86, 48, 68, 4, accent);
    centred(&s, heading, 80, strlen(heading) <= 13 ? 3 : 2, accent);
    centred(&s, action, 126, strlen(action) <= 13 ? 3 : 2, WHITE);
    centred(&s, detail, 189, 2, SOFT);
}
