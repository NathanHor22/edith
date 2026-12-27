// ST7789 bit-banged SPI, ESP32-S3-LCD-1.54. From the bench probe; no display and IMU pins overlap.
// Startup draws block; count updates go through a small queue drawn a few pixels per loop pass,
// so sampling never stalls long enough to trip the detector's gap reset.
#define CLK         (1u << 6)  // GPIO38
#define DIN         (1u << 7)  // GPIO39
#define RES         (1u << 8)  // GPIO40
#define DC          (1u << 13) // GPIO45
#define BL          (1u << 14) // GPIO46
#define CS          (1u << 21) // GPIO21, bank 0
#define BG          0x0843
#define WHITE       0xffff
#define MINT        0x5ff2
#define SLATE       0x326b
#define SOFT        0xa639
#define AMBER       0xfd20
#define STEP_PIXELS 48 // ~0.4 ms of bit-banging per loop pass; a sample is ~2.2 ms
static void outpin(int n) {
    GPIO(0x74 + 4 * n) = 0;
    GPIO(0x554 + 4 * n) = 0x500;
    REG(0x60009004u + 4 * n) = 0x1a00;
    if (n < 32)
        GPIO(0x24) = 1u << n;
    else
        GPIO(0x30) = 1u << (n - 32);
}
static inline void lcdbyte(u8 b) {
    for (unsigned f = 0x80; f; f >>= 1) {
        if (b & f)
            hi(DIN);
        else
            lo(DIN);
        hi(CLK);
        lo(CLK);
    }
}
static void command(u8 cmd) {
    lo(DC);
    lcdbyte(cmd);
    hi(DC);
}
static inline void word(unsigned v) {
    lcdbyte(v >> 8);
    lcdbyte(v);
}
static void window(int x, int y, int w, int h) {
    command(0x2a);
    word(x);
    word(x + w - 1);
    command(0x2b);
    word(y);
    word(y + h - 1);
    command(0x2c);
}
static void rect(int x, int y, int w, int h, int color) {
    window(x, y, w, h);
    for (int i = w * h; i > 0; i--)
        word(color);
}
#include "font.h"
static void glyph(int x, int y, char ch, int scale, int color) {
    int k = glyph_index(ch);
    if (k < 0) return;
    for (int i = 0; i < 7; i++)
        for (int j = 0; j < 5; j++)
            if (font[k][i] & (16 >> j)) rect(x + scale * j, y + scale * i, scale, scale, color);
}
static void center(const char *s, int y, int scale, int color) {
    int len = 0;
    while (s[len])
        len++;
    int x = (240 - (len * 6 - 1) * scale) / 2;
    while (*s) {
        glyph(x, y, *s++, scale, color);
        x += scale * 6;
    }
}

typedef struct {
    u8 x, y, w, h;
    unsigned short c;
} Box;
static Box q[128];
static u32 qn, qi, left, ack, shown;
static int bar = -1; // colour of the status bar on screen, -1 if not drawn
static void box(int x, int y, int w, int h, unsigned c) {
    if (qn >= sizeof q / sizeof q[0]) return;
    Box *b = &q[qn++];
    b->x = x;
    b->y = y;
    b->w = w;
    b->h = h;
    b->c = c;
}
static void draw_step(void) {
    int n = STEP_PIXELS;
    if (!left && qi == qn && !ack) return;
    GPIO(0xc) = CS;
    while (n > 0) {
        if (!left) {
            if (qi == qn) break;
            Box *b = &q[qi];
            window(b->x, b->y, b->w, b->h);
            left = b->w * b->h;
        }
        for (; n > 0 && left; n--, left--)
            word(q[qi].c);
        if (!left) qi++;
    }
    GPIO(0x8) = CS;
    if (qi == qn && !left) {
        qi = qn = 0;
        if (ack) {
            ack = 0;
            begin('D');
            num(shown, 4);
            num((GPIO(0x40) & BL) ? 1 : 0, 1);
            flush();
        }
    }
}
// Count field: 17x7 cells of 10 px (3 digits at scale 10), number centred, every pixel drawn once.
#define FX 35
#define FY 70
static void show(u32 v) {
    char d[3];
    int len = 0;
    if (v > 999) v = 999;
    shown = v;
    do {
        d[2 - len++] = '0' + v % 10;
        v /= 10;
    } while (v);
    int off = (17 - (len * 6 - 1)) / 2;
    qi = qn = left = 0;
    ack = 1;  // newest count wins; the field is redrawn whole
    bar = -1; // the reset may have dropped a queued status bar
    for (int r = 0; r < 7; r++) {
        int run = 0, prev = -1;
        for (int c = 0; c <= 17; c++) {
            int k = c - off, on = 0;
            if (c < 17 && k >= 0 && k < len * 6 - 1 && k % 6 < 5)
                on = (font[glyph_index(d[3 - len + k / 6])][r] >> (4 - k % 6)) &
                     1; // d holds only '0'..'9'
            if (c == 17) on = -2;
            if (on != prev) {
                if (prev >= 0)
                    box(FX + run * 10, FY + r * 10, (c - run) * 10, 10,
                        prev ? (shown ? MINT : WHITE) : BG);
                run = c;
                prev = on;
            }
        }
    }
}
// Status bar under the count: green when a tap will count. Queued only when idle, so it never
// delays a count redraw.
static void status(int color) {
    if (qi != qn || left || bar == color) return;
    box(FX, 152, 170, 8, color);
    bar = color;
}
static void pulse(int on) {
    box(210, 22, 8, 8, on ? MINT : SLATE);
}
static void screen_start(void) {
    GPIO(0x8) = CS;
    lo(CLK | DIN | BL);
    hi(RES | DC);
    outpin(21);
    outpin(38);
    outpin(39);
    outpin(40);
    outpin(45);
    outpin(46);
    delay(3000);
    lo(RES);
    delay(10000);
    hi(RES);
    delay(65000);
    GPIO(0xc) = CS;
    command(0x01);
    delay(65000);
    command(0x11);
    delay(65000);
    command(0x36);
    lcdbyte(0x00);
    command(0x3a);
    lcdbyte(0x55);
    command(0x21);
    command(0x13);
    rect(0, 0, 240, 240, BG);
    center("TAP COUNT", 15, 3, MINT);
    center("HOLD UPRIGHT", 180, 2, WHITE);
    center("TAP WHEN GREEN", 206, 2, SOFT);
    command(0x29);
    delay(10000);
    hi(BL);
    GPIO(0x8) = CS;
}
