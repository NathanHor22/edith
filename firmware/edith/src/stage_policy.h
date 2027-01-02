#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef enum {
    ST_IDLE, ST_READY, ST_JOIN, ST_WAIT, ST_CALL, ST_LIVE,
    ST_ANON, ST_LIMIT, ST_POST, ST_OK, ST_FAILED, ST_DONE
} stage_mode_t;

#define STAGE_TURN_MS 60000u
#define STAGE_REVIEW_MS 10000u

typedef struct {
    stage_mode_t mode;
    unsigned request, place;
    uint64_t until;
    bool released, visible, live_only, board_only;
    char event[40];
} stage_policy_t;

void stage_command(stage_policy_t *p, uint64_t now, const char *cmd);
void stage_step(stage_policy_t *p, uint64_t now, bool released, bool plus, bool minus);
bool stage_mic(const stage_policy_t *p);
