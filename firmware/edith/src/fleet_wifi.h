#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "recovery.h"

void fleet_init(const uint8_t key[32], const uint8_t boot[16]);
void fleet_clear(void);
void fleet_resume_pending(void);
void fleet_snapshot(recovery_wifi_t *out);
void fleet_pause(void);
void fleet_tick(uint32_t now, bool busy, uint32_t assignment_ms);
bool fleet_command(const char *line, bool empty);
