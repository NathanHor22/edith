#pragma once
#include <stdint.h>
#include "charge.h"
#include <stdbool.h>

// Passive voltage and charger observation only. Never change BAT_EN or charger inputs.
void power_init(void);
// True only on the first confirmed full charge of this connection.
bool power_tick(uint32_t now, bool lit);
charge_indicator_t power_indicator(uint32_t now);
void power_interval(void);
bool power_arm(void);
void power_report(void);
// Read the last completed sample. No extra ADC conversion or wake request.
void power_snapshot(uint32_t now, int *millivolts, int *charging);
uint32_t power_view_ms(void);
uint32_t power_host_absent_ms(uint32_t now);
bool power_scaling(void);
