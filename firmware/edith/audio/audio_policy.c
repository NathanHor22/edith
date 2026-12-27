#include "audio_policy.h"
#include <string.h>

enum {
    ONSET_FRAMES = 3,
    MIN_VOICE_FRAMES = 6,
    WAIT_FRAMES = 200,
    VOICE_RMS = 320,
    RELEASE_RMS = 240,
    QUIET_ROOM_RMS = 55,
    QUIET_ROOM_FRAMES = 3,
    SOFT_VOICE_RMS = 160,
    SOFT_RELEASE_RMS = 110,
    CLIP_LEVEL = 32700,
    CLIP_SAMPLES = 4,
};

typedef struct {
    uint64_t variance;
    unsigned clips;
} level_t;

static level_t measure(const int16_t *stereo, unsigned channel)
{
    int64_t sum = 0;
    uint64_t squares = 0;
    unsigned clips = 0;
    for (unsigned i = 0; i < EDITH_AUDIO_FRAME; ++i) {
        int32_t sample = stereo[i * 2 + channel];
        sum += sample;
        squares += (uint64_t)(sample * sample);
        clips += sample <= -CLIP_LEVEL || sample >= CLIP_LEVEL;
    }
    /* Remove DC from the energy estimate. Keep the variance scaled by N squared. */
    return (level_t){squares * EDITH_AUDIO_FRAME - (uint64_t)(sum * sum), clips};
}

static bool voiced(level_t level, uint64_t rms)
{
    uint64_t threshold = rms * EDITH_AUDIO_FRAME;
    return level.variance >= threshold * threshold;
}

static void put_le(uint8_t *out, uint32_t value, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; ++i) {
        out[i] = (uint8_t)value;
        value >>= 8;
    }
}

static void append(edith_audio_policy_t *policy, const int16_t *stereo)
{
    uint8_t *out = policy->wav + EDITH_AUDIO_WAV_HEADER + policy->written * EDITH_AUDIO_FRAME * 2;
    for (unsigned i = 0; i < EDITH_AUDIO_FRAME; ++i) {
        put_le(out + i * 2, (uint16_t)stereo[i * 2 + policy->channel], 2);
    }
    ++policy->written;
}

void edith_audio_policy_init(edith_audio_policy_t *policy, uint8_t *wav)
{
    memset(policy, 0, sizeof(*policy));
    memset(wav, 0, EDITH_AUDIO_WAV_HEADER);
    policy->wav = wav;
}

static void detect_onset(edith_audio_policy_t *policy, const int16_t *stereo,
                         level_t left, level_t right)
{
    // Only use the softer threshold after both inputs have been quiet together.
    // Never open the microphone before consent to estimate the noise level.
    if (!voiced(left, QUIET_ROOM_RMS) && !voiced(right, QUIET_ROOM_RMS)) {
        if (++policy->quiet_frames >= QUIET_ROOM_FRAMES) policy->quiet_room = true;
    } else {
        policy->quiet_frames = 0;
    }
    unsigned onset_rms = policy->quiet_room ? SOFT_VOICE_RMS : VOICE_RMS;
    unsigned slot = (policy->elapsed - 1) % EDITH_AUDIO_PREROLL;
    memcpy(policy->preroll[slot], stereo, sizeof(policy->preroll[slot]));
    if (!voiced(left, onset_rms) && !voiced(right, onset_rms)) {
        policy->onset = 0;
        memset(policy->onset_energy, 0, sizeof(policy->onset_energy));
        memset(policy->onset_clips, 0, sizeof(policy->onset_clips));
        return;
    }
    policy->onset_energy[0] += left.variance;
    policy->onset_energy[1] += right.variance;
    policy->onset_clips[0] += left.clips;
    policy->onset_clips[1] += right.clips;
    if (++policy->onset < ONSET_FRAMES) {
        return;
    }

    /* Prefer a clean channel if its onset reaches the voice threshold. */
    bool usable[2];
    uint64_t threshold = onset_rms * EDITH_AUDIO_FRAME;
    for (unsigned i = 0; i < 2; ++i) {
        usable[i] = policy->onset_clips[i] < CLIP_SAMPLES &&
                    policy->onset_energy[i] >= ONSET_FRAMES * threshold * threshold;
    }
    policy->channel = usable[0] != usable[1] ? (unsigned)usable[1] :
                      (unsigned)(policy->onset_energy[1] > policy->onset_energy[0]);
    policy->active = true;
    unsigned count = policy->elapsed < EDITH_AUDIO_PREROLL ? policy->elapsed : EDITH_AUDIO_PREROLL;
    for (unsigned i = policy->elapsed - count; i < policy->elapsed; ++i) {
        const int16_t *frame = policy->preroll[i % EDITH_AUDIO_PREROLL];
        level_t level = measure(frame, policy->channel);
        policy->voiced += voiced(level, policy->quiet_room ? SOFT_RELEASE_RMS : RELEASE_RMS);
        policy->clipping |= level.clips >= CLIP_SAMPLES;
        append(policy, frame);
    }
}

bool edith_audio_policy_push(edith_audio_policy_t *policy, const int16_t *stereo)
{
    if (policy->done) {
        return true;
    }
    ++policy->elapsed;
    level_t levels[2] = {measure(stereo, 0), measure(stereo, 1)};
    for (unsigned i = 0; i < 2; ++i) {
        uint32_t power = (uint32_t)(levels[i].variance / (EDITH_AUDIO_FRAME * EDITH_AUDIO_FRAME));
        if (power > policy->max_power[i]) policy->max_power[i] = power;
    }
    if (!policy->active) {
        detect_onset(policy, stereo, levels[0], levels[1]);
        policy->done = !policy->active && policy->elapsed >= WAIT_FRAMES;
    } else {
        level_t level = levels[policy->channel];
        bool voice = voiced(level, policy->quiet_room ? SOFT_RELEASE_RMS : RELEASE_RMS);
        policy->voiced += voice;
        policy->silence = voice ? 0 : policy->silence + 1;
        policy->clipping |= level.clips >= CLIP_SAMPLES;
        append(policy, stereo);
        if (policy->silence >= EDITH_AUDIO_END_SILENCE) {
            policy->written -= EDITH_AUDIO_END_SILENCE - EDITH_AUDIO_KEEP_SILENCE;
            policy->done = true;
        }
    }
    policy->done |= policy->elapsed >= EDITH_AUDIO_MAX_FRAMES;
    return policy->done;
}

edith_audio_result_t edith_audio_policy_finish(const edith_audio_policy_t *policy)
{
    edith_audio_result_t result = {
        .weak = policy->voiced < MIN_VOICE_FRAMES,
        .clipping = policy->clipping,
        .time_limit = policy->elapsed >= EDITH_AUDIO_MAX_FRAMES,
    };
    if (result.weak) {
        return result;
    }
    uint8_t *out = policy->wav;
    uint32_t pcm_bytes = policy->written * EDITH_AUDIO_FRAME * 2;
    memcpy(out, "RIFF", 4);
    put_le(out + 4, pcm_bytes + 36, 4);
    memcpy(out + 8, "WAVEfmt ", 8);
    put_le(out + 16, 16, 4);
    put_le(out + 20, 1, 2);
    put_le(out + 22, 1, 2);
    put_le(out + 24, EDITH_AUDIO_RATE, 4);
    put_le(out + 28, EDITH_AUDIO_RATE * 2, 4);
    put_le(out + 32, 2, 2);
    put_le(out + 34, 16, 2);
    memcpy(out + 36, "data", 4);
    put_le(out + 40, pcm_bytes, 4);
    result.wav_bytes = EDITH_AUDIO_WAV_HEADER + pcm_bytes;
    return result;
}
