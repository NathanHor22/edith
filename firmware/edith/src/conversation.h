
#pragma once
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    bool ready, paired, shown, listen, saved;
    unsigned key;
    uint64_t lease, pulse, until;
    char event[80];
} memory_t;

void memory_command(memory_t *m, uint64_t now, const char *cmd);
void memory_step(memory_t *m, uint64_t now, bool linked, bool saved, bool stop,
                 const char *peer, const char *encounter);
void memory_drawn(memory_t *m, uint64_t now, bool visible);
void memory_drop(memory_t *m);
