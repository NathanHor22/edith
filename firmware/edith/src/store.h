#pragma once
#include <stdbool.h>
#include "drain.h"

bool store_drain(drain_row_t row);

// B03 test store on the microSD card: <card>/EDITH003, journal files J0.BIN and J1.BIN.
// Commands run on their own task, so a slow or missing card never stalls the wake key.
void store_start(void);
// 'j' probes the card and replays the store read-only. 't' creates the store if needed, then
// writes the synthetic receipt once and replays it. Returns false if a command is still running.
bool store_request(char command);

// Serializes short-lived mounts across diagnostics and the question worker.
bool store_card(char operation, bool (*action)(void *), void *context);
