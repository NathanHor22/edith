#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

// While recovering, even a live room's OPEN heartbeat is only a poll.
// New operations are denied unless explicitly required for this one clip.
static inline const char *qa_recovery_operation(const char *op) {
    if (!strncmp(op, "OPEN ", 5)) return "POLL";
    if (!strcmp(op, "POLL") || !strncmp(op, "RESUME ", 7) || !strncmp(op, "GET ", 4) ||
        !strncmp(op, "ACK ", 4) || !strncmp(op, "EXPIRE ", 7)) return op;
    return NULL;
}

// Main-loop only. One challenge and one encrypted exchange per connection.
void qa_close(void);
bool qa_draining(void);
bool qa_tick(const char *address, const char *owner, uint64_t expires_ms,
             const uint8_t request_key[32], const uint8_t response_key[32], bool recovering);
