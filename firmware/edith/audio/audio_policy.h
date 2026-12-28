#ifndef EDITH_AUDIO_POLICY_H
#define EDITH_AUDIO_POLICY_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    EDITH_AUDIO_RATE = 16000,
    EDITH_AUDIO_FRAME = 320,
    EDITH_AUDIO_MAX_FRAMES = 1000,
    EDITH_AUDIO_WAV_HEADER = 44,
    EDITH_AUDIO_WAV_CAPACITY = EDITH_AUDIO_WAV_HEADER + EDITH_AUDIO_MAX_FRAMES * EDITH_AUDIO_FRAME * 2,
    EDITH_AUDIO_PREROLL = 20,  /* keep 400 ms around onset */
    EDITH_AUDIO_SETTLE_FRAMES = 5,
    EDITH_AUDIO_END_SILENCE = 60,
};

typedef struct {
    size_t wav_bytes;
    uint64_t first_frame_ms; /* first complete I2S frame, on the badge clock */
    unsigned lead_frames;
    bool weak;
    bool clipping;
    bool time_limit;
} edith_audio_result_t;

/* Internal workspace. Feed one 20 ms frame of interleaved stereo PCM at a time. */
typedef struct {
    uint8_t *wav;
    int16_t preroll[EDITH_AUDIO_PREROLL][EDITH_AUDIO_FRAME * 2];
    uint64_t onset_energy[2];
    uint32_t max_power[2], history[2][EDITH_AUDIO_PREROLL], floor_power[2];
    uint64_t release_power;
    unsigned onset_clips[2], onset[2];
    unsigned startup, lead_frames, elapsed, written, voiced, silence, channel;
    bool active, clipping, done;
} edith_audio_policy_t;

void edith_audio_policy_init(edith_audio_policy_t *policy, uint8_t *wav);
/* Pass the first frames after I2S starts here. They can only provide lead-in. */
void edith_audio_policy_settle(edith_audio_policy_t *policy, const int16_t *stereo);
bool edith_audio_policy_push(edith_audio_policy_t *policy, const int16_t *stereo);
edith_audio_result_t edith_audio_policy_finish(const edith_audio_policy_t *policy);

#endif
