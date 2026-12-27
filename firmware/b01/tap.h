#pragma once
#include <stdint.h>

// Portable single-tap counter. No floats, heap or platform calls, so the RAM test and IDF share it.
// Input: raw accelerometer counts at 4096 counts/g (QMI8658 at +-8 g), Z normal to the screen.
// Time: wrapping uint32 microseconds; only differences are used.
//
// An impact is the bench rule: rapid change of at least 0.22 g (tapcheck.py, normal sensitivity).
// An impact counts as a tap only if the badge was upright and still beforehand, the impact stands
// alone and the badge settles back to the same posture. Starting values; tune on hardware.
#define TAP_THRESHOLD     901u    // 0.22 g rapid change, in counts
#define TAP_GAP_US        18000u  // a longer gap between samples restarts the history
#define TAP_REFRACTORY_US 380000u // ringing and bounces after an impact count once
#define TAP_HOLD_US       450000u // settle time after tap_init
#define TAP_UPRIGHT_Z     2048    // |Z| under 0.5 g: screen within 30 degrees of vertical
#define TAP_STILL         410     // every axis within 0.1 g of its ~70 ms average
#define TAP_STEADY_US     300000u // upright and still this long before an impact
#define TAP_ONSET_US      45000u  // a ready badge stays armed this long after it first moves
#define TAP_RING_US       80000u  // a further sharp change after this is a second hit
#define TAP_CONFIRM_US    300000u // earliest confirmation; a second hit before then rejects it
#define TAP_QUIET_US      50000u  // still this long at confirmation
#define TAP_DEADLINE_US   500000u // rejected if not settled by then
#define TAP_RETURN        614     // settled within 0.15 g per axis of the pre-impact average

enum { TAP_HOLD_UPRIGHT, TAP_HOLD_STILL, TAP_READY, TAP_CHECKING }; // state
// reject: why the impact in this sample's feed was not counted (0 = none)
enum { TAP_NOT_UPRIGHT = 1, TAP_NOT_STILL, TAP_NOT_ALONE, TAP_NOT_SETTLED, TAP_SAMPLE_GAP };

typedef struct {
    int16_t v[3][3];    // last three samples, v[0] newest
    int32_t avg[3];     // moving average x32 (time constant 32 samples)
    int32_t ref[3];     // average just before the impact being checked
    uint32_t t;         // time of v[0]
    uint32_t mark;      // init or last impact time
    uint32_t block;     // impacts blocked until mark + block; 0 once elapsed
    uint32_t steady;    // last time the badge was not upright and still
    uint32_t onset;     // first motion of a ready badge, while grace is set
    uint32_t thr2;      // threshold squared; tap_init sets TAP_THRESHOLD^2, override to tune
    uint32_t strength2; // rapid change squared of the last sample, for telemetry
    uint32_t count;     // accepted taps
    uint32_t impacts;   // impacts by the bench rule alone, accepted or not
    uint32_t rejects;
    uint8_t n, state, reject, grace;
} tap_t;

void tap_init(tap_t *d, uint32_t now_us);
// Returns 1 when this sample confirms a new tap (d->count already incremented).
int tap_feed(tap_t *d, uint32_t now_us, int16_t x, int16_t y, int16_t z);
