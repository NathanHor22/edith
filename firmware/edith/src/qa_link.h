#pragma once
#include <stdbool.h>
#include <stdint.h>

// Main-loop only. One challenge and one encrypted exchange per connection.
void qa_close(void);
bool qa_tick(const char *address, const char *owner, uint64_t expires_ms,
             const uint8_t request_key[32], const uint8_t response_key[32]);
