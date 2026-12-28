#pragma once
#include <stdbool.h>
#include <stdint.h>

void update_init(bool healthy);
void update_tick(bool healthy);
bool update_locked(void);
#ifdef EDITH_UPDATES
bool update_command(const char *line);
bool update_arm(const char *args, const uint8_t request[32], const uint8_t response[32],
                const char *address);
void update_abort(void);
#endif
