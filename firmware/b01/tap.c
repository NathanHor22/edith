#include "tap.h"

void tap_init(tap_t *d, uint32_t now_us) {
    for (int i = 0; i < 3; i++) { // loops, not memset: no libc
        for (int j = 0; j < 3; j++)
            d->v[i][j] = 0;
        d->avg[i] = d->ref[i] = 0;
    }
    d->n = d->reject = d->grace = 0;
    d->onset = now_us;
    d->state = TAP_HOLD_STILL;
    d->count = d->impacts = d->rejects = 0;
    d->strength2 = 0;
    d->t = d->mark = d->steady = now_us;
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

static int32_t mag(int32_t e) {
    return e < 0 ? -e : e;
}

// Screen near vertical and total close to 1 g (0.8 to 1.2 g), from the moving average.
static int upright(const int32_t *avg) {
    uint32_t m = 0;
    for (int i = 0; i < 3; i++)
        m += (uint32_t)((avg[i] / 32) * (avg[i] / 32));
    return mag(avg[2] / 32) <= TAP_UPRIGHT_Z && m >= 3277u * 3277u && m <= 4915u * 4915u;
}

static void reject(tap_t *d, uint8_t why) {
    d->reject = why;
    d->rejects++;
    d->state = TAP_HOLD_STILL;
}

int tap_feed(tap_t *d, uint32_t now_us, int16_t x, int16_t y, int16_t z) {
    int16_t s[3] = {x, y, z};
    int hit = 0;
    d->reject = 0;
    // Cleared once elapsed, so a later 32-bit wrap of the difference cannot block again.
    if (d->block && now_us - d->mark > d->block) d->block = 0;
    if (d->n && now_us - d->t > TAP_GAP_US) { // also catches time going backwards
        d->n = 0;
        if (d->state == TAP_CHECKING) reject(d, TAP_SAMPLE_GAP);
    }
    if (!d->n) {
        for (int i = 0; i < 3; i++)
            d->avg[i] = s[i] * 32;
        d->steady = now_us;
        d->grace = 0;
    }
    d->t = now_us;
    d->strength2 = 0;
    if (d->n == 3) {
        // A tap is a sharp step: large change over ~6 ms (3 samples) that is also large sample to
        // sample. strength = min(gap, 1.9 * slope); 1.9^2 = 361/100. Slow tilts fail the slope
        // term.
        uint32_t gap = dist2(s, d->v[2]), slope = dist2(s, d->v[0]) / 100 * 361;
        d->strength2 = gap < slope ? gap : slope;
        if (d->strength2 >= d->thr2) {
            if (!d->block) {
                d->impacts++;
                d->mark = now_us;
                d->block = TAP_REFRACTORY_US;
                if (d->state == TAP_READY) {
                    d->state = TAP_CHECKING;
                    if (!d->grace) // in grace, ref already holds the average before the onset
                        for (int i = 0; i < 3; i++)
                            d->ref[i] = d->avg[i];
                    d->grace = 0;
                } else if (d->state == TAP_CHECKING) {
                    reject(d, TAP_NOT_ALONE);
                } else {
                    reject(d, d->state == TAP_HOLD_UPRIGHT ? TAP_NOT_UPRIGHT : TAP_NOT_STILL);
                }
            } else if (d->state == TAP_CHECKING && now_us - d->mark > TAP_RING_US) {
                reject(d, TAP_NOT_ALONE);
            }
        }
    }
    int32_t dev = 0, before[3];
    for (int i = 0; i < 3; i++) {
        int32_t e = mag(s[i] - d->avg[i] / 32);
        if (e > dev) dev = e;
        before[i] = d->avg[i];
        d->avg[i] += s[i] - d->avg[i] / 32;
    }
    int up = upright(d->avg);
    if (d->grace && (!up || now_us - d->onset > TAP_ONSET_US)) { // no sharp step followed
        d->grace = 0;
        d->steady = now_us;
    }
    if (up && dev > TAP_STILL && d->state == TAP_READY && !d->grace &&
        now_us - d->steady >= TAP_STEADY_US) {
        // First motion of a ready badge may be the start of the tap itself: keep it armed briefly,
        // once, with the posture from before the onset as the settle reference.
        d->grace = 1;
        d->onset = now_us;
        for (int i = 0; i < 3; i++)
            d->ref[i] = before[i];
    } else if (!up || (dev > TAP_STILL && !d->grace)) {
        d->steady = now_us;
    } else if (now_us - d->steady > TAP_STEADY_US) // keep the difference small across 32-bit wrap
        d->steady = now_us - TAP_STEADY_US;
    if (d->state == TAP_CHECKING) {
        uint32_t since = now_us - d->mark;
        int back = up && now_us - d->steady >= TAP_QUIET_US;
        for (int i = 0; i < 3; i++)
            back = back && mag(d->avg[i] - d->ref[i]) / 32 <= TAP_RETURN;
        if (since >= TAP_CONFIRM_US && back) {
            d->count++;
            d->state = TAP_HOLD_STILL;
            hit = 1;
        } else if (since >= TAP_DEADLINE_US) {
            reject(d, TAP_NOT_SETTLED);
        }
    }
    if (d->state != TAP_CHECKING)
        d->state = !up ? TAP_HOLD_UPRIGHT
                   : d->grace || (now_us - d->steady >= TAP_STEADY_US && !d->block)
                       ? TAP_READY
                       : TAP_HOLD_STILL;
    for (int i = 0; i < 3; i++) {
        d->v[2][i] = d->v[1][i];
        d->v[1][i] = d->v[0][i];
        d->v[0][i] = s[i];
    }
    if (d->n < 3) d->n++;
    return hit;
}
