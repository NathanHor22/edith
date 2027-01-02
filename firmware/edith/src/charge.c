#include "charge.h"

enum { STABLE_MS = 60000, MAX_GAP_MS = 2500 };

bool charge_sample(charge_t *s, uint32_t now, bool host, int mv, int stat) {
    // STAT floats on termination, unplug and some faults. Require a witnessed
    // charge and a second, uninterrupted minute at a plausible end voltage.
    if (!host) *s = (charge_t){0};
    bool continuous = host && now - s->last < MAX_GAP_MS;
    s->last = now;
    if (!continuous || mv < 2700 || mv > 4300) {
        s->qualified = false;
        s->indicator = CHARGE_NONE;
    }
    if (stat == 1 && mv >= 2700 && mv <= 4300) {
        if (s->indicator != CHARGE_ACTIVE) s->began = now;
        s->indicator = CHARGE_ACTIVE;
        s->qualified = host && now - s->began >= STABLE_MS;
        return false;
    }
    // A single mixed window is normal at the transition. Start the
    // confirmation clock at the first entirely inactive window after it.
    if (!s->qualified || mv < 4050 || (stat != 0 && s->indicator != CHARGE_ACTIVE)) {
        s->indicator = CHARGE_NONE;
        s->qualified = false;
        return false;
    }
    if (s->indicator == CHARGE_ACTIVE || s->mixed) {
        s->indicator = CHARGE_CHECK;
        s->mixed = stat != 0;
        s->began = now;
    } else if (now - s->began >= STABLE_MS) {
        s->indicator = CHARGE_FULL;
        if (!s->announced) {
            s->announced = true;
            return true;
        }
    }
    return false;
}

int charge_percent(charge_indicator_t indicator, int estimate, int previous) {
    if (estimate < 0) return -1;
    if (indicator == CHARGE_FULL) return 100;
    if (previous >= 0 && estimate > 0 && estimate < 100 &&
        estimate - previous < 3 && previous - estimate < 3) estimate = previous;
    if ((indicator == CHARGE_ACTIVE || indicator == CHARGE_CHECK) && estimate == 100) return 99;
    return estimate;
}
