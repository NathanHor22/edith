#ifndef EDITH_QUESTION_POLICY_H
#define EDITH_QUESTION_POLICY_H

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    EDITH_QUESTION_IDLE, EDITH_QUESTION_ARMED, EDITH_QUESTION_SHOW_RECORDING,
    EDITH_QUESTION_RECORDING, EDITH_QUESTION_WEAK, EDITH_QUESTION_WAITING,
    EDITH_QUESTION_SAVED, EDITH_QUESTION_CANCELLED, EDITH_QUESTION_ERROR,
    EDITH_QUESTION_SENDING, EDITH_QUESTION_PREPARING, EDITH_QUESTION_EXPIRED,
} edith_question_state_t;

typedef struct {
    edith_question_state_t state;
    uint32_t generation;
    unsigned seconds_left;
    bool live, wireless, backed, note, local;
    bool full, shortcuts, agenda;
} edith_question_view_t;

typedef struct {
    edith_question_state_t state;
    uint32_t generation;
    uint64_t armed_at, armed_until, recording_at, recording_until;
    bool plus_raw, minus_raw, plus_down, minus_down, finish_requested;
    bool live, send_requested, wireless, note_only, ask_pending, ask_blocked;
    uint64_t control_until, upload_until, prompt_at;
    uint64_t plus_changed, minus_changed;
} question_policy_t;

void question_policy_tick(question_policy_t *policy, uint64_t now);
bool question_policy_arm(question_policy_t *policy, uint64_t now);
void question_policy_note(question_policy_t *policy, uint64_t now, bool full);
bool question_policy_note_tap(question_policy_t *policy);
bool question_policy_ask(question_policy_t *policy);
bool question_policy_can_start(const question_policy_t *policy);
void question_policy_note_done(question_policy_t *policy, uint64_t now, edith_question_state_t state);
bool question_policy_live(question_policy_t *policy, uint64_t now);
bool question_policy_open(question_policy_t *policy, uint64_t now, uint64_t deadline, uint64_t finish);
bool question_policy_resume(question_policy_t *policy, uint64_t now, uint64_t finish);
void question_policy_notice(question_policy_t *policy, uint64_t now, bool saved);
void question_policy_disarm(question_policy_t *policy);
void question_policy_buttons(question_policy_t *policy, uint64_t now, bool plus, bool minus);
void question_policy_visible(question_policy_t *policy, uint64_t now, uint32_t generation);
void question_policy_finish(question_policy_t *policy, uint64_t now,
                            uint32_t generation, edith_question_state_t state);
void question_policy_saved(question_policy_t *policy);
bool question_policy_send(question_policy_t *policy);
void question_policy_complete(question_policy_t *policy, uint64_t now, bool delivered);
void question_policy_unheard(question_policy_t *policy, uint64_t now);
edith_question_view_t question_policy_view(question_policy_t *policy, uint64_t now);

#endif
