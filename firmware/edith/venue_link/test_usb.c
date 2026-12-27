#include "venue_usb_config.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static const char payload[] =
    "session_1\0device_1\0venue.local\0Pilot wifi\0dummy-passphrase\0"
    "synthetic_voice_token_0001\0"
    "-----BEGIN CERTIFICATE-----\n"
    "U3ludGhldGljIGZpeHR1cmU=\n"
    "-----END CERTIFICATE-----\n";

static venue_usb_state_t state;
static uint64_t set_epoch;
static bool allow_clock = true;

static bool set_clock(uint64_t epoch) {
    set_epoch = epoch;
    return allow_clock;
}

static venue_usb_result_t receive(const char *line, uint64_t now, bool busy) {
    return venue_usb_receive(&state, line, strlen(line), now, busy, set_clock);
}

static void begin(uint64_t now, size_t total) {
    char line[96];
    snprintf(line, sizeof(line), "V BEGIN 0000abcd %zu 443 1760000000 5", total);
    assert(receive(line, now, false) == VENUE_USB_BEGIN);
}

static void data(const char *bytes, size_t total, uint64_t now) {
    const char hex[] = "0123456789abcdef";
    for (size_t at = 0; at < total;) {
        char line[221];
        const int prefix = snprintf(line, sizeof(line), "V DATA 0000abcd %zu ", at);
        size_t count = total - at;
        if (count > 88) count = 88;
        for (size_t i = 0; i < count; i++) {
            const unsigned char value = (unsigned char)bytes[at + i];
            line[prefix + i * 2] = hex[value >> 4];
            line[prefix + i * 2 + 1] = hex[value & 15];
        }
        line[prefix + count * 2] = 0;
        assert(receive(line, now, false) == VENUE_USB_DATA);
        assert(!state.active.expires_ms || strcmp(state.active.bytes, "session_1") == 0);
        at += count;
    }
}

int main(void) {
    assert(receive("Q STATUS", 100, false) == VENUE_USB_OTHER);
    begin(100, sizeof(payload));
    assert(receive("V DATA 0000abcd 1 00", 101, false) == VENUE_USB_ERROR);
    assert(!state.stage.expires_ms && !state.active.expires_ms && !set_epoch);

    begin(110, sizeof(payload));
    data(payload, sizeof(payload) - 1, 120);
    assert(receive("V COMMIT 0000abcd", 121, false) == VENUE_USB_ERROR);
    assert(!state.active.expires_ms && !set_epoch);

    begin(200, sizeof(payload));
    data(payload, sizeof(payload), 300);
    assert(receive("V COMMIT 0000abcd", 1280, false) == VENUE_USB_COMMIT);
    assert(state.active.port == 443 && state.active.expires_ms == 6280 && set_epoch == 1760000001);
    assert(strcmp(state.active.bytes + state.active.fields[VENUE_USB_SSID], "Pilot wifi") == 0);
    assert(strcmp(state.active.bytes + state.active.fields[VENUE_USB_SESSION], "session_1") == 0);
    assert(!state.stage.expires_ms && state.stage.bytes[0] == 0);

    begin(1300, sizeof(payload));
    assert(receive("V DATA 0000abce 0 00", 1301, false) == VENUE_USB_ERROR);
    assert(state.active.expires_ms == 6280);
    assert(receive("V BEGIN 0000abcd 40 443 1760000000 5", 1310, true) == VENUE_USB_ERROR);
    assert(state.active.expires_ms == 6280);
    assert(!venue_usb_expire(&state, 6279));
    assert(venue_usb_expire(&state, 6280) && !state.active.expires_ms);
    for (size_t i = 0; i < sizeof(state.active.bytes); i++) assert(state.active.bytes[i] == 0);

    begin(6500, sizeof(payload));
    data(payload, sizeof(payload), 6501);
    assert(receive("V COMMIT 0000abcd", 36500, false) == VENUE_USB_ERROR);
    assert(!state.active.expires_ms);

    begin(40000, sizeof(payload));
    data(payload, sizeof(payload), 40001);
    allow_clock = false;
    assert(receive("V COMMIT 0000abcd", 40002, false) == VENUE_USB_ERROR);
    assert(!state.active.expires_ms);
    allow_clock = true;

    begin(41000, sizeof(payload));
    data(payload, sizeof(payload), 41001);
    assert(receive("V COMMIT 0000abcd", 41002, false) == VENUE_USB_COMMIT);
    assert(receive("V CLEAR", 41003, true) == VENUE_USB_CLEAR);
    assert(!state.active.expires_ms && !state.stage.expires_ms);

    char overlong[VENUE_USB_LINE_MAX + 2];
    memset(overlong, 'x', sizeof(overlong));
    memcpy(overlong, "V ", 2);
    assert(venue_usb_receive(&state, overlong, sizeof(overlong), 41004, false, set_clock) == VENUE_USB_ERROR);
    puts("USB provisioning transaction, rejection, expiry, and zeroization tests passed.");
}
