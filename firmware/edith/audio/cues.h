#pragma once

#include "../question/question_policy.h"
#include "../radio/meet_flow.h"

typedef enum { CUE_NONE, CUE_START, CUE_EXCHANGE, CUE_QUESTION } cue_t;
enum { CUE_FRAME = 80 }; // 5 ms at 16 kHz

cue_t cue_transition(edith_question_view_t before, edith_question_view_t after,
                     meet_state_t last, meet_state_t current);
unsigned cue_frames(cue_t cue);
void cue_render(cue_t cue, unsigned frame, int16_t stereo[CUE_FRAME * 2]);
