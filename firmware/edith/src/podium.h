#pragma once
#include <stdint.h>
#include <stdbool.h>

typedef enum { POD_NONE, POD_SOON, POD_UP, POD_TIMER } podium_mode_t;
typedef struct {
    podium_mode_t mode;
    uint32_t target, version, flash_until;
    int bucket;
    bool released, shown;
} podium_t;

void podium_message(podium_t *p, const char *cmd, uint32_t now);
int podium_seconds(const podium_t *p, uint32_t now);
bool podium_alert(podium_t *p, uint32_t now);
bool podium_active(const podium_t *p, uint32_t now, bool qa);
const char *podium_button(podium_t *p, bool released, bool plus, bool minus, bool qa);
