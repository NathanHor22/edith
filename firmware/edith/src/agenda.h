#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { AGENDA_LIMIT = 24 };
typedef struct {
    uint32_t start, end;
    char time[6], title[21], room[14];
    bool warned, started, moved;
} session_t;

// Main loop only. A signed-in badge accepts one complete schedule at a time.
bool agenda_receive(const char *row, uint32_t now);
void agenda_clear(void);
void agenda_managed(bool running);
void agenda_disconnect(void);
bool agenda_online(void);
const session_t *agenda_scroll(uint32_t now, int direction);
const session_t *agenda_view(uint32_t now, bool free, bool tap, bool *wake);
bool agenda_started(const session_t *item, uint32_t now);
bool agenda_next(const session_t *item);
bool agenda_has_next(const session_t *item);
bool agenda_available(uint32_t now);
