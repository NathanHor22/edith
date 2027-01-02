#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef enum { CHARGE_NONE, CHARGE_ACTIVE, CHARGE_CHECK, CHARGE_FULL } charge_indicator_t;
typedef struct {
    charge_indicator_t indicator;
    uint32_t last, began;
    bool qualified, mixed, announced;
} charge_t;

// One completed STAT window per call. Clear the session on every USB edge.
// Returns true once per uninterrupted host connection, at confirmed completion.
bool charge_sample(charge_t *state, uint32_t now, bool host, int mv, int stat);
int charge_percent(charge_indicator_t indicator, int estimate, int previous);
