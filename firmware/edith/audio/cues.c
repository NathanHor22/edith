#include "cues.h"
#include "audio_policy.h"
#include <math.h>

cue_t cue_transition(edith_question_view_t before, edith_question_view_t after,
                     meet_state_t last, meet_state_t current)
{
    // Confirm one usable capture, not upload progress, retries or a recovered receipt.
    bool finishing = before.state == EDITH_QUESTION_RECORDING ||
                     before.state == EDITH_QUESTION_PREPARING;
    bool accepted = after.state == EDITH_QUESTION_WAITING ||
                    after.state == EDITH_QUESTION_SENDING || after.state == EDITH_QUESTION_SAVED;
    if (finishing && accepted) return CUE_QUESTION;
    if (after.state == EDITH_QUESTION_IDLE && current != last &&
        (current == MEET_SAVED || current == MEET_FINISHED)) return CUE_EXCHANGE;
    return CUE_NONE;
}

static unsigned tone_frames(cue_t cue)
{
    switch (cue) {
        case CUE_START: return 28;
        case CUE_EXCHANGE: return 22;
        case CUE_QUESTION: return 16;
        case CUE_CHARGED: return 36;
        case CUE_BENCH: return 400; // two seconds, explicit USB test only
        default: return 0;
    }
}

unsigned cue_frames(cue_t cue)
{
    unsigned tone = tone_frames(cue);
    return tone ? CUE_WARMUP + tone + CUE_DRAIN : 0;
}

void cue_render(cue_t cue, unsigned frame, int16_t stereo[CUE_FRAME * 2])
{
    // Short nonverbal sweeps. Start and end at zero to avoid a click.
    unsigned frames = tone_frames(cue);
    float start = cue == CUE_START ? 650.0f : cue == CUE_EXCHANGE ? 930.0f : 790.0f;
    float sweep = cue == CUE_START ? 460.0f : cue == CUE_EXCHANGE ? -300.0f : 115.0f;
    float peak = 4200.0f;
    if (cue == CUE_CHARGED) {
        start = 880.0f;
        sweep = 500.0f;
    } else if (cue == CUE_BENCH) {
        start = 1000.0f;
        sweep = 0.0f;
        peak = 26000.0f;
    }
    for (unsigned i = 0; i < CUE_FRAME; ++i) {
        int16_t sample = 0;
        if (frame >= CUE_WARMUP && frame < CUE_WARMUP + frames) {
            unsigned index = (frame - CUE_WARMUP) * CUE_FRAME + i;
            unsigned end = frames * CUE_FRAME - 1;
            float u = (float)index / (float)end;
            float phase = 6.2831853f * (float)index / EDITH_AUDIO_RATE * (start + 0.5f * sweep * u);
            float fade = fminf(1.0f, fminf(u * 10.0f, (1.0f - u) * 3.0f));
            if (cue == CUE_BENCH) fade = fminf(1.0f, fminf(u * 4.0f, (1.0f - u) * 10.0f));
            sample = (int16_t)(peak * fade * sinf(phase));
        }
        stereo[2 * i] = stereo[2 * i + 1] = sample;
    }
}
