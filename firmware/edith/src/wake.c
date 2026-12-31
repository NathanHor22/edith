#include "wake.h"

void wake_init(wake_t *w, uint32_t now) {
    wake_t zero = {0};
    *w = zero;
    wake_request(w, now, WAKE_BOOT);
}

void wake_request(wake_t *w, uint32_t now, wake_reason_t why) {
    uint32_t duration = why == WAKE_POWER || why == WAKE_BUTTON ? WAKE_MANUAL_MS : WAKE_AWAKE_MS;
    // A glance or an alert must never shorten a deliberate button wake.
    if (!w->on || (int32_t)(w->until - now) < (int32_t)duration)
        w->until = now + duration;
    w->on = true;
    w->reason = why;
    w->count[why]++;
    if (why != WAKE_LIFT) w->pickup.returning = REST_NONE;
}

void wake_sleep(wake_t *w) {
    w->on = false;
    w->pickup = (pickup_t){0};
}

void wake_update(wake_t *w, uint32_t now) {
    if (w->on && (int32_t)(now - w->until) >= 0) {
        w->on = false;
        w->pickup.returning = REST_NONE;
    }
}

bool wake_power_key(wake_t *w, power_key_t *power, uint32_t now, bool pressed,
                    bool visible, bool required) {
    int edge = button_feed(&power->key, now, pressed);
    if (edge == BUTTON_PRESS) {
        power->blank_on_release = visible;
        if (!visible) wake_request(w, now, WAKE_POWER);
    }
    if (required || edge == BUTTON_LONG) power->blank_on_release = false;
    if (!power->key.down && power->blank_on_release) {
        power->blank_on_release = false;
        wake_sleep(w);
    }
    return edge == BUTTON_LONG;
}

static int mag(int v) {
    return v < 0 ? -v : v;
}

// A level lift off a desk may barely change the angle. Require two samples
// accelerating up, then braking, then a steady view. Ignore single knocks.
static bool level_lift(pickup_t *p, uint32_t now, int up) {
    if (p->impulse && now - p->impulse_start > 900u) p->impulse = 0;
    if (p->impulse < 2) {
        if (up > 1080) {
            if (!p->impulse) p->impulse_start = now;
            ++p->impulse;
        } else p->impulse = 0;
    } else if (up < 870 && up > 400) p->impulse = 3;
    return p->impulse == 3;
}

void wake_accel(wake_t *w, uint32_t now, int x, int y, int z) {
    pickup_t *p = &w->pickup;
    if (now - p->last > 100u) *p = (pickup_t){0}; // lost samples cannot prove a hold
    p->last = now;
    int up = z * WAKE_UP_Z;
    int64_t m2 = (int64_t)x * x + (int64_t)y * y + (int64_t)z * z;
    bool gravity = m2 >= 800 * 800 && m2 <= 1200 * 1200;
    // Squared cosine of screen tilt in permille. Independent of the upper edge.
    int c = gravity ? (int)((int64_t)z * z * 1000 / m2) : 0;
    rest_t rest = REST_NONE;
    if (gravity) {
        if (c <= 100) rest = REST_HANG;
        else if (up < 0) rest = REST_DOWN;
        else if (c >= 950) rest = REST_DESK;
        else rest = REST_TILTED;
    }
    if (rest != p->rest || (rest == REST_TILTED && mag(up - p->rest_up) > 80)) {
        p->rest = rest;
        p->rest_up = up;
        p->rest_start = now;
    }
    if (p->returning && w->on) {
        // A horizontal view after a lanyard flip is not a new desk pickup.
        if (rest == p->returning && (rest != REST_TILTED || mag(up - p->tilted_up) < 100) &&
            now - p->rest_start >= WAKE_PUT_AWAY_MS) {
            w->on = false;
            *p = (pickup_t){.rest = rest, .origin = rest, .last = now, .left = now,
                            .rest_up = up, .tilted_up = up, .hang_x = x, .hang_y = y};
        }
        return;
    }
    if (p->origin && now - p->left > WAKE_LIFT_MS) {
        p->origin = REST_NONE;
        p->crossed = p->in_view = false;
        p->impulse = 0;
    }
    // A sloping shirt or stand also supplies a baseline. Do not replace the
    // starting pose with a tilted pose midway through the same gesture.
    bool settled = rest == REST_TILTED ? !p->origin && now - p->rest_start >= 800u :
                                         rest && now - p->rest_start >= WAKE_REST_MS;
    if (settled && rest != p->origin) {
        p->origin = rest;
        p->tilted_up = p->rest_up;
        p->left = now;
        p->crossed = p->in_view = false;
        p->impulse = 0;
    }
    if (!p->origin) return;
    bool viewing = false;
    if (p->origin == REST_HANG) {
        if (gravity && up > 0 && c >= 650) p->crossed = true;
        // A full flip can end almost upright on the wearer's side.
        viewing = up > 0 && c >= (p->in_view ? 120 : 140);
        if (p->crossed && up >= -100 && x * p->hang_x + y * p->hang_y < 0) viewing = true;
        if (rest == REST_HANG && !viewing) {
            p->hang_x = x;
            p->hang_y = y;
            p->crossed = false;
        }
    } else if (p->origin == REST_DESK) {
        bool lifted = level_lift(p, now, up);
        viewing = up >= -100 && (c <= 910 || lifted);
    } else if (p->origin == REST_TILTED) {
        // Lowering a tilted screen to a hanging position is not a pickup.
        viewing = up > 0 && c >= 140 && c <= 910 && mag(up - p->tilted_up) >= 400;
    } else {
        viewing = up > 0 && c >= 145 && c <= 910;
    }
    if (rest == p->origin && !viewing &&
        (rest != REST_TILTED || mag(up - p->tilted_up) <= 100)) p->left = now;
    if (!gravity || !viewing) {
        p->in_view = false;
        return;
    }
    // Compare to the first sample, so a slow sweep cannot count as a hold.
    if (!p->in_view || mag(x - p->anchor[0]) + mag(y - p->anchor[1]) +
                       mag(z - p->anchor[2]) > WAKE_STEADY_MG) {
        p->anchor[0] = x;
        p->anchor[1] = y;
        p->anchor[2] = z;
        p->view_start = now;
        p->in_view = true;
    }
    if (now - p->view_start >= WAKE_HOLD_MS) {
        rest_t from = p->origin;
        int tilted_up = p->tilted_up;
        *p = (pickup_t){.last = now, .tilted_up = tilted_up};
        // Leave a manually opened screen on its longer timer.
        if (w->on && (int32_t)(w->until - now) >= (int32_t)WAKE_AWAKE_MS) return;
        wake_request(w, now, WAKE_LIFT);
        if (rest != from || from == REST_TILTED) p->returning = from;
    }
}

void button_init(button_t *b, uint32_t now, bool pressed) {
    button_t zero = {0};
    *b = zero;
    b->changed = now;
    b->raw = b->down = b->long_sent = pressed;
}

int button_taps(taps_t *t, const button_t *button, int edge, uint32_t now,
              bool enabled, uint32_t generation, uint32_t issued_at) {
    enum { MAX_PRESS = 350 };
    if (!enabled || t->generation != generation || t->issued_at != issued_at) {
        *t = (taps_t){.generation = generation, .issued_at = issued_at};
        if (!enabled) return TAP_NONE;
    }
    if (edge == BUTTON_PRESS) {
        bool twice = t->released && button->changed - t->released_at <= SECOND_TAP_MS;
        t->first_down = !twice;
        t->released = false;
        return TAP_NONE; // Consume both presses of the retired double-tap shortcut.
    }
    if (t->first_down && now - button->down_at > MAX_PRESS) t->first_down = false;
    if (t->first_down && !button->down) {
        t->released = true;
        t->first_down = false;
        t->released_at = now;
    }
    if (t->released && !button->raw && now - t->released_at > SECOND_TAP_MS) {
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
