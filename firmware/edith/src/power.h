#pragma once
#include <stdint.h>
#include <stdbool.h>

// Passive voltage and charger observation only. Never change BAT_EN or charger inputs.
void power_init(void);
void power_tick(uint32_t now, bool lit);
void power_interval(void);
void power_report(void);
