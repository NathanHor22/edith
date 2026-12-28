#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { OUTBOX_CAP = 21 };
typedef struct {
    char peer[33], encounter[33];
    uint32_t version;
    uint8_t share;
} approval_t;

// Enrolled badges only. All calls run on the badge loop, never the BLE host.
bool outbox_open(char owner[33], const uint8_t key[32], const uint8_t seed[16]);
bool outbox_healthy(void);
unsigned outbox_count(void);
const approval_t *outbox_get(unsigned index);
bool outbox_append(const char owner[33], const approval_t *item);
bool outbox_clear(void);
