#pragma once
#include <stdbool.h>
#include <stdint.h>

// A volatile two-person confirmation. No contact or durable receipt is issued.
typedef enum {
    MEET_IDLE, MEET_COMPARE, MEET_WAIT, MEET_LINKED, MEET_CANCELLING,
    MEET_CANCELLED, MEET_UNDONE, MEET_FINISHED, MEET_LOST
} meet_state_t;

typedef struct {
    meet_state_t state;
    uint16_t code;
    uint8_t seconds;
} meet_view_t;

typedef struct {
    meet_view_t view;
    uint32_t since;
    uint8_t local, peer;
} meet_flow_t;

void meet_start(meet_flow_t *m, uint32_t now, uint16_t code);
void meet_step(meet_flow_t *m, uint32_t now, uint8_t peer, bool live, bool plus, bool minus);
bool meet_terminal(const meet_flow_t *m);
