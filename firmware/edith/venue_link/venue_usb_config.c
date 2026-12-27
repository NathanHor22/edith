#include "venue_usb_config.h"

#include <string.h>

typedef struct {
    const char *text;
    size_t length;
} word_t;

static size_t split_words(const char *line, size_t length, word_t words[7]) {
    size_t count = 0, at = 0;
    while (at < length) {
        size_t start = at;
        if (count == 7 || line[at] == ' ') return 0;
        while (at < length && line[at] != ' ') {
            if (line[at] < '!' || line[at] > '~') return 0;
            at++;
        }
        words[count++] = (word_t){line + start, at - start};
        if (at < length && ++at == length) return 0;
    }
    return count;
}

static bool is_word(word_t word, const char *expected) {
    return strlen(expected) == word.length && memcmp(word.text, expected, word.length) == 0;
}

static int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

static bool number(word_t word, unsigned base, uint64_t maximum, uint64_t *value) {
    *value = 0;
    for (size_t i = 0; i < word.length; i++) {
        int digit = hex_digit(word.text[i]);
        if (digit < 0 || (unsigned)digit >= base || *value > (maximum - (unsigned)digit) / base)
            return false;
        *value = *value * base + (unsigned)digit;
    }
    return word.length > 0;
}

static bool validate_text(const char *text, size_t min, size_t max) {
    const size_t length = strlen(text);
    if (length < min || length > max) return false;
    for (size_t i = 0; i < length; i++)
        if (text[i] < ' ' || text[i] > '~') return false;
    return true;
}

static bool ca_valid(const char *ca) {
    static const char header[] = "-----BEGIN CERTIFICATE-----\n";
    static const char footer[] = "\n-----END CERTIFICATE-----\n";
    const size_t len = strlen(ca);
    if (len > VENUE_CA_MAX || len <= sizeof(header) + sizeof(footer) ||
        memcmp(ca, header, sizeof(header) - 1) != 0 ||
        memcmp(ca + len - (sizeof(footer) - 1), footer, sizeof(footer) - 1) != 0) return false;
    for (const char *p = ca + sizeof(header) - 1; p < ca + len - (sizeof(footer) - 1); p++)
        if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') ||
              (*p >= '0' && *p <= '9') || *p == '+' || *p == '/' || *p == '=' || *p == '\n'))
            return false;
    return true;
}

static bool fields_valid(const venue_usb_stage_t *stage, uint16_t offsets[VENUE_USB_FIELDS]) {
    size_t at = 0;
    for (size_t i = 0; i < VENUE_USB_FIELDS; i++) {
        if (at >= stage->total) return false;
        const char *end = memchr(stage->bytes + at, '\0', stage->total - at);
        if (!end) return false;
        offsets[i] = (uint16_t)at;
        at = (size_t)(end - stage->bytes) + 1;
    }
    return at == stage->total &&
           venue_id_valid(stage->bytes + offsets[VENUE_USB_SESSION]) &&
           venue_id_valid(stage->bytes + offsets[VENUE_USB_DEVICE]) &&
           venue_host_valid(stage->bytes + offsets[VENUE_USB_HOST]) &&
           validate_text(stage->bytes + offsets[VENUE_USB_SSID], 1, 32) &&
           validate_text(stage->bytes + offsets[VENUE_USB_PASS], 8, 63) &&
           validate_text(stage->bytes + offsets[VENUE_USB_TOKEN], 24, VENUE_TOKEN_MAX) &&
           venue_token_valid(stage->bytes + offsets[VENUE_USB_TOKEN]) &&
           ca_valid(stage->bytes + offsets[VENUE_USB_CA]);
}

bool venue_usb_expire(venue_usb_state_t *state, uint64_t now_ms) {
    if (state->stage.expires_ms && now_ms >= state->stage.expires_ms)
        venue_erase(&state->stage, sizeof(state->stage));
    if (state->active.expires_ms && now_ms >= state->active.expires_ms) {
        venue_erase(&state->active, sizeof(state->active));
        return true;
    }
    return false;
}

static bool begin(venue_usb_stage_t *stage, const word_t words[7], uint64_t tx, uint64_t now) {
    uint64_t total, port, epoch, ttl;
    if (!number(words[3], 10, VENUE_USB_PAYLOAD_MAX, &total) || total < VENUE_USB_FIELDS ||
        !number(words[4], 10, 65535, &port) || !port ||
        !number(words[5], 10, UINT64_C(4102444800), &epoch) || epoch < UINT64_C(1704067200) ||
        !number(words[6], 10, 600, &ttl) || !ttl) return false;
    venue_erase(stage, sizeof(*stage));
    stage->tx = (uint32_t)tx;
    stage->total = (uint16_t)total;
    stage->port = (uint16_t)port;
    stage->epoch = epoch;
    stage->ttl = (uint16_t)ttl;
    stage->expires_ms = now + VENUE_USB_STAGE_MS;
    return true;
}

static bool append(venue_usb_stage_t *stage, const word_t words[7]) {
    uint64_t offset;
    const size_t length = words[4].length;
    if (!number(words[3], 10, VENUE_USB_PAYLOAD_MAX, &offset) || offset != stage->received ||
        !length || (length & 1) || length / 2 > (size_t)(stage->total - stage->received))
        return false;
    for (size_t i = 0; i < length; i += 2) {
        const int hi = hex_digit(words[4].text[i]);
        const int lo = hex_digit(words[4].text[i + 1]);
        if (hi < 0 || lo < 0) return false;
        stage->bytes[stage->received++] = (char)(hi * 16 + lo);
    }
    return true;
}

venue_usb_result_t venue_usb_receive(venue_usb_state_t *state, const char *line, size_t length,
                                     uint64_t now_ms, bool in_flight, venue_usb_clock_fn clock) {
    if (!line || !length || line[0] != 'V' || (length > 1 && line[1] != ' '))
        return VENUE_USB_OTHER;
    venue_usb_expire(state, now_ms);
    word_t words[7];
    const size_t count = length <= VENUE_USB_LINE_MAX ? split_words(line, length, words) : 0;
    venue_usb_stage_t *stage = &state->stage;
    if (count == 2 && is_word(words[1], "CLEAR")) {
        venue_erase(state, sizeof(*state));
        return VENUE_USB_CLEAR;
    }

    uint64_t tx;
    if (in_flight || count < 3 || words[2].length != 8 || !number(words[2], 16, UINT32_MAX, &tx))
        goto error;
    if (count == 7 && is_word(words[1], "BEGIN")) {
        if (begin(stage, words, tx, now_ms)) return VENUE_USB_BEGIN;
        goto error;
    }
    if (!stage->expires_ms || stage->tx != tx) goto error;
    if (count == 5 && is_word(words[1], "DATA")) {
        if (append(stage, words)) return VENUE_USB_DATA;
        goto error;
    }
    if (count == 3 && is_word(words[1], "COMMIT") && stage->received == stage->total) {
        uint16_t offsets[VENUE_USB_FIELDS];
        const uint64_t elapsed = (now_ms - (stage->expires_ms - VENUE_USB_STAGE_MS)) / 1000;
        if (fields_valid(stage, offsets) && clock && clock(stage->epoch + elapsed)) {
            venue_erase(&state->active, sizeof(state->active));
            memcpy(state->active.bytes, stage->bytes, stage->total);
            memcpy(state->active.fields, offsets, sizeof(offsets));
            state->active.port = stage->port;
            state->active.expires_ms = now_ms + (uint64_t)stage->ttl * 1000;
            venue_erase(stage, sizeof(*stage));
            return VENUE_USB_COMMIT;
        }
    }
error:
    venue_erase(stage, sizeof(*stage));
    return VENUE_USB_ERROR;
}
