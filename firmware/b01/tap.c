#include "tap.h"

void tap_init(tap_t *d, uint32_t now_us) {
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++)
            d->v[i][j] = 0; // loop, not memset: no libc
    d->n = 0;
    d->count = 0;
    d->strength2 = 0;
    d->t = d->mark = now_us;
    d->block = TAP_HOLD_US;
    d->thr2 = TAP_THRESHOLD * TAP_THRESHOLD;
}

// Squared distance. Components clamp at 2 g: far above threshold, and keeps sums in 32 bits.
static uint32_t dist2(const int16_t *a, const int16_t *b) {
    uint32_t s = 0;
    for (int i = 0; i < 3; i++) {
        int32_t e = (int32_t)a[i] - b[i];
        if (e < 0) e = -e;
        if (e > 8191) e = 8191;
        s += (uint32_t)(e * e);
    }
    return s;
}

int tap_feed(tap_t *d, uint32_t now_us, int16_t x, int16_t y, int16_t z) {
    int16_t s[3] = {x, y, z};
    int hit = 0;
    // Cleared once elapsed, so a later 32-bit wrap of the difference cannot block again.
    if (d->block && now_us - d->mark > d->block) d->block = 0;
    if (d->n && now_us - d->t > TAP_GAP_US) d->n = 0; // also catches time going backwards
    d->t = now_us;
    d->strength2 = 0;
    if (d->n == 3) {
        // A tap is a sharp step: large change over ~6 ms (3 samples) that is also large sample to
        // sample. strength = min(gap, 1.9 * slope); 1.9^2 = 361/100. Slow tilts fail the slope
        // term.
        uint32_t gap = dist2(s, d->v[2]), slope = dist2(s, d->v[0]) / 100 * 361;
        d->strength2 = gap < slope ? gap : slope;
        if (d->strength2 >= d->thr2 && !d->block) {
            d->count++;
            d->mark = now_us;
            d->block = TAP_REFRACTORY_US;
            hit = 1;
        }
    }
    for (int i = 0; i < 3; i++) {
        d->v[2][i] = d->v[1][i];
        d->v[1][i] = d->v[0][i];
        d->v[0][i] = s[i];
    }
    if (d->n < 3) d->n++;
    return hit;
}
