#include "touch.h"

touch_sample_t touch_decode(const uint8_t report[5], touch_point_t *point) {
    const unsigned fingers = report[0] & 0x0f;
    if (fingers == 0) return TOUCH_RELEASED;
    if (fingers > 2) return TOUCH_INVALID;

    const unsigned event = report[1] >> 6;
    if (event == 1) return fingers == 1 ? TOUCH_RELEASED : TOUCH_INVALID;
    if (event == 3) return TOUCH_INVALID;

    const uint16_t x = (uint16_t)((report[1] & 0x0f) << 8 | report[2]);
    const uint16_t y = (uint16_t)((report[3] & 0x0f) << 8 | report[4]);
    if (x >= TOUCH_W || y >= TOUCH_H) return TOUCH_INVALID;

    *point = (touch_point_t){x, y};
    return TOUCH_PRESSED;
}

bool touch_new_press(touch_filter_t *filter, touch_sample_t sample, uint32_t now) {
    if (sample == TOUCH_INVALID || (sample == TOUCH_PRESSED) == filter->pressed) {
        filter->debouncing = false;
        return false;
    }
    if (!filter->debouncing) {
        filter->debouncing = true;
        filter->candidate_since = now;
        return false;
    }
    if (now - filter->candidate_since < TOUCH_DEBOUNCE_MS) return false;

    filter->debouncing = false;
    filter->pressed = sample == TOUCH_PRESSED;
    return filter->pressed;
}

void view_shown(view_t *view, uint32_t now) {
    view->visible = true;
    view->shown_at = now;
}

bool view_expired(view_t *view, uint32_t now) {
    if (!view->visible || now - view->shown_at < VIEW_MS) return false;
    view->visible = false;
    return true;
}
