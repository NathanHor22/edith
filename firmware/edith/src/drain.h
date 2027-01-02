#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint32_t id, ms, lit;
    int mv, charging;
    char kind;  // A armed, S sample, U host reconnected, C charging, T time limit
} drain_row_t;

typedef struct {
    uint32_t id, last;
    int last_mv, last_status;
} drain_t;

// Feed one-second power samples while the host is absent. A reconnect ends
// this run and may only carry the previous battery-side voltage forward.
bool drain_step(drain_t *run, drain_row_t *row, uint32_t ms, uint32_t lit,
                int mv, int charging, bool reconnected);
bool drain_file(const char *directory, const drain_row_t *row);
