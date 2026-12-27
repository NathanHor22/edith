// Host tests for the portable EDITH B02 logic: wake policy, button debounce and the card.
#include "card.h"
#include "wake.h"
#include <stdio.h>
#include <string.h>

static int fails;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            printf("FAIL line %d: %s\n", __LINE__, #c);                                            \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)
#define DT 50u // 20 Hz polling, as on the badge

typedef struct {
    wake_t w;
    uint32_t t;
    unsigned seed;
} Sim;

// Postures in mg. The screen faces up when Z is negative.
#define HANG  0, -1000, 0   // on a lanyard: screen vertical
#define FLAT  0, 0, -1000   // on a desk, screen up
#define VIEW  0, -707, -707 // held at 45 degrees, screen towards the eyes
#define DOWN  0, 0, 1000    // face down
#define STAND 0, -500, -866 // 30 degrees from facing up: a desk stand inside the view range
#define BAND  0, -924, -383 // 67 degrees from facing up: between rest and view

static void start(Sim *s, uint32_t t) {
    s->t = t;
    s->seed = 1;
    wake_init(&s->w, t);
}
static int noise(Sim *s, int amp) {
    s->seed = s->seed * 1103515245u + 12345u;
    return amp ? (int)((s->seed >> 16) % (2u * amp + 1)) - amp : 0;
}
static void hold(Sim *s, unsigned ms, int x, int y, int z, int amp) {
    for (unsigned i = 0; i < ms / DT; i++) {
        wake_accel(&s->w, s->t, x + noise(s, amp), y + noise(s, amp), z + noise(s, amp));
        wake_update(&s->w, s->t);
        s->t += DT;
    }
}
// Linear move between two postures, then normalised close enough to 1 g by the endpoints.
static void move(Sim *s, unsigned ms, int x0, int y0, int z0, int x1, int y1, int z1) {
    unsigned n = ms / DT;
    for (unsigned i = 1; i <= n; i++) {
        int x = x0 + (x1 - x0) * (int)i / (int)n, y = y0 + (y1 - y0) * (int)i / (int)n,
            z = z0 + (z1 - z0) * (int)i / (int)n;
        wake_accel(&s->w, s->t, x, y, z);
        wake_update(&s->w, s->t);
        s->t += DT;
    }
}
static unsigned lifts(Sim *s) {
    return s->w.count[WAKE_LIFT];
}
// Boot wake times out while the badge rests.
static void settle(Sim *s, int x, int y, int z) {
    hold(s, WAKE_AWAKE_MS + WAKE_COOLDOWN_MS + 200, x, y, z, 10);
}

static void test_display(void) {
    wake_t w;
    wake_init(&w, 1000);
    CHECK(w.on && w.reason == WAKE_BOOT && w.count[WAKE_BOOT] == 1);
    wake_update(&w, 1000 + WAKE_AWAKE_MS - 1);
    CHECK(w.on);
    wake_update(&w, 1000 + WAKE_AWAKE_MS);
    CHECK(!w.on); // sleeps 6 s after boot
    wake_update(&w, 60000);
    CHECK(!w.on); // and stays dark

    wake_request(&w, 70000, WAKE_BUTTON);
    CHECK(w.on && w.reason == WAKE_BUTTON);
    wake_update(&w, 74000);
    wake_request(&w, 74000, WAKE_SERIAL); // a new wake extends
    wake_update(&w, 79000);
    CHECK(w.on);
    wake_update(&w, 80000);
    CHECK(!w.on && w.count[WAKE_BUTTON] == 1 && w.count[WAKE_SERIAL] == 1);

    wake_init(&w, 0u - 3000u); // timeout across the 32-bit wrap
    wake_update(&w, 2999);
    CHECK(w.on);
    wake_update(&w, 3000);
    CHECK(!w.on);
}

static void test_lift(void) {
    Sim s;

    start(&s, 0); // from the lanyard
    settle(&s, HANG);
    CHECK(!s.w.on);
    move(&s, 400, HANG, VIEW);
    hold(&s, 100, VIEW, 10);
    CHECK(!s.w.on); // the view began partway through the move: not held long enough yet
    hold(&s, 200, VIEW, 10);
    CHECK(s.w.on && s.w.reason == WAKE_LIFT && lifts(&s) == 1);
    hold(&s, WAKE_AWAKE_MS + DT, VIEW, 10);
    CHECK(!s.w.on); // sleeps on time while still held
    hold(&s, 20000, VIEW, 10);
    CHECK(!s.w.on && lifts(&s) == 1); // holding does not wake it again
    move(&s, 400, VIEW, HANG);
    hold(&s, 1000, HANG, 10);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(s.w.on && lifts(&s) == 2); // re-armed by a new rest

    start(&s, 0); // from the desk
    settle(&s, FLAT);
    move(&s, 600, FLAT, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(s.w.on && lifts(&s) == 1);

    start(&s, 0); // lingering just short of the viewing angle: the rest is too old
    settle(&s, HANG);
    move(&s, 400, HANG, BAND);
    hold(&s, 3000, BAND, 10);
    move(&s, 400, BAND, VIEW);
    hold(&s, 1000, VIEW, 10);
    CHECK(lifts(&s) == 0);

    start(&s, 0); // passing through the viewing angle
    settle(&s, HANG);
    move(&s, 200, HANG, VIEW);
    hold(&s, 80, VIEW, 10);
    move(&s, 200, VIEW, HANG);
    hold(&s, 2000, HANG, 10);
    CHECK(lifts(&s) == 0);

    start(&s, 0); // shaking at the viewing angle is not a steady hold
    settle(&s, HANG);
    move(&s, 400, HANG, VIEW);
    hold(&s, 2000, VIEW, 200);
    CHECK(lifts(&s) == 0);

    start(&s, 0); // a tilted desk stand never rested first
    hold(&s, 30000, STAND, 10);
    CHECK(lifts(&s) == 0 && !s.w.on);

    start(&s, 0); // face down and flat are rests, not views
    hold(&s, 10000, DOWN, 10);
    move(&s, 400, DOWN, FLAT);
    hold(&s, 10000, FLAT, 10);
    CHECK(lifts(&s) == 0);

    start(&s, 0); // too soon after the display slept
    settle(&s, HANG);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(lifts(&s) == 1);
    move(&s, 400, VIEW, HANG);
    while (s.w.on)
        hold(&s, DT, HANG, 10);
    CHECK(s.w.cooling);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(lifts(&s) == 1);

    start(&s, 0); // walking: swinging on the lanyard with steps of +-0.3 g, for a minute
    settle(&s, HANG);
    for (int i = 0; i < 1500; i++) {
        int sway = (i % 25 < 12 ? i % 25 : 25 - i % 25) * 40 - 240; // +-14 degrees, 1 s period
        wake_accel(&s.w, s.t, noise(&s, 300), -1000 + noise(&s, 300), sway + noise(&s, 300));
        wake_update(&s.w, s.t);
        s.t += DT;
    }
    CHECK(lifts(&s) == 0);

    start(&s, 0u - 5000u); // gesture across the 32-bit wrap
    settle(&s, HANG);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(s.w.on && lifts(&s) == 1);

    start(&s, 0); // a failed read is not a posture
    settle(&s, HANG);
    hold(&s, 5000, 0, 0, 0, 0);
    CHECK(lifts(&s) == 0);
}

static void test_button(void) {
    button_t b;
    uint32_t t = 100;
    int presses = 0, longs = 0;
    button_init(&b, t, false);
    for (int i = 0; i < 20; i++, t++) { // contact bounce, then held 100 ms
        int e = button_feed(&b, t, i % 3 != 0);
        presses += e == BUTTON_PRESS;
    }
    for (int i = 0; i < 100; i++, t++)
        presses += button_feed(&b, t, true) == BUTTON_PRESS;
    CHECK(presses == 1);
    for (int i = 0; i < 100; i++, t++)
        button_feed(&b, t, false);
    for (int i = 0; i < 20; i++, t++) // a 20 ms glitch is ignored
        presses += button_feed(&b, t, true) == BUTTON_PRESS;
    for (int i = 0; i < 100; i++, t++)
        presses += button_feed(&b, t, false) == BUTTON_PRESS;
    CHECK(presses == 1);

    for (int i = 0; i < 2500; i++, t++) { // held 2.5 s: one press, one long
        int e = button_feed(&b, t, true);
        presses += e == BUTTON_PRESS;
        longs += e == BUTTON_LONG;
    }
    CHECK(presses == 2 && longs == 1);
    for (int i = 0; i < 100; i++, t++)
        button_feed(&b, t, false);

    button_init(&b, t, true); // power key still held from turning the badge on
    for (int i = 0; i < 5000; i++, t++)
        longs += button_feed(&b, t, true) == BUTTON_LONG;
    CHECK(longs == 1); // no power-down until released and held again
    for (int i = 0; i < 100; i++, t++)
        button_feed(&b, t, false);
    for (int i = 0; i < 2100; i++, t++)
        longs += button_feed(&b, t, true) == BUTTON_LONG;
    CHECK(longs == 2);
}

static uint16_t full[CARD_W * CARD_H + 16], part[CARD_W * CARD_H];

static int count(int x0, int y0, int w, int h, uint16_t c) {
    int n = 0;
    for (int y = y0; y < y0 + h; y++)
        for (int x = x0; x < x0 + w; x++)
            n += full[y * CARD_W + x] == c;
    return n;
}

static void test_card(void) {
    for (int i = 0; i < CARD_W * CARD_H + 16; i++)
        full[i] = 0x1234;
    card_render(full, 0, CARD_H);
    for (int i = CARD_W * CARD_H; i < CARD_W * CARD_H + 16; i++)
        CHECK(full[i] == 0x1234);      // nothing drawn past the buffer
    for (int h = 1; h <= 31; h += 6) { // strips of any height give the same image
        for (int y = 0; y < CARD_H; y += h) {
            int rows = y + h <= CARD_H ? h : CARD_H - y;
            card_render(part + y * CARD_W, y, rows);
        }
        CHECK(memcmp(full, part, sizeof part) == 0);
    }
    CHECK(full[0] == 0x0843 && full[CARD_W * CARD_H - 1] == 0x0843); // dark background
    CHECK(count(30, 80, 180, 35, 0xffff) > 1500);                    // NATHAN in white
    CHECK(count(80, 20, 80, 21, 0x5ff2) > 300);                      // EDITH in the accent
    CHECK(count(35, 192, 62, 26, 0xfd20) > 400);                     // DEMO label
    CHECK(count(107, 192, 98, 26, 0xa639) > 500);                    // OFFLINE label
    CHECK(count(0, 0, 240, 240, 0xffff) + count(0, 0, 240, 240, 0x0843) +
              count(0, 0, 240, 240, 0x5ff2) + count(0, 0, 240, 240, 0xfd20) +
              count(0, 0, 240, 240, 0xa639) ==
          CARD_W * CARD_H); // only the card palette

    card_prompt(full, 0, CARD_H, "QUESTION OPEN", "+ TO ASK", "MIC AT 5-10 CM", 0);
    CHECK(count(48, 126, 17, 21, 0xffff) > 0); // plus glyph at start of action
    CHECK(count(0, 0, CARD_W, CARD_H, 0xfaa9) == 0);
    card_prompt(full, 0, CARD_H, "RECORDING", "MIC AT 5-10 CM", "20S LEFT  - CANCEL", 1);
    CHECK(count(0, 80, CARD_W, 21, 0xfaa9) > 400);
    for (int y = 0; y < CARD_H; y += 24)
        card_prompt(part + y * CARD_W, y, 24, "RECORDING", "MIC AT 5-10 CM", "20S LEFT  - CANCEL", 1);
    CHECK(memcmp(full, part, sizeof part) == 0);
    for (int i = CARD_W * CARD_H; i < CARD_W * CARD_H + 16; ++i)
        CHECK(full[i] == 0x1234);
}

int main(void) {
    test_display();
    test_lift();
    test_button();
    test_card();
    printf(fails ? "%d FAILED\n" : "all tests passed\n", fails);
    return fails != 0;
}
