#include "wake.h"

void wake_init(wake_t *w, uint32_t now) {
    wake_t zero = {0};
    *w = zero;
    wake_request(w, now, WAKE_BOOT);
}

void wake_request(wake_t *w, uint32_t now, wake_reason_t why) {
    w->on = true;
    w->reason = why;
    w->until = now + WAKE_AWAKE_MS;
    w->count[why]++;
}

void wake_update(wake_t *w, uint32_t now) {
    if (w->on && (int32_t)(now - w->until) >= 0) {
        w->on = false;
        w->cooling = true;
        w->cooldown_until = now + WAKE_COOLDOWN_MS;
    }
    if (w->cooling && (int32_t)(now - w->cooldown_until) >= 0) w->cooling = false;
}

enum { MOVING, REST, VIEW };

// Posture from the angle between the screen normal and straight up. cos^2 in permille avoids sqrt.
static int posture(int x, int y, int z) {
    int64_t m2 = (int64_t)x * x + (int64_t)y * y + (int64_t)z * z;
    if (m2 < 800 * 800 || m2 > 1200 * 1200) return MOVING; // not about 1 g: accelerating
    int64_t c = (int64_t)z * z * 1000 / m2;
    bool up = z * WAKE_UP_Z > 0;
    if (up && c >= 179 && c <= 821) return VIEW;  // 25 to 65 degrees from facing up
    if (!up || c <= 117 || c >= 883) return REST; // hanging (beyond 70) or flat (within 20)
    return MOVING;                                // margin between the two
}

static int mag(int v) {
    return v < 0 ? -v : v;
}

void wake_accel(wake_t *w, uint32_t now, int x, int y, int z) {
    int p = posture(x, y, z);
    bool steady = w->have_prev && mag(x - w->prev[0]) <= WAKE_STEADY_MG &&
                  mag(y - w->prev[1]) <= WAKE_STEADY_MG && mag(z - w->prev[2]) <= WAKE_STEADY_MG;
    w->prev[0] = x;
    w->prev[1] = y;
    w->prev[2] = z;
    w->have_prev = true;
    if (p == REST) {
        if (!w->have_rest || now - w->rest_last > WAKE_REST_GAP_MS) {
            w->rest_start = now;
            w->have_rest = true;
        }
        w->rest_last = now;
    }
    if (p != VIEW || !steady) {
        w->in_view = false;
        return;
    }
    if (!w->in_view) {
        w->in_view = true;
        w->view_start = now;
        w->armed = w->have_rest && w->rest_last - w->rest_start >= WAKE_REST_MS &&
                   now - w->rest_last <= WAKE_LIFT_MS;
    }
    if (w->armed && !w->cooling && now - w->view_start >= WAKE_HOLD_MS) {
        w->armed = w->have_rest = false; // one wake per lift
        wake_request(w, now, WAKE_LIFT);
    }
}

void button_init(button_t *b, uint32_t now, bool pressed) {
    button_t zero = {0};
    *b = zero;
    b->changed = now;
    b->raw = b->down = b->long_sent = pressed;
}

int note_taps(taps_t *t, const button_t *button, int edge, uint32_t now,
              bool enabled, uint32_t generation, uint32_t issued_at) {
    enum { MAX_PRESS = 350, SECOND_TAP = 360 };
    if (!enabled || t->generation != generation || t->issued_at != issued_at) {
        *t = (taps_t){.generation = generation, .issued_at = issued_at};
        if (!enabled) return TAP_NONE;
    }
    if (edge == BUTTON_PRESS) {
        bool twice = t->released && button->changed - t->released_at <= SECOND_TAP;
        t->first_down = !twice;
        t->released = false;
        return twice ? TAP_DOUBLE : TAP_NONE;
    }
    if (t->first_down && now - button->down_at > MAX_PRESS) t->first_down = false;
    if (t->first_down && !button->down) {
        t->released = true;
        t->first_down = false;
        t->released_at = now;
    }
    if (t->released && !button->raw && now - t->released_at > SECOND_TAP) {
        t->released = false;
        return TAP_SINGLE;
    }
    return TAP_NONE;
}

int button_feed(button_t *b, uint32_t now, bool pressed) {
    if (pressed != b->raw) {
        b->raw = pressed;
        b->changed = now;
    }
    if (b->raw != b->down && now - b->changed >= BUTTON_DEBOUNCE_MS) {
        b->down = b->raw;
        if (b->down) {
            b->down_at = now;
            b->long_sent = false;
            return BUTTON_PRESS;
        }
    }
    if (b->down && !b->long_sent && now - b->down_at >= BUTTON_LONG_MS) {
        b->long_sent = true;
        return BUTTON_LONG;
    }
    return BUTTON_NONE;
}
