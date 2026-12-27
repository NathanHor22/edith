#include "touch.h"

#include <assert.h>
#include <stdio.h>

static void test_reports(void) {
    touch_point_t point;
    assert(touch_decode((uint8_t[5]){0, 0xff, 0xff, 0xff, 0xff}, &point) == TOUCH_RELEASED);
    assert(touch_decode((uint8_t[5]){1, 0, 0, 0, 0}, &point) == TOUCH_PRESSED);
    assert(point.x == 0 && point.y == 0);
    assert(touch_decode((uint8_t[5]){2, 0x80, 239, 0x51, 63}, &point) == TOUCH_PRESSED);
    assert(point.x == 239 && point.y == 319);
    assert(touch_decode((uint8_t[5]){1, 0, 240, 0, 0}, &point) == TOUCH_INVALID);
    assert(touch_decode((uint8_t[5]){1, 0, 0, 1, 64}, &point) == TOUCH_INVALID);
    assert(touch_decode((uint8_t[5]){3, 0, 0, 0, 0}, &point) == TOUCH_INVALID);
    assert(touch_decode((uint8_t[5]){1, 0xc0, 0, 0, 0}, &point) == TOUCH_INVALID);
    assert(touch_decode((uint8_t[5]){1, 0x40, 0, 0, 0}, &point) == TOUCH_RELEASED);
    assert(touch_decode((uint8_t[5]){2, 0x40, 0, 0, 0}, &point) == TOUCH_INVALID);
}

static void test_touch(void) {
    touch_filter_t filter = {0};
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 0));
    assert(!touch_new_press(&filter, TOUCH_RELEASED, 10));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 15));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 34));
    assert(touch_new_press(&filter, TOUCH_PRESSED, 35));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 7000));
    assert(!touch_new_press(&filter, TOUCH_INVALID, 7010));
    assert(!touch_new_press(&filter, TOUCH_RELEASED, 7040));
    assert(!touch_new_press(&filter, TOUCH_INVALID, 7050));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 7060));
    assert(!touch_new_press(&filter, TOUCH_RELEASED, 7070));
    assert(!touch_new_press(&filter, TOUCH_RELEASED, 7090));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, UINT32_MAX - 9u));
    assert(!touch_new_press(&filter, TOUCH_PRESSED, 9));
    assert(touch_new_press(&filter, TOUCH_PRESSED, 10));
}

static void test_view(void) {
    view_t view = {0};
    assert(!view_expired(&view, 9000));
    view_shown(&view, 100);
    assert(!view_expired(&view, 6099));
    assert(view_expired(&view, 6100));
    assert(!view_expired(&view, 6200));
    view_shown(&view, UINT32_MAX - 1999u);
    assert(!view_expired(&view, 3999));
    assert(view_expired(&view, 4000));
    view_shown(&view, 7000);
    view_shown(&view, 7500);
    assert(!view_expired(&view, 13000));
    assert(view_expired(&view, 13500));
}

int main(void) {
    test_reports();
    test_touch();
    test_view();
    puts("Touch reports, debounce, held contacts, and view timing passed.");
    return 0;
}
