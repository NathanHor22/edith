// Host tests for tap.c. Usage: test_tap [bench.csv]
// The optional CSV (time_s,sample,x_g,y_g,z_g,rapid_change_g,tap_number from tapcheck.py) is
// replayed and must find the bench's marked taps and every other row its detector rule would have
// counted.
#include "tap.h"
#include "font.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            printf("FAIL line %d: %s\n", __LINE__, #c);                                            \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)
#define DT 2200u // ~455 Hz, the bench sample rate
#define G  4096

typedef struct {
    tap_t d;
    uint32_t t;
    unsigned seed;
} Sim;

static void start(Sim *s, uint32_t t) {
    s->t = t;
    s->seed = 1;
    tap_init(&s->d, t);
}
static int noise(Sim *s, int amp) {
    s->seed = s->seed * 1103515245u + 12345u;
    return (int)((s->seed >> 16) % (2u * amp + 1)) - amp;
}
static void feed(Sim *s, int x, int y, int z) {
    tap_feed(&s->d, s->t, (int16_t)x, (int16_t)y, (int16_t)z);
    s->t += DT;
}
static void still(Sim *s, unsigned ms, int amp) {
    for (unsigned i = 0; i < ms * 1000u / DT; i++)
        feed(s, noise(s, amp), noise(s, amp), G + noise(s, amp));
}
static void spike(Sim *s) {
    feed(s, 1500, 0, G);
    feed(s, -700, 0, G + 300);
    feed(s, 300, 0, G - 100);
}

// Decimal with 1-9 integer and up to 5 fraction digits, in 1e-5 units. NULL if malformed.
static const char *fix5(const char *p, long long *out) {
    long long sign = 1, n = 0;
    int whole = 0, frac = 0;
    if (*p == '-') {
        sign = -1;
        p++;
    }
    while (*p >= '0' && *p <= '9') {
        if (++whole > 9) return NULL;
        n = n * 10 + *p++ - '0';
    }
    if (!whole) return NULL;
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9') {
            if (++frac > 5) return NULL;
            n = n * 10 + *p++ - '0';
        }
        if (!frac) return NULL;
    }
    for (; frac < 5; frac++)
        n *= 10;
    *out = sign * n;
    return p;
}
// One tapcheck.py row: 7 fields, time under 2^32 us, raw axes within int16. Returns 0 if malformed.
static int parse_row(const char *p, long long v[7], int16_t a[3]) {
    for (int i = 0; i < 7; i++) {
        if (!(p = fix5(p, &v[i]))) return 0;
        if (i < 6 ? *p++ != ',' : (*p && strcmp(p, "\n") && strcmp(p, "\r\n"))) return 0;
    }
    if (v[0] < 0 || v[0] * 10 > 0xffffffffLL || v[1] < 0 || v[5] < 0 || v[6] < 0) return 0;
    for (int i = 0; i < 3; i++) {
        long long r = (v[2 + i] * G + (v[2 + i] < 0 ? -50000 : 50000)) / 100000;
        if (r < -32768 || r > 32767) return 0;
        a[i] = (int16_t)r;
    }
    return 1;
}

int main(int argc, char **argv) {
    Sim s;

    { // every glyph the screen draws exists; unknown characters are blank, never out of bounds
        int lit[36] = {0};
        for (int k = 0; k < 36; k++)
            for (int r = 0; r < 7; r++)
                lit[k] |= font[k][r];
        for (char c = '0'; c <= '9'; c++)
            CHECK(glyph_index(c) == c - '0' + 26 && lit[glyph_index(c)]);
        for (char c = 'A'; c <= 'Z'; c++)
            CHECK(glyph_index(c) == c - 'A' && lit[glyph_index(c)]);
        for (int i = 26; i < 36; i++)
            for (int j = 26; j < i; j++)
                CHECK(memcmp(font[i], font[j], 7) != 0);
        CHECK(glyph_index(' ') < 0 && glyph_index('/') < 0 && glyph_index('a') < 0 &&
              glyph_index(':') < 0);
    }

    { // replay parser rejects malformed rows
        long long v[7];
        int16_t a[3];
        CHECK(parse_row("1.00000,2,0.10000,-0.20000,-1.00000,0.01000,0\n", v, a) && a[0] == 410 &&
              a[1] == -819 && a[2] == -4096);
        CHECK(!parse_row("1.0,2,0.1,0.2,1.0,0.0\n", v, a));           // 6 fields
        CHECK(!parse_row("1.0,2,0.1,0.2,1.0,0.0,0,9\n", v, a));       // 8 fields
        CHECK(!parse_row("1.0,2,x,0.2,1.0,0.0,0\n", v, a));           // not a number
        CHECK(!parse_row("1.0,2,,0.2,1.0,0.0,0\n", v, a));            // empty field
        CHECK(!parse_row("1.0,2,0.123456,0.2,1.0,0.0,0\n", v, a));    // too many decimals
        CHECK(!parse_row("1.0,2,9.0,0.2,1.0,0.0,0\n", v, a));         // beyond +-8 g
        CHECK(!parse_row("99999999999,2,0.1,0.2,1.0,0.0,0\n", v, a)); // digit overflow
        CHECK(!parse_row("5000.0,2,0.1,0.2,1.0,0.0,0\n", v, a));      // time past 2^32 us
        CHECK(!parse_row("1.0,-2,0.1,0.2,1.0,0.0,0\n", v, a));        // negative sample
    }

    memset(&s.d, 0x55, sizeof s.d);
    tap_init(&s.d, 0);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++)
            CHECK(s.d.v[i][j] == 0); // history initialised

    start(&s, 0);
    still(&s, 5000, 20);
    CHECK(s.d.count == 0); // resting

    start(&s, 0);
    still(&s, 3000, 150);
    CHECK(s.d.count == 0); // handling noise, +-0.04 g per axis

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i <= 450; i++)
        feed(&s, G * i / 450, 0, G - G * i / 450); // 90 degree tilt in 1 s
    for (int i = 450; i >= 0; i--)
        feed(&s, G * i / 450, 0, G - G * i / 450);
    CHECK(s.d.count == 0); // slow tilt

    start(&s, 0);
    still(&s, 100, 0);
    spike(&s);
    CHECK(s.d.count == 0); // inside settle hold
    still(&s, 600, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 1); // single tap

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 25; i++) {
        spike(&s);
        still(&s, 1000, 20);
    }
    CHECK(s.d.count == 25); // sequence beyond 20

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 5; i++) {
        spike(&s);
        still(&s, 60, 0);
    }
    CHECK(s.d.count == 1); // repeated hits within 380 ms count once
    still(&s, 400, 0);
    spike(&s);
    CHECK(s.d.count == 2);

    start(&s, 0);
    still(&s, 600, 0);
    s.t += 50000; // display stall
    feed(&s, G, 0, 0);
    for (int i = 0; i < 200; i++)
        feed(&s, G, 0, 0);
    s.t -= 1000000;
    for (int i = 0; i < 5; i++)
        feed(&s, 0, 0, G); // clock stepped backwards
    CHECK(s.d.count == 0); // orientation jumps across gaps are not taps

    start(&s, 0u - 1700000u);
    still(&s, 600, 0);
    spike(&s);
    still(&s, 1000, 0);
    spike(&s);
    still(&s, 1000, 0);
    spike(&s);
    CHECK(s.d.count == 3); // taps across the 32-bit wrap
    start(&s, 0u - 1200000u);
    still(&s, 1050, 0);
    spike(&s);
    still(&s, 200, 0);
    spike(&s);
    CHECK(s.d.count == 1); // refractory holds across the wrap

    start(&s, 0);
    still(&s, 600, 0);
    feed(&s, -32768, -32768, -32768);
    feed(&s, 32767, 32767, 32767);
    feed(&s, -32768, 32767, -32768);
    CHECK(s.d.count == 1); // full-scale values do not overflow

    if (argc > 1) {
        FILE *f = fopen(argv[1], "r");
        if (!f) {
            printf("FAIL cannot open %s\n", argv[1]);
            return 1;
        }
        char line[256];
        unsigned rows = 0, bench = 0, miss = 0, expect = 0;
        long long last = 0, t0 = 0, prev = 0;
        tap_t d = {0};
        const uint32_t base = 0u - 26500000u; // wrap between the first two bench taps
        static const char header[] = "time_s,sample,x_g,y_g,z_g,rapid_change_g,tap_number";
        if (!fgets(line, sizeof line, f) || strncmp(line, header, sizeof header - 1)) {
            printf("FAIL replay: unexpected header\n");
            fclose(f);
            return 1;
        }
        while (fgets(line, sizeof line, f)) {
            long long v[7];
            int16_t a[3];
            if ((!strchr(line, '\n') && !feof(f)) || !parse_row(line, v, a) ||
                (rows && v[0] < prev)) {
                printf("FAIL replay: malformed row %u: %.80s\n", rows + 2, line);
                fclose(f);
                return 1;
            }
            prev = v[0];
            uint32_t t = base + (uint32_t)(v[0] * 10); // 1e-5 s units to us
            if (!rows++) {
                tap_init(&d, t);
                t0 = v[0];
            }
            int hit = tap_feed(&d, t, a[0], a[1], a[2]);
            // tapcheck.py stopped labelling after 3 taps, so compare with its rule uncapped:
            // logged strength >= 0.22 g, 0.45 s settle, 0.38 s refractory.
            int ref = v[5] >= 22000 && v[0] - t0 >= 45000 && (!expect || v[0] - last > 38000);
            if (ref) {
                expect++;
                last = v[0];
            }
            bench += v[6] > 0;
            if (hit != ref || (v[6] > 0 && !hit)) {
                miss++;
                printf("replay mismatch at %s", line);
            }
            if (hit) printf("replay tap %u at %s", (unsigned)d.count, line);
        }
        fclose(f);
        printf("replay: %u samples, %u taps (bench rule %u, bench labelled %u), %u mismatches\n",
               rows, (unsigned)d.count, expect, bench, miss);
        CHECK(rows > 0 && miss == 0 && d.count == expect);
    }

    printf(fails ? "%d FAILED\n" : "all tests passed\n", fails);
    return fails != 0;
}
