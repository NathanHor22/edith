#pragma once
#include <stdbool.h>
#include <stdint.h>

// Display wake policy and wake button debounce. Portable C: no ESP-IDF calls, host tested.
// Times are wrapping uint32 milliseconds. Acceleration is in mg, Z normal to the screen.
//
// One wake per rest-to-view gesture. The timeout never blocks a fresh pickup.
#define WAKE_AWAKE_MS      6000u // boot, notifications and glances
#define WAKE_MANUAL_MS    12000u // deliberate interaction
#define WAKE_REST_MS        350u
#define WAKE_LIFT_MS       2000u
#define WAKE_HOLD_MS        200u // also allows the rotation hold to complete
#define WAKE_PUT_AWAY_MS   1200u // settled back where the glance began
#define WAKE_STEADY_MG      150  // maximum excursion from the start of a hold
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
    WAKE_POWER,
    WAKE_ALERT,
    WAKE_REASONS
} wake_reason_t;

typedef enum { REST_NONE, REST_HANG, REST_DESK, REST_DOWN, REST_TILTED } rest_t;

typedef struct {
    rest_t rest, origin, returning;
    uint32_t last, rest_start, left, view_start, impulse_start;
    int anchor[3], hang_x, hang_y, rest_up, tilted_up;
    bool in_view, crossed;
    unsigned impulse;
} pickup_t;

typedef struct {
    bool on;              // display should be on
    wake_reason_t reason; // of the latest wake
    uint32_t until;       // display sleeps at this time
    uint32_t count[WAKE_REASONS];
    pickup_t pickup;
} wake_t;

void wake_init(wake_t *w, uint32_t now); // display on for boot
void wake_request(wake_t *w, uint32_t now, wake_reason_t why);
void wake_accel(wake_t *w, uint32_t now, int x_mg, int y_mg, int z_mg);
void wake_update(wake_t *w, uint32_t now); // applies the sleep timeout
void wake_sleep(wake_t *w); // manual off cancels a pickup already in progress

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

// Wake immediately on press, blank on short release, shut down only on a hold.
typedef struct {
    button_t key;
    bool blank_on_release;
} power_key_t;
bool wake_power_key(wake_t *w, power_key_t *power, uint32_t now, bool pressed,
                    bool visible, bool required);

enum { TAP_NONE, TAP_SINGLE, TAP_DOUBLE };
typedef struct {
    bool first_down, released;
    uint32_t released_at, generation, issued_at;
} taps_t;

// Uses debounced edges. Cancel the sequence when the prompt or wearer changes.
int note_taps(taps_t *taps, const button_t *button, int edge, uint32_t now,
              bool enabled, uint32_t generation, uint32_t issued_at);
