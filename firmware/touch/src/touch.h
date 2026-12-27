#pragma once

#include <stdbool.h>
#include <stdint.h>

enum { TOUCH_W = 240, TOUCH_H = 320, TOUCH_DEBOUNCE_MS = 20, VIEW_MS = 6000 };

typedef enum { TOUCH_INVALID, TOUCH_RELEASED, TOUCH_PRESSED } touch_sample_t;
typedef struct { uint16_t x, y; } touch_point_t;

typedef struct {
    bool pressed;
    bool debouncing;
    uint32_t candidate_since;
} touch_filter_t;

typedef struct {
    bool visible;
    uint32_t shown_at;
} view_t;

// FT6336G TD_STATUS and P1 coordinates (five bytes beginning at register 0x02).
touch_sample_t touch_decode(const uint8_t report[5], touch_point_t *point);
bool touch_new_press(touch_filter_t *filter, touch_sample_t sample, uint32_t now);
void view_shown(view_t *view, uint32_t now);
bool view_expired(view_t *view, uint32_t now);
