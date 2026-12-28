#include "voice_opus.h"
#include "audio_policy.h"
#include "opus.h"
#include <stdlib.h>
#include <string.h>

// RFC 7845. Mono, 20 ms, 20 kbit/s CBR. Every packet fits one Ogg segment.
enum { FRAME = 320, PACKET = 50, PER_PAGE = 50, OGG_HEADER = 27, CLOCK_RATIO = 3 };
_Static_assert(EDITH_AUDIO_RATE * CLOCK_RATIO == 48000 && (int)EDITH_AUDIO_FRAME == FRAME,
               "Opus granule clock requires 16 kHz input in 20 ms frames");

static void little(uint8_t *p, uint32_t value)
{
    for (unsigned i = 0; i < 4; i++) p[i] = (uint8_t)(value >> (8 * i));
}

static void page(uint8_t *p, unsigned flags, uint32_t serial, uint32_t seq,
                 uint32_t granule, unsigned segments, unsigned bytes)
{
    memset(p, 0, OGG_HEADER);
    memcpy(p, "OggS", 4);
    p[5] = (uint8_t)flags;
    little(p + 6, granule); // high 32 bits are always zero for a short question
    little(p + 14, serial);
    little(p + 18, seq);
    p[26] = (uint8_t)segments;
    memset(p + OGG_HEADER, (int)bytes, segments);
    uint32_t crc = 0;
    for (size_t i = 0; i < OGG_HEADER + segments * (1 + bytes); ++i) {
        crc ^= (uint32_t)p[i] << 24;
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc << 1) ^ (crc & 0x80000000u ? 0x04c11db7u : 0);
    }
    little(p + 22, crc);
}

static void wipe(void *ptr, size_t size)
{
    volatile uint8_t *p = ptr;
    while (size--) *p++ = 0;
}

size_t edith_voice_opus(const uint8_t *pcm, size_t pcm_bytes, uint32_t serial,
                        uint8_t *out, size_t capacity,
                        edith_opus_continue_fn keep_going, void *context)
{
    if (!pcm || !out || !pcm_bytes || pcm_bytes % 2 ||
        pcm_bytes > EDITH_AUDIO_WAV_CAPACITY - EDITH_AUDIO_WAV_HEADER) return 0;
    int size = opus_encoder_get_size(1);
    if (size <= 0) return 0;
    OpusEncoder *enc = malloc((size_t)size);
    if (!enc) return 0;

    size_t result = 0;
    opus_int16 frame[FRAME];
    opus_int32 delay;
    if (opus_encoder_init(enc, EDITH_AUDIO_RATE, 1, OPUS_APPLICATION_VOIP) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_SET_BITRATE(20000)) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_SET_VBR(0)) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_SET_COMPLEXITY(3)) != OPUS_OK ||
        opus_encoder_ctl(enc, OPUS_GET_LOOKAHEAD(&delay)) != OPUS_OK ||
        delay < 0 || delay > FRAME) goto done;

    // Opus delays the input. Supply enough zeros to emit the tail, then trim
    // only the padding with the final granule. Both positions use 48 kHz.
    const uint32_t samples = (uint32_t)(pcm_bytes / 2);
    const uint32_t end = (samples + (uint32_t)delay) * CLOCK_RATIO;
    const unsigned count = (samples + (unsigned)delay + FRAME - 1) / FRAME;
    const unsigned pages = (count + PER_PAGE - 1) / PER_PAGE;
    uint8_t head[19] = {'O','p','u','s','H','e','a','d', 1, 1};
    static const uint8_t tags[21] = "OpusTags\x05\0\0\0" "Edith";
    const size_t preamble = 2 * (OGG_HEADER + 1) + sizeof head + sizeof tags;
    if (preamble + pages * OGG_HEADER + count * (PACKET + 1) > capacity) goto done;
    little(head + 10, (uint32_t)delay * CLOCK_RATIO);
    little(head + 12, EDITH_AUDIO_RATE);
    memcpy(out + OGG_HEADER + 1, head, sizeof head);
    page(out, 2, serial, 0, 0, 1, sizeof head);
    uint8_t *p = out + OGG_HEADER + 1 + sizeof head;
    memcpy(p + OGG_HEADER + 1, tags, sizeof tags);
    page(p, 0, serial, 1, 0, 1, sizeof tags);
    p = out + preamble;

    unsigned sent = 0;
    for (unsigned i = 0; i < pages; ++i) {
        const unsigned n = count - sent > PER_PAGE ? PER_PAGE : count - sent;
        uint8_t *packet = p + OGG_HEADER + n;
        for (unsigned j = 0; j < n; ++j, ++sent) {
            if (keep_going && !keep_going(context)) goto done;
            size_t offset = sent * sizeof frame;
            size_t have = offset < pcm_bytes ? pcm_bytes - offset : 0;
            if (have < sizeof frame) memset(frame, 0, sizeof frame);
            if (have) memcpy(frame, pcm + offset, have < sizeof frame ? have : sizeof frame);
            if (opus_encode(enc, frame, FRAME, packet, PACKET) != PACKET) goto done;
            packet += PACKET;
        }
        bool last = sent == count;
        page(p, last ? 4 : 0, serial, i + 2, last ? end : sent * FRAME * CLOCK_RATIO, n, PACKET);
        p = packet;
    }
    result = (size_t)(p - out);
done:
    wipe(frame, sizeof frame);
    wipe(enc, (size_t)size);
    free(enc);
    return result;
}
