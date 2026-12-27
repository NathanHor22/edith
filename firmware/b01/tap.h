#pragma once
#include <stdint.h>

// Portable single-tap counter. No floats, heap or platform calls, so the RAM test and IDF share it.
// Input: raw accelerometer counts at 4096 counts/g (QMI8658 at +-8 g).
// Time: wrapping uint32 microseconds; only differences are used.
// Port of the bench detector that counted 3/3 taps on the board (tapcheck.py, normal sensitivity).
#define TAP_THRESHOLD     901u    // 0.22 g rapid change, in counts
#define TAP_GAP_US        18000u  // a longer gap between samples restarts the history
#define TAP_REFRACTORY_US 380000u // ringing and bounces after a tap count once
#define TAP_HOLD_US       450000u // settle time after tap_init

typedef struct {
    int16_t v[3][3]; // last three samples, v[0] newest
    uint32_t t;      // time of v[0]
    uint32_t mark;   // init or last tap time
    uint32_t block;  // taps blocked until mark + block; 0 once elapsed
    uint32_t thr2; // threshold squared; tap_init sets TAP_THRESHOLD^2, override after init to tune
    uint32_t strength2; // rapid change squared of the last sample, for telemetry
    uint32_t count;
    uint8_t n;
} tap_t;

void tap_init(tap_t *d, uint32_t now_us);
// Returns 1 when this sample completes a new tap (d->count already incremented).
int tap_feed(tap_t *d, uint32_t now_us, int16_t x, int16_t y, int16_t z);
