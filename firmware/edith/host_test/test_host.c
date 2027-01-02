// Host tests for the portable EDITH B02 logic: wake policy, button debounce and the card.
#include "card.h"
#include "scout.h"
#include "peer_link.h"
#include "checksum.h"
#include "fleet_policy.h"
#include "qa_link.h"
#include "rotation.h"
#include "cues.h"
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
#define HANG  0, 1000, 0    // native top up on the compact panel
#define FLAT  0, 0, -1000   // on a desk, screen up
#define VIEW  0, 707, -707  // native top up at 45 degrees
#define DOWN  0, 0, 1000    // face down
#define STAND 0, 500, -866  // 30 degrees from facing up: a desk stand inside the view range
#define BAND  0, 940, -342  // 70 degrees from facing up: between rest and view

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
    hold(s, WAKE_AWAKE_MS + 200, x, y, z, 10);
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
    wake_request(&w, 74000, WAKE_SERIAL); // a shorter alert must not cut a button wake short
    wake_update(&w, 79000);
    CHECK(w.on);
    wake_update(&w, 81999);
    CHECK(w.on);
    wake_update(&w, 82000);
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
    hold(&s, 50, VIEW, 10);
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

    start(&s, 0); // putting it back to rest saves power, with no blind interval
    settle(&s, HANG);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(lifts(&s) == 1);
    move(&s, 400, VIEW, HANG);
    hold(&s, WAKE_PUT_AWAY_MS + DT, HANG, 10);
    CHECK(!s.w.on);
    move(&s, 400, HANG, VIEW);
    hold(&s, 600, VIEW, 10);
    CHECK(s.w.on && lifts(&s) == 2);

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

static void test_pickup(void) {
    Sim s;
    // Simulated desk and lanyard lifts, four directions, different speeds and tremor.
    const int views[][3] = {
        {0, -707, -707}, {0, 707, -707}, {-850, 0, -527}, {850, 0, -527},
        {0, -924, -383}, {0, 924, -383}, {-500, 0, -866}, {500, 0, -866},
        {0, -966, -259}, {0, 200, -980}
    };
    for (unsigned i = 0; i < 100; ++i) {
        const int *v = views[i % 10];
        unsigned duration = 150 + (i / 10) * 50;
        start(&s, 0u - 6400u);
        s.seed = i + 1;
        if (i % 10 == 8 || (i % 10 != 9 && (i / 10) % 2)) {
            settle(&s, FLAT);
            move(&s, duration, FLAT, v[0], v[1], v[2]);
        } else {
            settle(&s, HANG);
            move(&s, duration, HANG, v[0], v[1], v[2]);
        }
        hold(&s, 350, v[0], v[1], v[2], 20);
        if (!s.w.on) printf("missed pickup %u at %u ms\n", i, duration);
        CHECK(s.w.on && lifts(&s) == 1);
        hold(&s, 8000, v[0], v[1], v[2], 20);
        CHECK(!s.w.on && lifts(&s) == 1);
    }
    start(&s, 0);
    settle(&s, FLAT);
    hold(&s, DT, 0, 0, -1350, 0); // bump on the desk
    hold(&s, DT, 0, 0, -730, 0);
    hold(&s, 1000, FLAT, 10);
    CHECK(!s.w.on);
    hold(&s, 150, 0, 0, -1140, 10); // pickup with no angle change
    hold(&s, 150, 0, 0, -820, 10);
    hold(&s, 350, FLAT, 10);
    CHECK(s.w.on && lifts(&s) == 1);
    start(&s, 0);
    settle(&s, HANG);
    hold(&s, 150, VIEW, 0);
    s.t += 300; // missing samples cannot finish a gesture
    hold(&s, 1000, VIEW, 0);
    CHECK(!s.w.on);
    start(&s, 0);
    settle(&s, HANG);
    hold(&s, 150, VIEW, 0);
    wake_sleep(&s.w); // blank mid-lift
    hold(&s, 1500, VIEW, 0);
    CHECK(!s.w.on);
    hold(&s, 600, HANG, 0);
    CHECK(!s.w.on);
    hold(&s, 350, VIEW, 0);
    CHECK(s.w.on && lifts(&s) == 1);

    start(&s, 0);
    settle(&s, BAND); // lanyard resting on a sloped shirt
    hold(&s, 400, STAND, 10);
    CHECK(s.w.on && lifts(&s) == 1);
    start(&s, 0);
    settle(&s, HANG);
    hold(&s, 100, FLAT, 0);
    hold(&s, 500, HANG, 0); // swung out and back
    CHECK(!s.w.on);
    hold(&s, 100, FLAT, 0);
    hold(&s, 350, 0, -1000, 0, 10); // complete wearer flip
    CHECK(s.w.on && lifts(&s) == 1);

    start(&s, 0);
    settle(&s, FLAT);
    wake_request(&s.w, s.t, WAKE_POWER);
    hold(&s, WAKE_MANUAL_MS - 350, FLAT, 10);
    hold(&s, 500, VIEW, 10); // about to time out when picked up
    CHECK(s.w.on && lifts(&s) == 1);
}

static void test_power_key(void) {
    wake_t w;
    power_key_t power = {0};
    uint32_t now = UINT32_MAX - 150;
    wake_init(&w, now);
    button_init(&power.key, now, true); // still holding the key after powering on
    for (unsigned i = 0; i < 250; ++i, now += 10)
        CHECK(!wake_power_key(&w, &power, now, i < 240, w.on, false));
    CHECK(w.on && w.reason == WAKE_BOOT);
    for (unsigned press = 0; press < 100; ++press) {
        for (unsigned i = 0; i < 20; ++i, now += 10) {
            bool down = i == 0 || (i >= 2 && i <= 10) || i == 12;
            CHECK(!wake_power_key(&w, &power, now, down, w.on, false));
        }
        CHECK(w.on == (press % 2 == 1));
    }
    CHECK(w.count[WAKE_POWER] == 50);
    for (unsigned i = 0; i < 20; ++i, now += 10)
        CHECK(!wake_power_key(&w, &power, now, i < 10, true, true)); // meeting / recording
    CHECK(w.on);
    wake_update(&w, w.until - 1);
    CHECK(w.on && w.until == now - 350 + WAKE_MANUAL_MS);
    now = w.until;
    wake_update(&w, now);
    CHECK(!w.on);
    unsigned holds = 0;
    for (unsigned i = 0; i < 260; ++i, now += 10)
        if (wake_power_key(&w, &power, now, i < 250, w.on, false)) {
            ++holds;
            wake_sleep(&w); // USB stays powered after latch release
        }
    CHECK(holds == 1 && !w.on);
}

static void test_rotation(void) {
    rotation_t r = {0};
    uint32_t t = UINT32_MAX - 125; // first change crosses the tick wrap
    CHECK(r.angle == TURN_0);
    const struct { int x, y, z; turn_t angle; } poses[] = {
        {-808, 20, -527, TURN_90}, {0, -707, -707, TURN_180},
        {559, 27, -925, TURN_270}, {HANG, TURN_0}
    };
    for (unsigned i = 0; i < sizeof poses / sizeof *poses; ++i) {
        turn_t before = r.angle;
        for (int j = 0; j <= 4; ++j, t += DT) {
            rotation_sample(&r, t, poses[i].x + (j % 2 ? 20 : -20), poses[i].y, poses[i].z);
            CHECK(r.angle == (j < 4 ? before : poses[i].angle));
        }
    }
    // Every ambiguous pose should preserve a non-default orientation.
    for (int j = 0; j < 6; ++j, t += DT) rotation_sample(&r, t, 900, 0, -400);
    CHECK(r.angle == TURN_270);
    const int ignore[][3] = {
        {FLAT}, {DOWN}, {0, 250, -968}, {720, 690, 0}, {690, 720, 0},
        {0, 707, 707}, {0, 0, 0}, {0, 1800, 0}, {0, -600, 0}
    };
    for (unsigned i = 0; i < sizeof ignore / sizeof *ignore; ++i)
        for (int j = 0; j < 10; ++j, t += DT) {
            rotation_sample(&r, t, ignore[i][0], ignore[i][1], ignore[i][2]);
            CHECK(r.angle == TURN_270);
        }
    // Swinging past an edge, losing a read and pausing the task cannot combine holds.
    for (int j = 0; j < 20; ++j, t += DT)
        rotation_sample(&r, t, 0, j % 2 ? -950 : 950, 0);
    for (int j = 0; j < 4; ++j, t += DT) rotation_sample(&r, t, HANG);
    rotation_interrupted(&r);
    for (int j = 0; j < 4; ++j, t += DT) rotation_sample(&r, t, HANG);
    t += 3000;
    rotation_sample(&r, t, HANG);
    CHECK(r.angle == TURN_270);
    // A slow sweep through the same sector never stays in one pose for 200 ms.
    for (int j = 1; j <= 6; ++j) {
        t += DT;
        rotation_sample(&r, t, 0, 1000 - j * 50, -100 * j);
        CHECK(r.angle == TURN_270);
    }
}

static void test_wearer_flip(void) {
    Sim s;
    rotation_t r = {0};
    start(&s, 0);
    settle(&s, HANG);
    // Lift the lower edge past horizontal. The first drawing on wake should
    // already have the wearer's orientation, without a separate wake request.
    for (int j = 0; j < 12; ++j) {
        rotation_sample(&r, s.t, 0, -707, -707);
        hold(&s, DT, 0, -707, -707, 0);
        if (s.w.on) CHECK(r.angle == TURN_180);
    }
    CHECK(s.w.on && lifts(&s) == 1 && r.angle == TURN_180);
    uint32_t deadline = s.w.until;
    for (int j = 0; j < 8; ++j) {
        rotation_sample(&r, s.t, HANG);
        hold(&s, DT, HANG, 0);
    }
    CHECK(r.angle == TURN_0 && s.w.until == deadline);
    settle(&s, HANG);
    for (int j = 0; j < 10; ++j) {
        rotation_sample(&r, s.t, -1000, 0, 0);
        hold(&s, DT, -1000, 0, 0, 0);
    }
    CHECK(r.angle == TURN_90 && !s.w.on && lifts(&s) == 1);
}

static void test_isolated_tap(void) {
    enum { SINGLE, DOUBLE, BOUNCE, LONG, BLOCKED, NEW_PROMPT, REISSUED, WRAP, AT_LIMIT };
    for (int mode = SINGLE; mode <= AT_LIMIT; ++mode) {
        button_t key;
        taps_t taps = {0};
        uint32_t base = mode == WRAP ? UINT32_MAX - 180 : 100;
        button_init(&key, base, false);
        int singles = 0, holds = 0;
        unsigned second = mode == AT_LIMIT ? 520 : 240;
        for (unsigned ms = 0; ms <= 2400; ms += 10) {
            bool pressed = ms >= 50 && ms < 130;
            if (mode == BOUNCE) pressed = ms == 50 || ms == 90;
            else if (mode == LONG) pressed = ms >= 50 && ms < 2200;
            else if (mode != SINGLE) pressed |= ms >= second && ms < second + 80;
            int edge = button_feed(&key, base + ms, pressed);
            holds += edge == BUTTON_LONG;
            int tap = button_taps(&taps, &key, edge, base + ms, !(mode == BLOCKED && ms == 200),
                                mode == NEW_PROMPT && ms >= 200, mode == REISSUED && ms >= 200);
            if (tap == TAP_SINGLE) {
                CHECK(ms > 520);
                ++singles;
            }
        }
        CHECK(holds == (mode == LONG));
        CHECK(singles == (mode == SINGLE || mode == BLOCKED || mode == NEW_PROMPT || mode == REISSUED));
    }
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

static void test_panel_strips(void) {
    // A distinct RGB565 value at each coordinate catches missing edges,
    // mirrored text, overlaps, incorrect stride and byte order.
    static uint16_t wire[CARD_W * STRIP_H + 1];
    for (int i = 0; i < CARD_W * CARD_H; ++i) full[i] = (uint16_t)(i + 1);
    const turn_t angles[] = {TURN_0, TURN_90, TURN_180, TURN_270};
    for (int k = 0; k < 4; ++k) {
        memset(part, 0, sizeof part);
        for (int top = 0; top < CARD_H; top += STRIP_H) {
            wire[CARD_W * STRIP_H] = 0x1234;
            panel_rect_t a = rotation_pack(angles[k], top, full + top * CARD_W, wire);
            CHECK(wire[CARD_W * STRIP_H] == 0x1234);
            if (a.x < 0 || a.y < 0 || a.width <= 0 || a.height <= 0 ||
                a.x + a.width > CARD_W || a.y + a.height > CARD_H ||
                a.width * a.height != CARD_W * STRIP_H) {
                CHECK(0);
                return;
            }
            for (int y = 0; y < a.height; ++y)
                memcpy(part + (a.y + y) * CARD_W + a.x, wire + y * a.width, a.width * sizeof *wire);
        }
        int errors = 0;
        for (int y = 0; y < CARD_H; ++y)
            for (int x = 0; x < CARD_W; ++x) {
                int dx = x, dy = y;
                for (int t = 0; t < k; ++t) {
                    int next = CARD_W - 1 - dy;
                    dy = dx;
                    dx = next;
                }
                uint16_t p = full[y * CARD_W + x];
                if (part[dy * CARD_W + dx] != (uint16_t)(p << 8 | p >> 8)) ++errors;
            }
        CHECK(errors == 0);
    }
}

static int count(int x0, int y0, int w, int h, uint16_t c) {
    int n = 0;
    for (int y = y0; y < y0 + h; y++)
        for (int x = x0; x < x0 + w; x++)
            n += full[y * CARD_W + x] == c;
    return n;
}

static void test_agenda(void) {
    uint32_t t = UINT32_MAX - 500;
    bool wake;
    const session_t *item;
    agenda_clear();
    CHECK(!agenda_receive("123456abcdef 0102090000012001300|Robotics|Hall B", t));
    CHECK(agenda_receive("123456abcdef 0002086100027001155|Lunch|Hall A", t));
    CHECK(!agenda_view(t,true,true,&wake));
    CHECK(!agenda_receive("ffffffffffff 0102090000012001300|Robotics|Hall B", t));
    CHECK(!agenda_receive("123456abcdef 0102086400012001300|Robotics|Hall B", t));
    CHECK(agenda_receive("123456abcdef 0102090000012001300|Robotics|Hall B", t+30));
    item = agenda_view(t+40,true,true,&wake);
    CHECK(wake && item && !strcmp(item->title,"Lunch") && !agenda_next(item));
    CHECK(agenda_has_next(item));
    card_agenda(full, 0, CARD_H, item, true);
    CHECK(full[CARD_W * CARD_H - 1] == 0x18e3);
    CHECK(!agenda_scroll(t+41, -1));
    CHECK(agenda_view(t+42,true,true,&wake) == item);
    item = agenda_scroll(t+43, 1);
    CHECK(item && !strcmp(item->title,"Robotics") && !strcmp(item->time,"13:00") && agenda_next(item));
    CHECK(!agenda_has_next(item));
    card_agenda(full, 0, CARD_H, item, false);
    CHECK(count(120, 194, 120, 46, 0xf79c) == 120 * 46);
    CHECK(agenda_scroll(t+44, 1) == item);
    CHECK(!strcmp(agenda_scroll(t+45, -1)->title, "Lunch"));
    CHECK(agenda_scroll(t+46, 1) == item);
    CHECK(card_charge(-1) == -1 && card_charge(4500) == -1);
    CHECK(card_charge(3250) == 0 && card_charge(3810) == 50 && card_charge(4200) == 100);
    for (int v=3000; v<4300; ++v) CHECK(card_charge(v) <= card_charge(v+1));
    card_agenda(full, 0, CARD_H, item, false);
    for (int y = 0; y < CARD_H; y += STRIP_H)
        card_agenda(part + y * CARD_W, y, STRIP_H, item, false);
    CHECK(!memcmp(full, part, sizeof part));
    card_battery(full, 0, CARD_H, 100, CHARGE_FULL, false);
    CHECK(memcmp(full, part, sizeof part));
    for (int y = 0; y < CARD_H; y += STRIP_H)
        card_battery(part + y * CARD_W, y, STRIP_H, 100, CHARGE_FULL, false);
    CHECK(!memcmp(full, part, sizeof part));
    for (int mode = CHARGE_NONE; mode <= CHARGE_FULL; ++mode) {
        charge_indicator_t icon = (charge_indicator_t)mode;
        memset(full, 0, sizeof full);
        memset(part, 0, sizeof part);
        card_battery(full, 0, CARD_H, 99, icon, true);
        for (int y = 0; y < CARD_H; y += STRIP_H)
            card_battery(part + y * CARD_W, y, STRIP_H, 99, icon, true);
        CHECK(!memcmp(full, part, sizeof part));
        CHECK((full[0] != 0) == (mode != CHARGE_NONE));
        if (mode != CHARGE_NONE) {
            // A charging desk badge replaces the entire check-in screen.
            CHECK(count(0, 0, 240, 70, 0xf79c) == 240 * 70);
            CHECK(count(0, 134, 240, 50, 0x18e3) > 130);
            CHECK(count(0, 194, 240, 46, 0xf79c) == 240 * 46);
        }
        memset(part, 0, sizeof part);
        card_battery(part, 0, CARD_H, 99, icon, false);
        for (int y = 0; y < 36; ++y)
            for (int x = 0; x < 149; ++x) CHECK(part[y * CARD_W + x] == 0);
    }
    CHECK(agenda_view(t+6500,true,false,&wake) == item && !wake);
    CHECK(!agenda_view(t+15100,true,false,&wake) && !wake);
    CHECK(!agenda_view(t+3300000,false,false,&wake) && !wake);
    item = agenda_view(t+3301000,true,false,&wake);
    CHECK(wake && item && !strcmp(item->room,"Hall B"));
    CHECK(!agenda_view(t+3310000,true,false,&wake) && !wake);
    item = agenda_view(t+3600000,true,false,&wake);
    CHECK(wake && item && agenda_started(item,t+3600000));
    CHECK(!agenda_view(t+4800000,true,true,&wake));
    agenda_clear();
    CHECK(!agenda_view(t,true,true,&wake));

    // A new plan replaces the next alarm even while the old one is far away.
    CHECK(agenda_receive("aaaaaaaaaaaa 0001090000012001300|Later|Hall A", t));
    CHECK(!agenda_view(t,true,false,&wake) && !wake);
    CHECK(agenda_receive("bbbbbbbbbbbb 0001086710012001210|Soon|Hall B", t+10));
    for (uint32_t ms = 10; ms < 10010; ms += 10)
        CHECK(!agenda_view(t+ms,true,false,&wake) && !wake);
    item = agenda_view(t+10010,true,false,&wake);
    CHECK(wake && item && !strcmp(item->title,"Soon"));
    CHECK(!agenda_view(t+16010,true,false,&wake) && !wake);
    CHECK(agenda_view(t+16020,true,true,&wake) == item && wake);
    CHECK(!agenda_view(t+310010,false,false,&wake) && !wake);
    CHECK(agenda_view(t+310011,true,false,&wake) == item && wake);
    CHECK(agenda_receive("aaaabbbbcccc 0001086400012001200|Late talk|Hall A", t));
    agenda_managed(false);
    item = agenda_view(t+1,true,true,&wake);
    CHECK(item && !agenda_started(item, t+1));
    agenda_managed(true);
    CHECK(agenda_started(item,t+2));
    CHECK(agenda_receive("aaaabbbbcccd 0001086400012001200|Late talk|Hall B", t+3));
    agenda_managed(false);
    item = agenda_view(t+3,true,true,&wake);
    CHECK(item && item->moved && !strcmp(item->room,"Hall B"));
    agenda_disconnect();
    CHECK(!agenda_online() && !agenda_started(item,t+3));
    agenda_clear();
}

static void test_card(void) {
    const uint16_t paper = 0xf79c, ink = 0x18e3, red = 0xd9a2;
    for (int i = 0; i < CARD_W * CARD_H + 16; i++) full[i] = 0x1234;
    for (int mode = ST_READY; mode <= ST_DONE; ++mode) {
        card_stage(full, 0, CARD_H, (stage_mode_t)mode, 10, false, true);
        for (int top = 0; top < CARD_H; top += STRIP_H)
            card_stage(part + top * CARD_W, top, STRIP_H, (stage_mode_t)mode, 10, false, true);
        CHECK(!memcmp(full, part, sizeof part));
        for (int i = 0; i < 16; ++i) CHECK(full[CARD_W * CARD_H + i] == 0x1234);
    }
    card_stage(full, 0, CARD_H, ST_WAIT, 1, true, false);
    card_stage(part, 0, CARD_H, ST_WAIT, 2, true, false);
    CHECK(memcmp(full + 74*CARD_W, part + 74*CARD_W, 55*CARD_W*sizeof *full));

    card_stage(full, 0, CARD_H, ST_POST, 5, false, true);
    card_stage(part, 0, CARD_H, ST_POST, 1, false, true);
    CHECK(memcmp(full + 120*CARD_W, part + 120*CARD_W, 40*CARD_W*sizeof *full));
    CHECK(count(120,194,120,46,paper) == 120*46);
    card_stage(full, 0, CARD_H, ST_OK, 0, false, true);
    CHECK(count(0,194,240,46,paper) == 240*46);
    card_stage(full, 0, CARD_H, ST_LIVE, 60, true, false);
    CHECK(count(0,40,240,40,red) > 30);
    CHECK(full[194*CARD_W] == ink && full[194*CARD_W + 239] == ink);
    card_stage(part, 0, CARD_H, ST_ANON, 60, false, true);
    CHECK(memcmp(full + 194*CARD_W, part + 194*CARD_W, 46*CARD_W*sizeof *full));
    edith_question_view_t home = {.agenda = true};
    card_compact(full, 0, CARD_H, home, CARD_IDLE, NULL);
    CHECK(count(0,194,240,46,paper) == 240*46);
    name_card_t assigned = {.visible = true};
    card_compact(full, 0, CARD_H, home, CARD_IDLE, &assigned);
    CHECK(count(0,194,120,46,paper) == 120*46);
    CHECK(full[194*CARD_W+239] == ink);

    // The taller comparison panel can request strips across either end of the card.
    card_render(full, 0, CARD_H);
    CHECK(count(30, 85, 180, 44, ink) > 900);
    CHECK(count(0, 194, CARD_W, 46, paper) == CARD_W * 46);
    card_render(part, -40, 64);
    CHECK(memcmp(full, part + CARD_W * 40, 24 * CARD_W * sizeof *full) == 0);
    card_render(part, 216, 64);
    CHECK(memcmp(full + CARD_W * 216, part, 24 * CARD_W * sizeof *full) == 0);

    for (int state = EDITH_QUESTION_IDLE; state <= EDITH_QUESTION_EXPIRED; ++state) {
        edith_question_view_t v = {(edith_question_state_t)state, 0, 20, false, false, false};
        for (int mode = 0; mode <= 11; ++mode) {
            int discovery = mode % 2;
            v.live = mode >= 2;
            v.wireless = mode >= 4;
            v.backed = mode == 6 || mode == 7;
            v.ready = mode >= 8;
            v.agenda = mode >= 10;
            card_compact(full, 0, CARD_H, v, discovery != 0, NULL);
            CHECK(full[0] == paper);
            CHECK(count(20, 70, 200, 88, ink) > 150);
            if (state == EDITH_QUESTION_SAVED || state == EDITH_QUESTION_SENDING ||
                state == EDITH_QUESTION_EXPIRED || state == EDITH_QUESTION_IDLE)
                CHECK(count(0, 194, CARD_W, 46, paper) == CARD_W * 46);
            else CHECK(count(0, 194, CARD_W, 46, paper) < CARD_W * 46);
            if (state != EDITH_QUESTION_IDLE) {
                card_compact(part, 0, CARD_H, v, false, NULL);
                CHECK(memcmp(full, part, sizeof part) == 0);
            }
            const int heights[] = {7, STRIP_H, 24};
            for (int j = 0; j < 3; ++j) {
                int h = heights[j];
                for (int y = 0; y < CARD_H; y += h) {
                    int rows = y + h <= CARD_H ? h : CARD_H - y;
                    card_compact(part + y * CARD_W, y, rows, v, discovery != 0, NULL);
                }
                CHECK(memcmp(full, part, sizeof part) == 0);
            }
        }
    }
    edith_question_view_t v = {EDITH_QUESTION_RECORDING, 0, 0, false, false, false};
    for (unsigned t = 0; t <= 20; ++t) {
        v.seconds_left = t;
        card_compact(full, 0, CARD_H, v, false, NULL);
        CHECK(count(70, 69, 100, 65, paper) > 250);
        CHECK(count(0, 0, 240, 175, red) > 75);
        if (t > 0) {
            CHECK(memcmp(full + 69 * CARD_W, part + 69 * CARD_W,
                         65 * CARD_W * sizeof *full) != 0);
            // The indicator never obscures the recording lamp or its label.
            for (int y = 47; y <= 59; ++y)
                CHECK(memcmp(full + y * CARD_W + 57, part + y * CARD_W + 57,
                             122 * sizeof *full) == 0);
        }
        memcpy(part, full, sizeof part);
    }
    for (int i = CARD_W * CARD_H; i < CARD_W * CARD_H + 16; ++i)
        CHECK(full[i] == 0x1234);
}

static void load_rows(name_card_t *card, uint32_t now, char *show) {
    CHECK(name_receive(card, "I BEGIN 0000000c", now) == NAME_BEGIN);
    for (unsigned i = 0; i < NAME_H; ++i) {
        char row[9 + NAME_STRIDE * 2 + 1];
        snprintf(row, sizeof row, "I ROW %02x ", i);
        memset(row + 9, '0', NAME_STRIDE * 2);
        row[9] = 'f';
        row[sizeof row - 1] = 0;
        CHECK(name_receive(card, row, now + i) == NAME_ROW);
        CHECK(!card->visible);
    }
    snprintf(show, 16, "I SHOW %08x", (unsigned)edith_crc32(card->bytes, sizeof card->bytes));
}

static void test_name(void) {
    name_card_t card = {0}, empty = {0};
    char show[16];
    CHECK(edith_crc32((const uint8_t *)"123456789", 9) == 0xcbf43926u);
    CHECK(name_receive(&card, "I BEGIN 00000000", 0) == NAME_ERROR);
    CHECK(name_receive(&card, "I BEGIN 00015181", 0) == NAME_ERROR);
    CHECK(name_receive(&card, "I BEGIN 0000000c", 0) == NAME_BEGIN);
    CHECK(name_receive(&card, "I ROW 00 aa", 0) == NAME_ERROR);
    CHECK(!memcmp(&card, &empty, sizeof card));
    CHECK(name_receive(&card, "I BEGIN 0000000c", 0) == NAME_BEGIN);
    CHECK(!name_expire(&card, 10000));
    CHECK(!memcmp(&card, &empty, sizeof card));
    char row[9 + NAME_STRIDE * 2 + 1] = "I ROW 01 ";
    memset(row + 9, '0', NAME_STRIDE * 2);
    const char *bad[] = {row, "I BEGIN 0000000c", "I SHOW 00000000"};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; i++) {
        CHECK(name_receive(&card, "I BEGIN 0000000c", 0) == NAME_BEGIN);
        CHECK(name_receive(&card, bad[i], 10) == NAME_ERROR);
        CHECK(!memcmp(&card, &empty, sizeof card));
    }
    row[7] = '0';
    row[9] = 'F';
    CHECK(name_receive(&card, "I BEGIN 0000000c", 0) == NAME_BEGIN);
    CHECK(name_receive(&card, row, 10) == NAME_ERROR);
    CHECK(!memcmp(&card, &empty, sizeof card));
    load_rows(&card, 100, show);
    row[6] = '3';
    row[7] = '2';
    row[9] = '0';
    CHECK(name_receive(&card, row, 200) == NAME_ERROR);
    CHECK(!memcmp(&card, &empty, sizeof card));
    load_rows(&card, 100, show);
    memset(card.bytes + 4, 0, NAME_H * NAME_STRIDE);
    snprintf(show, sizeof show, "I SHOW %08x", (unsigned)edith_crc32(card.bytes, sizeof card.bytes));
    CHECK(name_receive(&card, show, 200) == NAME_ERROR);
    CHECK(!memcmp(&card, &empty, sizeof card));
    load_rows(&card, 100, show);
    card.bytes[15] ^= 1;
    CHECK(name_receive(&card, show, 200) == NAME_ERROR);
    CHECK(!memcmp(&card, &empty, sizeof card));

    uint32_t start = UINT32_MAX - 5000;
    load_rows(&card, start, show);
    CHECK(name_receive(&card, show, start + 100) == NAME_SHOW && card.visible);
    CHECK(name_receive(&card, "I BEGIN 0000000c", start + 200) == NAME_ERROR && card.visible);
    edith_question_view_t v = {EDITH_QUESTION_IDLE, 0, 0, false, false, false};
    card_compact(full, 0, CARD_H, v, false, &card);
    CHECK(count(36, 80, 1, NAME_H, 0x18e3) == NAME_H);
    CHECK(count(37, 80, 1, NAME_H, 0xf79c) == NAME_H);
    for (int y = 0; y < CARD_H; y += STRIP_H)
        card_compact(part + y * CARD_W, y, STRIP_H, v, false, &card);
    CHECK(!memcmp(full, part, sizeof part));
    card_compact(full, 0, CARD_H, v, true, &card);
    card_compact(part, 0, CARD_H, v, true, NULL);
    CHECK(!memcmp(full, part, sizeof part));
    card_compact(part, 0, CARD_H, v, CARD_VERIFIED, &card);
    CHECK(memcmp(full, part, sizeof part));
    card_compact(full, 0, CARD_H, v, CARD_VERIFIED, NULL);
    CHECK(!memcmp(full, part, sizeof part));
    v.state = EDITH_QUESTION_ARMED;
    card_compact(full, 0, CARD_H, v, false, &card);
    card_compact(part, 0, CARD_H, v, false, NULL);
    CHECK(!memcmp(full, part, sizeof part));
    CHECK(!name_expire(&card, start + 11999));
    CHECK(name_expire(&card, start + 12000));
    CHECK(!memcmp(&card, &empty, sizeof card));
    load_rows(&card, 30000, show);
    CHECK(name_receive(&card, show, 30100) == NAME_SHOW);
    CHECK(name_receive(&card, "I CLEAR", 30200) == NAME_CLEAR);
    CHECK(!memcmp(&card, &empty, sizeof card));
    CHECK(name_receive(&card, "I CLEAR", 30300) == NAME_CLEAR);
}

static void test_link(void) {
    const char ticket[] = "0123456789abcdef000042"
                          "11111111111111111111111111111111"
                          "22222222222222222222222222222222"
                          "33333333333333333333333333333333";
    char other[sizeof ticket];
    memcpy(other, ticket, sizeof other);
    other[22] = '4';
    edl_t a, b, empty;
    edl_clear(&empty);
    CHECK(!edl_arm(&a, 'X', ticket, 0));
    CHECK(!edl_arm(&a, 'C', ticket + 1, 0));
    CHECK(edl_arm(&a, 'C', ticket, UINT32_MAX - 10));
    edl_expire(&a, UINT32_MAX - 11);
    CHECK(a.role == EDL_CENTRAL);
    CHECK(edl_begin(&a, EDL_ARM_MS) == EDL_NONE);
    CHECK(!memcmp(&a, &empty, sizeof a));
    for (int i = 0; i < 3; ++i) {
        CHECK(edl_arm(&a, 'C', ticket, 0));
        CHECK(edl_begin(&a, 1) == EDL_CENTRAL);
        CHECK(!edl_secure(&a, i != 0, i != 1, i == 2 ? 15 : 16));
        CHECK(!edl_out(&a) && !memcmp(&a, &empty, sizeof a));
    }
    for (int fault = 0; fault <= 6; ++fault) {
        CHECK(edl_arm(&a, 'C', ticket, 1) && edl_arm(&b, 'P', fault == 1 ? other : ticket, 2));
        CHECK(a.passkey == 42 && !memcmp(a.alias, b.alias, 8) && a.alias[7] == 0xef);
        CHECK(edl_begin(&a, 100) == EDL_CENTRAL && edl_begin(&b, 150) == EDL_PERIPHERAL);
        CHECK(edl_begin(&a, 101) == EDL_NONE && !edl_out(&a) && !edl_done(&b));
        CHECK(edl_secure(&a, true, true, 16) && edl_secure(&b, true, true, 16));
        const uint8_t *first = edl_out(&a);
        CHECK(first && !edl_out(&b) && !edl_sent(&b));
        if (fault == 1 || fault == 2) {
            CHECK(!edl_receive(&b, first, fault == 2 ? 15 : 16));
        } else if (fault == 3) {
            CHECK(!edl_receive(&a, first, 16));
        } else {
            CHECK(edl_receive(&b, first, 16) && edl_sent(&a));
            CHECK(edl_receive(&a, edl_out(&b), 16) && edl_sent(&b));
            CHECK(!edl_done(&a) && !edl_done(&b));
            if (fault == 4) CHECK(!edl_receive(&b, first, 16));
            if (fault == 5) edl_clear(&a);
            if (fault == 6) CHECK(!edl_secure(&a, true, true, 16));
            if (!fault) {
                CHECK(edl_receive(&b, edl_out(&a), 16) && edl_sent(&a));
                CHECK(edl_done(&a) && edl_done(&b) && !edl_out(&a) && !edl_out(&b));
            }
        }
        if (fault) CHECK(!edl_done(&a) && !edl_done(&b));
        edl_clear(&a);
        edl_clear(&b);
        CHECK(!memcmp(&a, &empty, sizeof a) && !memcmp(&b, &empty, sizeof b));
    }
}

static int writes;
static bool save_ok(void) { ++writes; return true; }
static bool save_fault(void) { ++writes; return false; }

static void test_durable_meeting(void) {
    for (int fault = 0; fault < 4; ++fault) {
        meet_flow_t a, b;
        meet_start(&a, 0, 42);
        meet_start(&b, 0, 42);
        a.persist = save_ok;
        b.persist = fault == 1 ? save_fault : save_ok;
        writes = 0;
        meet_step(&a, 5, b.local, true, true, false);
        meet_step(&b, 10, a.local, true, true, false);
        meet_step(&a, 15, b.local, true, false, false);
        meet_step(&b, 20, a.local, true, false, false);
        CHECK(a.view.state == MEET_LINKED && b.view.state == MEET_LINKED);
        meet_step(&a, 30015, b.local, true, false, false);
        CHECK(writes == 0);
        meet_step(&b, 30019, a.local, true, false, fault == 2);
        meet_step(&a, 30020, b.local, true, false, false);
        CHECK(writes == 0);
        meet_step(&b, 30022, a.local, true, false, false);
        if (fault == 2) {
            CHECK(!writes && a.view.state == MEET_UNDONE && b.view.state == MEET_UNDONE);
            continue;
        }
        CHECK(writes == 1 && b.view.state != MEET_SAVED);
        meet_step(&b, 30023, a.local, true, false, false);
        CHECK(writes == 1);
        if (fault == 3) {
            meet_step(&b, 30024, a.local, false, false, false);
            CHECK(b.view.state == MEET_PENDING);
            continue;
        }
        meet_step(&a, 30025, b.local, true, false, false);
        meet_step(&b, 30026, a.local, true, false, false);
        meet_step(&a, 33026, b.local, true, false, false);
        CHECK(writes == 2);
        CHECK(a.view.state == (fault ? MEET_PENDING : MEET_SAVED));
        CHECK(a.view.state == b.view.state);
    }
}

static void test_meeting(void) {
    test_durable_meeting();
    meet_flow_t a, b;
    // Delayed delivery, rapid re-sampling and a clock wrap on the second badge.
    for (int mode = 0; mode < 6; ++mode) {
        uint32_t t = 10, u = UINT32_MAX - 500;
        meet_start(&a, t, 7);
        meet_start(&b, u, 7);
        meet_step(&a, t + 20, b.local, true, true, false);
        meet_step(&b, u + 100, a.local, true, false, false);
        CHECK(a.view.state == MEET_WAIT && b.view.state == MEET_COMPARE);
        if (mode == 0) {
            meet_step(&b, u + 200, a.local, true, true, true);
            meet_step(&a, t + 400, b.local, true, false, false);
            meet_step(&b, u + 600, a.local, true, false, false);
            CHECK(a.view.state == MEET_CANCELLED && b.view.state == MEET_CANCELLED);
            continue;
        }
        if (mode == 1) {
            meet_step(&a, t + 30000, b.local, true, true, false);
            meet_step(&b, u + 30000, a.local, true, true, false);
            CHECK(b.view.state == MEET_CANCELLED);
            meet_step(&a, t + 33000, 0, false, false, false);
            CHECK(a.view.state == MEET_LOST);
            continue;
        }
        meet_step(&b, u + 300, a.local, true, true, false);
        CHECK(b.view.state == MEET_WAIT);
        meet_step(&a, t + 500, b.local, true, false, false);
        meet_step(&b, u + 700, a.local, true, false, false);
        CHECK(a.view.state == MEET_LINKED && b.view.state == MEET_LINKED);
        CHECK(a.view.seconds == 30 && b.view.seconds == 30);
        if (mode == 2 || mode == 3) {
            meet_flow_t *who = mode == 2 ? &a : &b, *other = mode == 2 ? &b : &a;
            meet_step(who, who->since + 29999, other->local, true, false, true);
            CHECK(who->view.state == MEET_CANCELLING);
            meet_step(other, other->since + 30100, who->local, true, false, false);
            meet_step(who, who->since + 300, other->local, true, false, false);
            CHECK(a.view.state == MEET_UNDONE && b.view.state == MEET_UNDONE);
        } else if (mode == 4) {
            meet_step(&a, a.since + 30000, b.local, true, false, true);
            meet_step(&b, b.since + 30000, a.local, true, false, false);
            meet_step(&a, a.since + 30100, b.local, true, false, false);
            CHECK(a.view.state == MEET_FINISHED && b.view.state == MEET_FINISHED);
        } else {
            meet_step(&a, a.since + 20, b.local, false, false, false);
            meet_step(&b, b.since + 20, 255, true, false, false);
            CHECK(a.view.state == MEET_LOST && b.view.state == MEET_LOST);
        }
    }
    for (int i = MEET_COMPARE; i <= MEET_PENDING; i++) {
        meet_view_t m = {(meet_state_t)i, 7, 30, true, false};
        card_meeting(full, 0, CARD_H, m);
        for (int y = 0; y < CARD_H; y += STRIP_H)
            card_meeting(part + y * CARD_W, y, STRIP_H, m);
        CHECK(!memcmp(full, part, sizeof part));
    }
}

static void test_fleet_power(void) {
    // Cross the 32-bit millisecond boundary during a full day of sleeps.
    fleet_policy_t p;
    int64_t t = (int64_t)UINT32_MAX * 1000 - 9000000;
    fleet_begin(&p, t, 86400, 15);
    CHECK(p.expires - t == 86400000000LL);
    while (t < p.expires) {
        fleet_start(&p, t);
        CHECK(p.deadline == t + 14000000);
        fleet_joined(&p, t + 1500000);
        CHECK(p.join_ms == 1500 && p.deadline == t + (p.attempts == 1 ? 41500000 : 5500000));
        fleet_answered(&p, t + 2500000);
        CHECK(p.nap == t + 3000000);
        fleet_stop(&p, p.nap);
        CHECK(p.wake == t + 18000000);
        t = p.wake;
        CHECK(fleet_active_ms(&p, t) == p.attempts * 3000);
    }
    CHECK(t == p.expires && p.attempts == 4800 && p.faults == 0);
    CHECK(fleet_active_ms(&p, t) == 14400000);

    fleet_begin(&p, t, 3600, 0);
    for (unsigned i = 0; i < 12; i++) {
        fleet_start(&p, t);
        fleet_stop(&p, t + 2000000);
        fleet_retry(&p, t + 2000000, 1999999);
        CHECK(p.wake == t + 2999999 + (1000000LL << (i < 6 ? i : 6)));
        t = p.wake;
    }
    CHECK(p.faults == 12 && p.backoff == 6);
    fleet_start(&p, t);
    fleet_joined(&p, t + 250000);
    CHECK(p.backoff == 6);
    fleet_answered(&p, t + 500000);
    CHECK(p.backoff == 0 && !p.nap);
    CHECK(fleet_active_ms(&p, t + 500000) == 24500);

    fleet_begin(&p, t, 60, 30);
    fleet_start(&p, t);
    fleet_answered(&p, t + 500000);
    fleet_stop(&p, t + 600000); // BLE preempts transmit grace
    fleet_stop(&p, t + 800000);
    CHECK(p.wake == t + 30600000 && fleet_active_ms(&p, t + 800000) == 600);
    for (int miss = 0; miss < 3; miss++) {
        t = p.wake;
        fleet_start(&p, t);
        fleet_joined(&p, t + 1000000);
        CHECK(p.deadline == t + (miss < 2 ? 5000000 : 41000000));
        fleet_stop(&p, p.deadline);
        fleet_retry(&p, p.deadline, 0);
    }
    fleet_answered(&p, p.wake);
    CHECK(!p.expected_poll && p.backoff == 0);

    fleet_recover(&p, t, 105000);
    CHECK(!p.rest && p.expires == t + 105000000);
    fleet_start(&p, t);
    fleet_joined(&p, t + 1000000);
    CHECK(p.deadline == t + 9000000 && !fleet_sleep_due(&p, t + 8999999));
    fleet_answered(&p, t + 3000000);
    CHECK(p.deadline == t + 43000000 && fleet_sleep_due(&p, t + 9000000));
    fleet_stop(&p, t + 10000000);
    fleet_start(&p, t + 11000000);
    fleet_joined(&p, t + 12000000);
    CHECK(!p.awake_until && p.deadline == t + 52000000);
    fleet_answered(&p, t + 89000000);
    CHECK(!fleet_recovery_done(&p, t + 89000000, true, false));
    CHECK(!fleet_recovery_done(&p, t + 89000000, false, true)); // flush last ACK
    CHECK(fleet_recovery_done(&p, t + 89000000, false, false));
    CHECK(fleet_recovery_done(&p, t + 90000000, true, true));
    fleet_recover(&p, t, 4512);
    CHECK(fleet_recovery_done(&p, t + 4512000, true, false));
    CHECK(!strcmp(qa_recovery_operation("OPEN other 60000 20000"), "POLL"));
    CHECK(!strcmp(qa_recovery_operation("RESUME x y 10"), "RESUME x y 10"));
    CHECK(!qa_recovery_operation("PROBE") && !qa_recovery_operation("RECORD"));
    CHECK(!qa_recovery_operation("A UPDATE") && !qa_recovery_operation("GETX"));
}

static void test_shortlist(void) {
    const char *owner = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    const char *row = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb042040b";
    shortlist_t list = {0};
    CHECK(shortlist_decode(&list, row, owner));
    CHECK(list.count == 1 && list.entries[0].code == 420 &&
          list.entries[0].symbol == 4 && list.entries[0].topic == 11);
    CHECK(!shortlist_decode(&list, row, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"));
    CHECK(!shortlist_decode(&list, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb000040b", owner));
    CHECK(list.count == 1 && !strcmp(list.entries[0].peer, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"));
    intro_t *intro = &list.entries[0];
    intro->dismissed = true;
    intro->dismissed_at = UINT32_MAX - 120;
    CHECK(!shortlist_available(intro, intro->dismissed_at + INTRO_COOLDOWN_MS - 1));
    CHECK(shortlist_available(intro, intro->dismissed_at + INTRO_COOLDOWN_MS));
    card_introduction(full, 0, CARD_H, intro);
    for (int y = 0; y < CARD_H; y += STRIP_H)
        card_introduction(part + y * CARD_W, y, STRIP_H, intro);
    CHECK(!memcmp(full, part, sizeof part));
    CHECK(shortlist_decode(&list, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb042048b", owner));
    CHECK(list.entries[0].reason == 8);
    CHECK(!shortlist_decode(&list, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb042049b", owner));
    CHECK(shortlist_decode(&list, "-", owner) && list.count == 0);
}

static void test_cues(void) {
    edith_question_view_t idle = {0}, before = {0}, after = {0};
    CHECK(cue_transition(idle, idle, MEET_WAIT, MEET_LINKED) == CUE_NONE);
    CHECK(cue_transition(idle, idle, MEET_LINKED, MEET_SAVED) == CUE_EXCHANGE);
    CHECK(cue_transition(idle, idle, MEET_LINKED, MEET_FINISHED) == CUE_EXCHANGE);
    CHECK(cue_transition(idle, idle, MEET_SAVED, MEET_SAVED) == CUE_NONE);
    CHECK(cue_transition(idle, idle, MEET_LINKED, MEET_PENDING) == CUE_NONE);
    CHECK(cue_transition(idle, idle, MEET_LINKED, MEET_UNDONE) == CUE_NONE);
    before.state = EDITH_QUESTION_RECORDING;
    for (int i = EDITH_QUESTION_IDLE; i <= EDITH_QUESTION_EXPIRED; ++i) {
        after.state = (edith_question_state_t)i;
        bool complete = i == EDITH_QUESTION_WAITING || i == EDITH_QUESTION_SENDING ||
                        i == EDITH_QUESTION_SAVED;
        CHECK(cue_transition(before, after, MEET_IDLE, MEET_IDLE) ==
              (complete ? CUE_QUESTION : CUE_NONE));
        CHECK(cue_transition(idle, after, MEET_IDLE, MEET_IDLE) == CUE_NONE);
        CHECK(cue_transition(after, after, MEET_IDLE, MEET_IDLE) == CUE_NONE);
    }
    after.state = EDITH_QUESTION_WAITING;
    before.state = EDITH_QUESTION_PREPARING;
    CHECK(cue_transition(before, after, MEET_IDLE, MEET_IDLE) == CUE_QUESTION);
    after.state = EDITH_QUESTION_SAVED;
    before.state = EDITH_QUESTION_SENDING;
    CHECK(cue_transition(before, after, MEET_IDLE, MEET_IDLE) == CUE_NONE);
    CHECK(cue_frames(CUE_NONE) == 0);
    const unsigned tone[] = {0, 28, 22, 16, 36, 400};
    CHECK(CUE_WARMUP * CUE_FRAME == 3200); // 200 ms at 16 kHz
    CHECK(CUE_DRAIN >= 3);
    for (int id = CUE_START; id <= CUE_BENCH; ++id) {
        cue_t cue = (cue_t)id;
        unsigned frames = cue_frames(cue);
        unsigned end = CUE_WARMUP + tone[id];
        CHECK(frames == end + CUE_DRAIN);
        int peak = 0, previous = 0, cycles = 0;
        int limit = cue == CUE_BENCH ? 26000 : 4200;
        for (unsigned f = 0; f <= frames; ++f) {
            int16_t pcm[CUE_FRAME * 2];
            cue_render(cue, f, pcm);
            for (unsigned i = 0; i < CUE_FRAME; ++i) {
                int sample = pcm[2*i];
                CHECK(sample == pcm[2*i+1]);
                CHECK(sample >= -limit && sample <= limit);
                if (previous <= 0 && sample > 0) ++cycles;
                previous = sample;
                if (sample > peak) peak = sample;
                if (f < CUE_WARMUP || f >= end || (f == CUE_WARMUP && i == 0) ||
                    (f == end-1 && i == CUE_FRAME-1)) CHECK(sample == 0);
            }
        }
        CHECK(peak > limit - 200);
        if (cue == CUE_BENCH) CHECK(cycles == 2000);
    }
}

static void test_scout(void) {
    uint8_t a[8], b[8], result[8];
    scout_t sample = {0};
    CHECK(scout_parse("123456abcdef1234", a) && a[4] == 0xcd);
    CHECK(!scout_parse("xyz", b));
    CHECK(!scout_parse("123456abcdef123z", b));
    CHECK(scout_parse("876543210fedcba9", b));
    uint32_t t = UINT32_MAX-250;
    for (int i=0; i<10; ++i) scout_seen(&sample, a, -40, t+i);
    CHECK(!scout_best(&sample, result, t+100));
    for (int gap=0; gap<=10; ++gap) {
        for (int i=0; i<4; ++i) {
            scout_seen(&sample, a, -50, t+500*i);
            scout_seen(&sample, b, -50-gap, t+500*i);
        }
        CHECK(scout_best(&sample, result, t+2000) == (gap >= 6));
        if (gap >= 6) CHECK(!memcmp(result, a, 8));
    }
    for (int i=0; i<25; i++) { a[0]=(uint8_t)i; scout_seen(&sample, a, -40, t); }
    CHECK(sample.overflow && !scout_best(&sample, result, t+1000));
    for (int i=0; i<3; ++i) scout_seen(&sample, a, -45, t+500*i);
    CHECK(!scout_best(&sample, result, t+5000));
}

static void test_charging(void) {
    charge_t s = {0};
    uint32_t t = UINT32_MAX - 91000u;
    CHECK(charge_percent(CHARGE_ACTIVE, 100, 100) == 99);
    CHECK(charge_percent(CHARGE_CHECK, 100, 99) == 99);
    CHECK(charge_percent(CHARGE_FULL, 89, 99) == 100);
    CHECK(charge_percent(CHARGE_FULL, -1, 99) == -1);
    CHECK(charge_percent(CHARGE_NONE, 76, 75) == 75);
    for (int i = 0; i < 75; ++i)
        CHECK(!charge_sample(&s, t += 1000, true, 4221, 0));
    CHECK(s.indicator == CHARGE_NONE); // already high at boot
    for (int i = 0; i < 60; ++i)
        CHECK(!charge_sample(&s, t += 1000, true, 4221, 1));
    CHECK(!charge_sample(&s, t += 1000, true, 4221, 0));
    CHECK(s.indicator == CHARGE_NONE);
    for (int trial = 0; trial < 9; ++trial) {
        for (int i = 0; i <= 60; ++i)
            CHECK(!charge_sample(&s, t += 1000, true, 4221, 1));
        CHECK(s.indicator == CHARGE_ACTIVE && s.qualified);
        if (trial == 0) CHECK(!charge_sample(&s, t += 1000, true, 4221, -1));
        for (int i = 0; i < 60; ++i) {
            CHECK(!charge_sample(&s, t += 1000, true, 4221, 0));
            CHECK(s.indicator == CHARGE_CHECK);
        }
        if (trial < 2 || trial == 8) {
            CHECK(charge_sample(&s, t += 1000, true, 4221, 0) == (trial != 1));
            CHECK(s.indicator == CHARGE_FULL);
            CHECK(!charge_sample(&s, t += 1000, true, 4221, 0));
            continue;
        }
        t += trial == 3 ? 3000 : 1000;
        int mv = trial == 4 ? 4049 : trial == 5 ? 4301 : trial == 6 ? -1 : 4221;
        CHECK(!charge_sample(&s, t, trial != 2, mv, trial == 7 ? -1 : 0));
        CHECK(s.indicator == CHARGE_NONE);
        for (int i = 0; i < 62; ++i)
            CHECK(!charge_sample(&s, t += 1000, true, 4221, 0));
    }
    for (int i = 0; i < 75; ++i)
        CHECK(!charge_sample(&s, t += 1000, false, 4100, 1));
    CHECK(s.indicator == CHARGE_ACTIVE && !s.qualified);
    CHECK(!charge_sample(&s, t += 1000, false, 4100, 0));
    CHECK(s.indicator == CHARGE_NONE);
}

int main(void) {
    test_charging();
    test_scout();
    test_cues();
    test_shortlist();
    test_fleet_power();
    test_meeting();
    test_link();
    test_display();
    test_lift();
    test_pickup();
    test_power_key();
    test_rotation();
    test_wearer_flip();
    test_panel_strips();
    test_button();
    test_isolated_tap();
    test_card();
    test_agenda();
    test_name();
    printf(fails ? "%d FAILED\n" : "all tests passed\n", fails);
    return fails != 0;
}
