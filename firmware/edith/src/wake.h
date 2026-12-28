#pragma once
#include <stdbool.h>
#include <stdint.h>

// Display wake policy and wake button debounce. Portable C: no ESP-IDF calls, host tested.
// Times are wrapping uint32 milliseconds. Acceleration is in mg, Z normal to the screen.
//
// Lift to view: the badge rests (hanging on a lanyard or flat on a desk), is lifted to a viewing
// angle within 2 s and held there steadily for 0.4 s. A lift wakes the display once; it re-arms
// only after a new rest, so holding, walking or a tilted stand cannot keep the display awake.
#define WAKE_AWAKE_MS      6000u // display on this long after the latest wake
#define WAKE_COOLDOWN_MS   2000u // no lift wake this soon after the display sleeps
#define WAKE_REST_MS       500u  // rest posture held this long arms a lift
#define WAKE_REST_GAP_MS   300u  // motion shorter than this does not break a rest
#define WAKE_LIFT_MS       2000u // the viewing angle must follow the rest within this time
#define WAKE_HOLD_MS       400u  // and be held this long, steadily
#define WAKE_STEADY_MG     150  // largest per-sample change on any axis that still counts as steady
#define WAKE_UP_Z          (-1) // screen facing up reads negative Z (B01 bench traces)
#define BUTTON_DEBOUNCE_MS 30u
#define NOTE_SECOND_TAP_MS 360u // from stable release to the next raw press
#define BUTTON_LONG_MS     2000u // deliberate hold, used by the power key

typedef enum {
    WAKE_NONE,
    WAKE_BOOT,
    WAKE_BUTTON,
    WAKE_LIFT,
    WAKE_SERIAL,
    WAKE_REASONS
} wake_reason_t;

typedef struct {
    bool on;              // display should be on
    wake_reason_t reason; // of the latest wake
    uint32_t until;       // display sleeps at this time
    uint32_t count[WAKE_REASONS];
    bool cooling;
    uint32_t cooldown_until;
    int prev[3];
    bool have_prev, have_rest, in_view, armed;
    uint32_t rest_start, rest_last, view_start;
} wake_t;

void wake_init(wake_t *w, uint32_t now); // display on for boot
void wake_request(wake_t *w, uint32_t now, wake_reason_t why);
void wake_accel(wake_t *w, uint32_t now, int x_mg, int y_mg, int z_mg);
void wake_update(wake_t *w, uint32_t now); // applies the sleep timeout

enum { BUTTON_NONE, BUTTON_PRESS, BUTTON_LONG };
typedef struct {
    bool raw, down, long_sent;
    uint32_t changed, down_at;
} button_t;

// A button already held at init (the power key that just turned the badge on) gives no events until
// it is released.
void button_init(button_t *b, uint32_t now, bool pressed);
// Feed the raw level (true = pressed) every few ms. Returns BUTTON_PRESS once per debounced press
// and BUTTON_LONG once when held BUTTON_LONG_MS.
int button_feed(button_t *b, uint32_t now, bool pressed);

enum { TAP_NONE, TAP_SINGLE, TAP_DOUBLE };
typedef struct {
    bool first_down, released;
    uint32_t released_at, generation, issued_at;
} taps_t;

// Uses debounced edges. Cancel the sequence when the prompt or wearer changes.
int note_taps(taps_t *taps, const button_t *button, int edge, uint32_t now,
              bool enabled, uint32_t generation, uint32_t issued_at);
