#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "meet_flow.h"

// Called from the badge loop. Discovery is deliberately short and user initiated.
void radio_find(uint32_t now, bool memory);
bool radio_coexist(void);
bool radio_near(uint32_t now);
void radio_hold(uint32_t now, bool active);
void radio_tick(uint32_t now, bool plus, bool minus);
meet_view_t radio_meeting(void);
bool radio_active(void);
bool radio_clear_idle(void);
bool radio_arm(char role, const char *ticket, uint32_t now, bool meeting, bool (*save)(void));
bool radio_verified(void);
