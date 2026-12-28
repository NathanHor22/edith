#include "audio_policy.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint8_t wav[EDITH_AUDIO_WAV_CAPACITY + 1];
static edith_audio_policy_t policy;
static int16_t stereo[EDITH_AUDIO_FRAME * 2];

static void make_frame(int16_t left, int16_t right)
{
    for (unsigned i = 0; i < EDITH_AUDIO_FRAME; ++i) {
        stereo[i * 2] = i % 16 < 8 ? left : (int16_t)-left;
        stereo[i * 2 + 1] = i % 16 < 8 ? right : (int16_t)-right;
    }
}

static bool feed(int16_t left, int16_t right, unsigned frames)
{
    make_frame(left, right);
    bool done = false;
    for (unsigned i = 0; i < frames; ++i) {
        assert(!done);
        done = edith_audio_policy_push(&policy, stereo);
    }
    return done;
}

static uint32_t read_le(unsigned offset)
{
    return (uint32_t)wav[offset] | ((uint32_t)wav[offset + 1] << 8) |
           ((uint32_t)wav[offset + 2] << 16) | ((uint32_t)wav[offset + 3] << 24);
}

static void startup(int clipped)
{
    edith_audio_policy_init(&policy, wav);
    for (int i = 0; i < EDITH_AUDIO_SETTLE_FRAMES; ++i) {
        make_frame(32767, i == clipped ? 32767 : (int16_t)(1300 + i));
        edith_audio_policy_settle(&policy, stereo);
    }
    assert(!policy.active && !policy.written && !policy.elapsed && !policy.voiced);
    assert(!policy.max_power[0] && !policy.max_power[1]);
}

static void test_startup(void)
{
    startup(-1);
    assert(feed(0, 0, 200));
    assert(!policy.active && edith_audio_policy_finish(&policy).weak);
    startup(-1);
    assert(!feed(0, 1500, 5));
    assert(edith_audio_policy_finish(&policy).weak); // lead-in does not count as speech

    // Vary onset across every ring boundary, with saturation in either mic.
    for (int clipped = -1; clipped < EDITH_AUDIO_SETTLE_FRAMES; ++clipped) {
        for (unsigned wait = 0; wait <= EDITH_AUDIO_PREROLL + 1; ++wait) {
            startup(clipped);
            assert(!feed(0, 0, wait));
            assert(!feed(0, 1500, 6));
            edith_audio_result_t result = edith_audio_policy_finish(&policy);
            unsigned lead = EDITH_AUDIO_SETTLE_FRAMES - (unsigned)(clipped + 1);
            unsigned free_slots = wait + 3 < EDITH_AUDIO_PREROLL ? EDITH_AUDIO_PREROLL - wait - 3 : 0;
            if (lead > free_slots) lead = free_slots;
            unsigned quiet = wait < EDITH_AUDIO_PREROLL - 3 ? wait : EDITH_AUDIO_PREROLL - 3;
            assert(!result.weak && !result.clipping && policy.channel == 1);
            assert(result.lead_frames == lead && policy.voiced == 6);
            assert(result.wav_bytes == 44 + (lead + quiet + 6) * 640);
            for (unsigned i = 0; i < lead; ++i)
                assert((read_le(44 + i * 640) & 0xffff) == 1300 + EDITH_AUDIO_SETTLE_FRAMES - lead + i);
            assert((read_le(44 + (lead + quiet) * 640) & 0xffff) == 1500);
        }
    }
    startup(-1);
    wav[EDITH_AUDIO_WAV_CAPACITY] = 0xab;
    assert(feed(0, 1500, EDITH_AUDIO_MAX_FRAMES - EDITH_AUDIO_SETTLE_FRAMES));
    edith_audio_result_t result = edith_audio_policy_finish(&policy);
    assert(result.time_limit && result.wav_bytes == EDITH_AUDIO_WAV_CAPACITY);
    assert(wav[EDITH_AUDIO_WAV_CAPACITY] == 0xab);
}

int main(void)
{
    test_startup();
    edith_audio_policy_init(&policy, wav);
    for (unsigned i = 0; i < EDITH_AUDIO_FRAME * 2; ++i) {
        stereo[i] = 5000;
    }
    for (unsigned i = 0; i < 200; ++i) {
        assert(edith_audio_policy_push(&policy, stereo) == (i == 199));
    }
    edith_audio_result_t result = edith_audio_policy_finish(&policy);
    assert(result.weak && !result.wav_bytes && !result.clipping);
    assert(policy.max_power[0] == 0 && policy.max_power[1] == 0);

    edith_audio_policy_init(&policy, wav);
    assert(!feed(100, 80, 30));
    assert(!feed(400, 1900, 12));
    assert(!feed(0, 0, EDITH_AUDIO_END_SILENCE - 1));
    assert(feed(0, 0, 1));
    result = edith_audio_policy_finish(&policy);
    assert(!result.weak && !result.clipping && !result.time_limit);
    assert(policy.max_power[0] == 400 * 400 && policy.max_power[1] == 1900 * 1900);
    unsigned lead = EDITH_AUDIO_PREROLL - 3;
    assert(result.wav_bytes == EDITH_AUDIO_WAV_HEADER +
           (lead + 12 + EDITH_AUDIO_END_SILENCE) * EDITH_AUDIO_FRAME * 2);
    assert(memcmp(wav, "RIFF", 4) == 0 && memcmp(wav + 8, "WAVEfmt ", 8) == 0);
    assert(memcmp(wav + 36, "data", 4) == 0);
    assert(read_le(4) == result.wav_bytes - 8 && read_le(16) == 16);
    assert(read_le(20) == 0x00010001 && read_le(24) == 16000 && read_le(28) == 32000);
    assert(read_le(32) == 0x00100002 && read_le(40) == result.wav_bytes - EDITH_AUDIO_WAV_HEADER);
    unsigned onset = EDITH_AUDIO_WAV_HEADER + lead * EDITH_AUDIO_FRAME * 2;
    assert((read_le(onset) & 0xffff) == 1900);
    assert((read_le(onset + 16) & 0xffff) == (uint16_t)-1900);

    edith_audio_policy_init(&policy, wav);
    assert(!feed(32767, 1500, 8));
    assert(feed(0, 0, EDITH_AUDIO_END_SILENCE));
    result = edith_audio_policy_finish(&policy);
    assert(policy.channel == 1 && result.wav_bytes && !result.clipping);
    assert(policy.max_power[0] == 32767u * 32767u && policy.max_power[1] == 1500 * 1500);

    edith_audio_policy_init(&policy, wav);
    assert(!feed(32767, 40, 8));
    assert(feed(0, 0, EDITH_AUDIO_END_SILENCE));
    result = edith_audio_policy_finish(&policy);
    assert(policy.channel == 0 && result.wav_bytes && result.clipping);

    edith_audio_policy_init(&policy, wav);
    assert(!feed(1200, 10, 4));
    assert(feed(0, 0, EDITH_AUDIO_END_SILENCE));
    result = edith_audio_policy_finish(&policy);
    assert(result.weak && !result.wav_bytes);

    // A 900 ms pause between phrases must not truncate the question.
    edith_audio_policy_init(&policy, wav);
    assert(!feed(20, 15, 8));
    assert(!feed(95, 75, 6));
    assert(!feed(200, 115, 8));
    assert(policy.active && policy.release_power == 110 * 110);
    assert(!feed(20, 15, 45));
    assert(!feed(260, 90, 9));
    assert(feed(0, 0, EDITH_AUDIO_END_SILENCE));
    result = edith_audio_policy_finish(&policy);
    assert(!result.weak && policy.voiced == 17);
    assert((read_le(44 + 8 * 640) & 0xffff) == 95); // quiet leading syllable
    assert((read_le(44 + (8 + 6 + 8 + 45) * 640) & 0xffff) == 260);

    // A 400 ms word after a 460 ms gap can stay below the release threshold.
    // Preserve every sample through the stop without counting it as loud speech.
    edith_audio_policy_init(&policy, wav);
    assert(!feed(20, 15, 8));
    assert(!feed(2100, 850, 12));
    assert(!feed(0, 0, 23));
    assert(!feed(95, 45, 20));
    assert(feed(0, 0, EDITH_AUDIO_END_SILENCE - 43));
    result = edith_audio_policy_finish(&policy);
    assert(!result.weak && policy.voiced == 12);
    assert(read_le(40) == (8 + 12 + EDITH_AUDIO_END_SILENCE) * 640);
    assert((read_le(44 + (8 + 12 + 23) * 640) & 0xffff) == 95);
    assert((read_le(44 + (8 + 12 + 23 + 19) * 640) & 0xffff) == 95);

    // Unchanging noise is not speech. New questions start with fresh floors.
    edith_audio_policy_init(&policy, wav);
    assert(feed(210, 10, 200));
    assert(policy.floor_power[0] == 210 * 210 && edith_audio_policy_finish(&policy).weak);
    edith_audio_policy_init(&policy, wav);
    assert(!feed(0, 0, 10));
    assert(feed(95, 115, 190));
    assert(edith_audio_policy_finish(&policy).weak);

    // Previously the left channel alone triggered an upload after 60 ms.
    edith_audio_policy_init(&policy, wav);
    assert(feed(480, 90, 200));
    assert(edith_audio_policy_finish(&policy).weak && !policy.active);

    // A soft phrase can start on the quiet input even with a noisy neighbour.
    edith_audio_policy_init(&policy, wav);
    assert(!feed(470, 30, 25));
    assert(!feed(475, 205, 10));
    assert(policy.channel == 1 && policy.active);
    assert(feed(475, 30, EDITH_AUDIO_END_SILENCE));
    assert(!edith_audio_policy_finish(&policy).weak && policy.voiced == 10);

    // Both pass. The quieter channel has better contrast. Keep it even if
    // the other mic gets louder mid-phrase, and stop over steady background.
    edith_audio_policy_init(&policy, wav);
    assert(!feed(420, 200, 22));
    assert(!feed(1100, 900, 9));
    assert(policy.active && policy.channel == 1);
    assert(!feed(3900, 650, 6));
    assert(feed(4000, 265, EDITH_AUDIO_END_SILENCE));
    assert((read_le(44 + (lead + 9) * 640) & 0xffff) == 650);
    assert(!edith_audio_policy_finish(&policy).weak && policy.voiced == 15);

    // Alternating one-frame clicks must not combine into an onset.
    edith_audio_policy_init(&policy, wav);
    assert(!feed(40, 45, 10));
    for (unsigned i = 0; i < 10; ++i) {
        assert(!feed(1200, 45, 1));
        assert(!feed(40, 900, 1));
    }
    assert(!policy.active && edith_audio_policy_finish(&policy).weak);

    edith_audio_policy_init(&policy, wav);
    wav[EDITH_AUDIO_WAV_CAPACITY] = 0xab;
    assert(feed(1600, 100, EDITH_AUDIO_MAX_FRAMES));
    assert(feed(1600, 100, 1));
    result = edith_audio_policy_finish(&policy);
    assert(result.time_limit && result.wav_bytes == EDITH_AUDIO_WAV_CAPACITY);
    assert(wav[EDITH_AUDIO_WAV_CAPACITY] == 0xab);
    puts("Audio policy tests passed");
    return 0;
}
