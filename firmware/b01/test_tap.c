// Host tests for tap.c. Usage: test_tap [trace.csv [taps]]
// A trace is replayed and must give exactly `taps` accepted taps (default 0). Two formats:
//   time_s,sample,x_g,y_g,z_g,rapid_change_g,tap_number   tapcheck.py, badge flat on the desk.
//     Its labels mark raw impacts only; impacts must match its rule, accepted taps are 0.
//   us,sample,x,y,z                                        raw counts, as in the @A stream.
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
    int x, y, z;     // posture: gravity in counts
    unsigned why[6]; // rejections by reason
} Sim;

static void start(Sim *s, uint32_t t) {
    memset(s, 0, sizeof *s);
    s->t = t;
    s->seed = 1;
    s->y = -G; // worn upright: screen vertical, Y down
    tap_init(&s->d, t);
}
static void pose(Sim *s, int x, int y, int z) {
    s->x = x;
    s->y = y;
    s->z = z;
}
static int noise(Sim *s, int amp) {
    s->seed = s->seed * 1103515245u + 12345u;
    return amp ? (int)((s->seed >> 16) % (2u * amp + 1)) - amp : 0;
}
static void feed(Sim *s, int x, int y, int z) {
    tap_feed(&s->d, s->t, (int16_t)x, (int16_t)y, (int16_t)z);
    s->why[s->d.reject]++;
    s->t += DT;
}
static void still(Sim *s, unsigned ms, int amp) {
    for (unsigned i = 0; i < ms * 1000u / DT; i++)
        feed(s, s->x + noise(s, amp), s->y + noise(s, amp), s->z + noise(s, amp));
}
static void spike(Sim *s) { // sharp 0.37 g X-axis knock with a little ringing
    feed(s, s->x + 1500, s->y, s->z);
    feed(s, s->x - 700, s->y, s->z + 300);
    feed(s, s->x + 300, s->y, s->z - 100);
}

// Decimal with 1-10 integer and up to `places` fraction digits, scaled by 10^places.
static const char *fixed(const char *p, int places, long long *out) {
    long long sign = 1, n = 0;
    int whole = 0, frac = 0;
    if (*p == '-') {
        sign = -1;
        p++;
    }
    while (*p >= '0' && *p <= '9') {
        if (++whole > 10) return NULL;
        n = n * 10 + *p++ - '0';
    }
    if (!whole) return NULL;
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9') {
            if (++frac > places) return NULL;
            n = n * 10 + *p++ - '0';
        }
        if (!frac) return NULL;
    }
    for (; frac < places; frac++)
        n *= 10;
    *out = sign * n;
    return p;
}
// Comma-separated fields, then end of line. Returns 0 if malformed.
static int fields(const char *p, int count, int places, long long *v) {
    for (int i = 0; i < count; i++) {
        if (!(p = fixed(p, places, &v[i]))) return 0;
        if (i < count - 1 ? *p++ != ',' : (*p && strcmp(p, "\n") && strcmp(p, "\r\n"))) return 0;
    }
    return 1;
}
static int axes(const long long *v, int16_t a[3]) {
    for (int i = 0; i < 3; i++) {
        if (v[i] < -32768 || v[i] > 32767) return 0;
        a[i] = (int16_t)v[i];
    }
    return 1;
}
// tapcheck.py row: time under 2^32 us, axes within int16. Returns 0 if malformed.
static int parse_row(const char *p, long long v[7], int16_t a[3]) {
    long long r[3];
    if (!fields(p, 7, 5, v)) return 0;
    if (v[0] < 0 || v[0] * 10 > 0xffffffffLL || v[1] < 0 || v[5] < 0 || v[6] < 0) return 0;
    for (int i = 0; i < 3; i++)
        r[i] = (v[2 + i] * G + (v[2 + i] < 0 ? -50000 : 50000)) / 100000;
    return axes(r, a);
}
// Raw row: us,sample,x,y,z integers. Returns 0 if malformed.
static int parse_raw(const char *p, long long v[5], int16_t a[3]) {
    if (!fields(p, 5, 0, v)) return 0;
    if (v[0] < 0 || v[0] > 0xffffffffLL || v[1] < 0) return 0;
    return axes(v + 2, a);
}

static void replay(const char *path, unsigned want) {
    static const char motion[] = "time_s,sample,x_g,y_g,z_g,rapid_change_g,tap_number";
    static const char raw[] = "us,sample,x,y,z";
    char line[256];
    FILE *f = fopen(path, "r");
    if (!f) {
        printf("FAIL cannot open %s\n", path);
        fails++;
        return;
    }
    int kind = 0;
    if (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        kind = !strcmp(line, motion) ? 1 : !strcmp(line, raw) ? 2 : 0;
    }
    unsigned rows = 0, bench = 0, miss = 0, expect = 0, why[6] = {0};
    long long last = 0, t0 = 0;
    uint32_t prev = 0;
    tap_t d = {0};
    const uint32_t base = 0u - 26500000u; // tapcheck traces: wrap between the first two impacts
    while (kind && fgets(line, sizeof line, f)) {
        long long v[7];
        int16_t a[3];
        int ok = (strchr(line, '\n') || feof(f)) &&
                 (kind == 1 ? parse_row(line, v, a) : parse_raw(line, v, a));
        uint32_t t = ok ? (kind == 1 ? base + (uint32_t)(v[0] * 10) : (uint32_t)v[0]) : 0;
        if (!ok || (rows && (int32_t)(t - prev) < 0)) {
            printf("FAIL replay: malformed row %u: %.80s\n", rows + 2, line);
            kind = 0;
            break;
        }
        prev = t;
        if (!rows++) {
            tap_init(&d, t);
            t0 = v[0];
        }
        unsigned before = d.impacts;
        if (tap_feed(&d, t, a[0], a[1], a[2])) printf("replay tap %u at %s", d.count, line);
        why[d.reject]++;
        if (kind == 1) {
            // tapcheck.py stopped labelling after 3, so compare impacts with its rule uncapped:
            // logged strength >= 0.22 g, 0.45 s settle, 0.38 s refractory.
            int impact = d.impacts != before;
            int ref = v[5] >= 22000 && v[0] - t0 >= 45000 && (!expect || v[0] - last > 38000);
            if (ref) {
                expect++;
                last = v[0];
            }
            bench += v[6] > 0;
            if (impact != ref || (v[6] > 0 && !impact)) {
                miss++;
                printf("replay impact mismatch at %s", line);
            }
        }
    }
    fclose(f);
    if (!kind) {
        printf("FAIL replay: unexpected header or malformed data in %s\n", path);
        fails++;
        return;
    }
    printf("replay: %u samples, %u taps (want %u), %u impacts, rejected: %u not upright, %u not "
           "still, %u not alone, %u not settled, %u gap\n",
           rows, d.count, want, d.impacts, why[1], why[2], why[3], why[4], why[5]);
    CHECK(rows > 0 && d.count == want);
    if (kind == 1) {
        printf("replay: bench rule %u impacts, bench labelled %u, %u mismatches\n", expect, bench,
               miss);
        CHECK(miss == 0 && d.impacts == expect);
    }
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

    { // replay parsers reject malformed rows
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
        CHECK(parse_raw("4294967295,7,-64,823,-4152\r\n", v, a) && a[0] == -64 && a[2] == -4152);
        CHECK(!parse_raw("4294967296,7,0,0,0\n", v, a)); // time past 2^32 us
        CHECK(!parse_raw("1,7,0,40000,0\n", v, a));      // beyond int16
        CHECK(!parse_raw("1,7,0.5,0,0\n", v, a));        // not an integer
        CHECK(!parse_raw("1,7,0,0\n", v, a));            // 4 fields
        CHECK(!parse_raw("1,7,0,0,0 \n", v, a));         // trailing junk
    }

    memset(&s.d, 0x55, sizeof s.d);
    tap_init(&s.d, 0);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++)
            CHECK(s.d.v[i][j] == 0 && s.d.avg[i] == 0 && s.d.ref[i] == 0); // state initialised
    CHECK(s.d.state == TAP_HOLD_STILL && s.d.count == 0 && s.d.impacts == 0 && !s.d.grace);

    // Positives: upright, still, isolated taps.
    start(&s, 0);
    still(&s, 5000, 20);
    CHECK(s.d.count == 0 && s.d.impacts == 0 && s.d.state == TAP_READY); // resting upright

    start(&s, 0);
    pose(&s, 0, -4000, 880); // leaning back 12 degrees
    still(&s, 600, 30);
    spike(&s);
    still(&s, 600, 30);
    CHECK(s.d.count == 1); // single tap

    start(&s, 0);
    still(&s, 600, 20);
    for (int i = 0; i < 25; i++) {
        spike(&s);
        still(&s, 1000, 20);
    }
    CHECK(s.d.count == 25 && s.d.rejects == 0); // 1 s spacing beyond 20

    start(&s, 0);
    still(&s, 600, 0);
    feed(&s, s.x + 2990, s.y, s.z); // single-sample 0.73 g impulse
    still(&s, 1000, 0);
    CHECK(s.d.count == 1);

    start(&s, 0);
    still(&s, 600, 20);
    feed(&s, s.x + 350, s.y, s.z); // 0.17 g rising edge 2 ms before the sharp step
    feed(&s, s.x + 700, s.y, s.z);
    CHECK(s.d.state == TAP_READY && s.d.grace);
    spike(&s);
    still(&s, 1000, 20);
    CHECK(s.d.count == 1 && s.d.rejects == 0);

    start(&s, 0);
    still(&s, 600, 20);
    for (int i = 1; i <= 16; i++) // slow rise over 35 ms, then the step
        feed(&s, s.x + 44 * i, s.y, s.z);
    feed(&s, s.x + 2700, s.y, s.z);
    feed(&s, s.x - 700, s.y, s.z + 300);
    still(&s, 1000, 20);
    CHECK(s.d.count == 1 && s.d.rejects == 0);

    // Negatives.
    start(&s, 0);
    still(&s, 3000, 150);
    CHECK(s.d.count == 0 && s.d.impacts == 0); // handling noise, +-0.04 g per axis

    start(&s, 0);
    pose(&s, 0, 0, -G); // flat on the desk, screen up
    still(&s, 600, 20);
    for (int i = 0; i < 5; i++) {
        spike(&s);
        still(&s, 1000, 20);
    }
    CHECK(s.d.count == 0 && s.d.impacts == 5 && s.why[TAP_NOT_UPRIGHT] == 5);
    CHECK(s.d.state == TAP_HOLD_UPRIGHT);

    start(&s, 0);
    pose(&s, 0, 0, G); // face down
    still(&s, 600, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0);

    start(&s, 0);
    still(&s, 100, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.d.impacts == 0); // inside settle hold

    start(&s, 0);
    still(&s, 600, 0);
    feed(&s, s.x + 600, s.y, s.z); // jostle, too gentle to be an impact
    still(&s, 150, 0);
    CHECK(s.d.state == TAP_HOLD_STILL);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_STILL] == 1); // not steady long enough
    still(&s, 400, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 1); // re-armed after settling

    start(&s, 0);
    still(&s, 600, 0);
    feed(&s, s.x + 700, s.y, s.z); // motion, but no sharp step within the onset grace
    feed(&s, s.x + 700, s.y, s.z);
    still(&s, 100, 0);
    CHECK(s.d.state == TAP_HOLD_STILL && !s.d.grace);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_STILL] == 1);

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 45; i++) // 100 ms of +-0.17 g sway must not keep renewing the grace
        feed(&s, s.x + (i % 28 < 14 ? i % 28 : 28 - i % 28) * 100 - 700, s.y, s.z);
    CHECK(s.d.impacts == 0 && s.d.state == TAP_HOLD_STILL);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_STILL] == 1);

    start(&s, 0);
    pose(&s, 0, 0, -G); // no grace while flat
    still(&s, 600, 0);
    feed(&s, s.x + 700, s.y, s.z);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && !s.d.grace && s.why[TAP_NOT_UPRIGHT] == 1);

    start(&s, 0);
    still(&s, 600, 0);
    s.t += 50000; // no grace after a gap
    for (int i = 0; i < 4; i++)
        feed(&s, s.x, s.y, s.z);
    feed(&s, s.x + 700, s.y, s.z);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_STILL] == 1);

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 5; i++) {
        spike(&s);
        still(&s, 60, 0);
    }
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_ALONE] == 1); // burst of repeated hits

    start(&s, 0);
    still(&s, 600, 0);
    spike(&s);
    still(&s, 200, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0); // double tap is not a single tap

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 150; i++) { // sustained jostling: steps of up to 0.4 g every 20 ms
        int jx = noise(&s, 1600), jy = noise(&s, 1600), jz = noise(&s, 1600);
        for (int k = 0; k < 9; k++)
            feed(&s, s.x + jx, s.y + jy, s.z + jz);
    }
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.d.impacts >= 5);

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i <= 900; i++) // slow tilt: upright to flat and back in 4 s
        feed(&s, 0, -G + G * (i < 450 ? i : 900 - i) / 450, -G * (i < 450 ? i : 900 - i) / 450);
    CHECK(s.d.count == 0 && s.d.impacts == 0);

    start(&s, 0);
    pose(&s, 0, 0, -G);
    still(&s, 600, 0);
    for (int i = 0; i <= 270; i++) // lift: flat to upright in 0.6 s with growing sway
        feed(&s, (i % 20 < 10 ? 1 : -1) * i * 3, -G * i / 270, -G + G * i / 270);
    pose(&s, 0, -G, 0);
    spike(&s); // knock on arrival
    still(&s, 1000, 0);
    CHECK(s.d.count == 0);

    start(&s, 0);
    still(&s, 600, 0);
    spike(&s); // sharp pickup: impact, then carried away and rotating for 0.3 s
    for (int i = 0; i <= 136; i++)
        feed(&s, 2500 * i / 136, -G + 1200 * i / 136, 1500 * i / 136);
    pose(&s, 2500, -G + 1200, 1500);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_SETTLED] == 1);

    start(&s, 0);
    still(&s, 600, 0);
    spike(&s); // knock that leaves the badge in a new posture
    pose(&s, 1500, -3700, 900);
    still(&s, 800, 0);
    CHECK(s.d.count == 0 && s.why[TAP_NOT_SETTLED] == 1);

    start(&s, 0);
    still(&s, 600, 0);
    for (int i = 0; i < 100; i++) // set down: moving, then a knock and flat
        feed(&s, (i & 4) ? 900 : -900, -G + 41 * i, -41 * i);
    pose(&s, 0, 0, -G);
    spike(&s);
    still(&s, 1000, 0);
    CHECK(s.d.count == 0);

    start(&s, 0);
    still(&s, 600, 0);
    s.t += 50000; // display stall
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 0); // impact right after a gap is not armed
    still(&s, 400, 0);
    spike(&s);
    s.t += 50000; // gap while checking
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.why[TAP_SAMPLE_GAP] == 1);
    s.t -= 1000000;
    for (int i = 0; i < 5; i++)
        feed(&s, 0, 0, G); // clock stepped backwards
    still(&s, 600, 0);
    CHECK(s.d.count == 0);

    start(&s, 0);
    still(&s, 600, 0);
    s.t += 50000;
    pose(&s, G, 0, 0);
    still(&s, 600, 0);
    CHECK(s.d.count == 0 && s.d.impacts == 0); // orientation jumps across gaps are not impacts

    // Time and range.
    start(&s, 0u - 1700000u);
    still(&s, 600, 0);
    spike(&s);
    still(&s, 1000, 0);
    spike(&s);
    still(&s, 1000, 0);
    spike(&s);
    still(&s, 600, 0);
    CHECK(s.d.count == 3); // taps across the 32-bit wrap

    start(&s, 0u - 1200000u);
    still(&s, 1050, 0);
    spike(&s);
    still(&s, 200, 0);
    spike(&s);
    CHECK(s.d.impacts == 1); // refractory holds across the wrap

    start(&s, 0);
    still(&s, 600, 0);
    feed(&s, -32768, -32768, -32768);
    feed(&s, 32767, 32767, 32767);
    feed(&s, -32768, 32767, -32768);
    still(&s, 1000, 0);
    CHECK(s.d.impacts == 1 && s.d.count <= 1); // full-scale values do not overflow

    if (argc > 1) replay(argv[1], argc > 2 ? (unsigned)atoi(argv[2]) : 0);

    printf(fails ? "%d FAILED\n" : "all tests passed\n", fails);
    return fails != 0;
}
