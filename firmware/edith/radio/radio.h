#pragma once
#include <stdbool.h>
#include <stdint.h>

// Called from the badge loop. Discovery is deliberately short and user initiated.
void radio_find(uint32_t now);
void radio_tick(uint32_t now);
bool radio_active(void);
bool radio_clear_idle(void);
bool radio_arm(char role, const char *ticket, uint32_t now);
bool radio_verified(void);
