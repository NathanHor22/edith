#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// One 16 kHz, mono PCM16 question. Includes Ogg headers and encoder drain.
enum { EDITH_OPUS_CAPACITY = 52000 };

typedef bool (*edith_opus_continue_fn)(void *context);

// Wait for a complete PCM frame up to 'need' bytes, returning exactly need
// or the shorter final length. Zero cancels. Published bytes are immutable.
typedef size_t (*edith_opus_ready_fn)(void *context, size_t need);
size_t edith_voice_opus_stream(const uint8_t *pcm, uint32_t serial, uint8_t *out,
                               size_t capacity, edith_opus_ready_fn ready, void *context);

// The caller owns both buffers. Return zero on cancellation or failure.
// Only the returned prefix is valid. The original PCM is never modified.
size_t edith_voice_opus(const uint8_t *pcm, size_t pcm_bytes, uint32_t serial,
                        uint8_t *out, size_t capacity,
                        edith_opus_continue_fn keep_going, void *context);
