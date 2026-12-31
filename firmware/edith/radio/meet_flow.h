#pragma once
#include <stdbool.h>
#include <stdint.h>

// Keep the wire and desk state numbers stable for supervised practice trials.
typedef enum {
    MEET_IDLE, MEET_COMPARE, MEET_WAIT, MEET_LINKED, MEET_CANCELLING,
    MEET_CANCELLED, MEET_UNDONE, MEET_FINISHED, MEET_LOST, MEET_SAVED, MEET_PENDING
} meet_state_t;

typedef struct {
    meet_state_t state;
    uint16_t code;
    uint8_t seconds;
    bool durable, memory;
} meet_view_t;

typedef struct {
    meet_view_t view;
    uint32_t since;
    uint8_t local, peer;
    bool (*persist)(void);
} meet_flow_t;

void meet_start(meet_flow_t *m, uint32_t now, uint16_t code);
void meet_step(meet_flow_t *m, uint32_t now, uint8_t peer, bool live, bool plus, bool minus);
bool meet_terminal(const meet_flow_t *m);
bool meet_vote_valid(uint8_t previous, uint8_t next, uint8_t local);
