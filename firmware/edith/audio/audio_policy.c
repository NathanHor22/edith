#include "audio_policy.h"
#include <string.h>

enum {
    ONSET_FRAMES = 3,
    MIN_VOICE_FRAMES = 6,
    WAIT_FRAMES = 200,
    IMMEDIATE_RMS = 900,
    FLOOR_MIN_RMS = 55,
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

static uint32_t power_of(level_t level)
{
    return (uint32_t)(level.variance / (EDITH_AUDIO_FRAME * EDITH_AUDIO_FRAME));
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

void edith_audio_policy_settle(edith_audio_policy_t *policy, const int16_t *stereo)
{
    if (policy->elapsed || policy->startup >= EDITH_AUDIO_SETTLE_FRAMES) return;
    // Stable frames start at slot zero. Cache startup at the tail of the
    // same ring so it expires naturally and never biases the noise estimate.
    unsigned slot = EDITH_AUDIO_PREROLL - EDITH_AUDIO_SETTLE_FRAMES + policy->startup++;
    memcpy(policy->preroll[slot], stereo, sizeof policy->preroll[slot]);
}

// Estimate each background separately, only from frames after the recording
// indicator. The third lowest of up to 20 samples tolerates two short dropouts.
static uint32_t noise_power(const uint32_t *history, unsigned n)
{
    if (n < ONSET_FRAMES) return IMMEDIATE_RMS * IMMEDIATE_RMS / 4;
    uint32_t a = UINT32_MAX, b = UINT32_MAX, c = UINT32_MAX;
    for (unsigned i = 0; i < n; ++i) {
        uint32_t p = history[i];
        if (p < a) { c = b; b = a; a = p; }
        else if (p < b) { c = b; b = p; }
        else if (p < c) c = p;
    }
    return c > FLOOR_MIN_RMS * FLOOR_MIN_RMS ? c : FLOOR_MIN_RMS * FLOOR_MIN_RMS;
}

static void detect_onset(edith_audio_policy_t *policy, const int16_t *stereo,
                         const level_t levels[2])
{
    unsigned prior = policy->elapsed - 1, slot = prior % EDITH_AUDIO_PREROLL;
    unsigned n = prior < EDITH_AUDIO_PREROLL ? prior : EDITH_AUDIO_PREROLL;
    memcpy(policy->preroll[slot], stereo, sizeof(policy->preroll[slot]));
    for (unsigned i = 0; i < 2; ++i) {
        // Freeze each estimate during a candidate so it cannot learn the onset.
        if (policy->onset[i] == 0)
            policy->floor_power[i] = noise_power(policy->history[i], n);
        uint32_t p = power_of(levels[i]);
        policy->history[i][slot] = p;
        if (p < SOFT_VOICE_RMS * SOFT_VOICE_RMS || p < 4ULL * policy->floor_power[i]) {
            policy->onset[i] = 0;
            policy->onset_energy[i] = 0;
            policy->onset_clips[i] = 0;
        } else {
            ++policy->onset[i];
            policy->onset_energy[i] += p;
            policy->onset_clips[i] += levels[i].clips;
        }
    }
    bool first = policy->onset[0] == ONSET_FRAMES, second = policy->onset[1] == ONSET_FRAMES;
    if (!first && !second) return;
    bool clean0 = first && policy->onset_clips[0] < CLIP_SAMPLES;
    bool clean1 = second && policy->onset_clips[1] < CLIP_SAMPLES;
    // Compare signal/background ratios without division. Lock for the whole WAV.
    bool clearer = policy->onset_energy[1] * policy->floor_power[0] >
                   policy->onset_energy[0] * policy->floor_power[1];
    policy->channel = first != second ? second : clean0 != clean1 ? clean1 : clearer;
    // Hysteresis: onset at 2x background RMS, release at 4/3x.
    uint64_t release = 16ULL * policy->floor_power[policy->channel] / 9;
    if (n < 2 * ONSET_FRAMES - 1) release = 240 * 240; // no measured baseline at immediate start
    policy->release_power = release > SOFT_RELEASE_RMS * SOFT_RELEASE_RMS ?
                            release : SOFT_RELEASE_RMS * SOFT_RELEASE_RMS;
    policy->active = true;
    // Only genuine onset on a settled channel can release this prefix.
    // Skip everything up to and including the last saturated startup frame.
    if (policy->startup == EDITH_AUDIO_SETTLE_FRAMES && policy->elapsed < EDITH_AUDIO_PREROLL) {
        unsigned start = EDITH_AUDIO_PREROLL - EDITH_AUDIO_SETTLE_FRAMES;
        if (start < policy->elapsed) start = policy->elapsed;
        for (unsigned i = start; i < EDITH_AUDIO_PREROLL; ++i)
            if (measure(policy->preroll[i], policy->channel).clips) start = i + 1;
        for (unsigned i = start; i < EDITH_AUDIO_PREROLL; ++i)
            append(policy, policy->preroll[i]);
        policy->lead_frames = policy->written;
    }
    unsigned count = policy->elapsed < EDITH_AUDIO_PREROLL ? policy->elapsed : EDITH_AUDIO_PREROLL;
    for (unsigned i = policy->elapsed - count; i < policy->elapsed; ++i) {
        const int16_t *frame = policy->preroll[i % EDITH_AUDIO_PREROLL];
        level_t level = measure(frame, policy->channel);
        if (i >= policy->elapsed - ONSET_FRAMES)
            policy->voiced += power_of(level) >= policy->release_power;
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
        uint32_t power = power_of(levels[i]);
        if (power > policy->max_power[i]) policy->max_power[i] = power;
    }
    if (!policy->active) {
        detect_onset(policy, stereo, levels);
        policy->done = !policy->active && policy->elapsed >= WAIT_FRAMES;
    } else {
        level_t level = levels[policy->channel];
        bool voice = power_of(level) >= policy->release_power;
        policy->voiced += voice;
        policy->silence = voice ? 0 : policy->silence + 1;
        policy->clipping |= level.clips >= CLIP_SAMPLES;
        append(policy, stereo);
        // A pause ends capture. Quiet frames can still contain a final word.
        policy->done = policy->silence >= EDITH_AUDIO_END_SILENCE;
    }
    policy->done |= policy->startup + policy->elapsed >= EDITH_AUDIO_MAX_FRAMES;
    return policy->done;
}

edith_audio_result_t edith_audio_policy_finish(const edith_audio_policy_t *policy)
{
    edith_audio_result_t result = {
        .weak = policy->voiced < MIN_VOICE_FRAMES,
        .clipping = policy->clipping,
        .time_limit = policy->startup + policy->elapsed >= EDITH_AUDIO_MAX_FRAMES,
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
    result.lead_frames = policy->lead_frames;
    return result;
}
