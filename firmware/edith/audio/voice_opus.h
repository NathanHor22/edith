#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// One 16 kHz, mono PCM16 question. Includes Ogg headers and encoder drain.
enum { EDITH_OPUS_CAPACITY = 52000 };

typedef bool (*edith_opus_continue_fn)(void *context);

// The caller owns both buffers. Return zero on cancellation or failure.
// Only the returned prefix is valid. The original PCM is never modified.
size_t edith_voice_opus(const uint8_t *pcm, size_t pcm_bytes, uint32_t serial,
                        uint8_t *out, size_t capacity,
                        edith_opus_continue_fn keep_going, void *context);
