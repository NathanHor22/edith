#pragma once
#include "stage_policy.h"
#include "podium.h"
#include "conversation.h"
extern memory_t memory;
extern podium_t podium;
#include "driver/i2c_master.h"
extern stage_policy_t stage;
bool stage_prepare(const char *cmd);
void stage_close(void);
bool stage_io(int peer, uint64_t now);
void stage_drawn(i2c_master_bus_handle_t bus, bool visible);
