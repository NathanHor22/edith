#pragma once

#include "../question/question_policy.h"
#include "../radio/meet_flow.h"

typedef enum { CUE_NONE, CUE_START, CUE_EXCHANGE, CUE_QUESTION, CUE_CHARGED, CUE_BENCH } cue_t;
// Five milliseconds per frame at 16 kHz. The NS4150B needs a typical
// 120 ms from enable. Allow margin on every cold start, then drain TX.
enum { CUE_FRAME = 80, CUE_WARMUP = 40, CUE_DRAIN = 4 };

cue_t cue_transition(edith_question_view_t before, edith_question_view_t after,
                     meet_state_t last, meet_state_t current);
// Total playback length, including silent amplifier startup and DMA drain.
unsigned cue_frames(cue_t cue);
void cue_render(cue_t cue, unsigned frame, int16_t stereo[CUE_FRAME * 2]);
