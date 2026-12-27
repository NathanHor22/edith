#ifndef EDITH_VENUE_USB_CONFIG_H
#define EDITH_VENUE_USB_CONFIG_H

#include "venue_protocol.h"

enum {
    VENUE_USB_LINE_MAX = 220,
    VENUE_USB_PAYLOAD_MAX = VENUE_CA_MAX + VENUE_HOST_MAX + VENUE_ID_MAX * 2 +
                            VENUE_TOKEN_MAX + 32 + 63 + 7,
    VENUE_USB_STAGE_MS = 30000
};

typedef enum {
    VENUE_USB_SESSION,
    VENUE_USB_DEVICE,
    VENUE_USB_HOST,
    VENUE_USB_SSID,
    VENUE_USB_PASS,
    VENUE_USB_TOKEN,
    VENUE_USB_CA,
    VENUE_USB_FIELDS
} venue_usb_field_t;

typedef enum {
    VENUE_USB_OTHER,
    VENUE_USB_ERROR,
    VENUE_USB_BEGIN,
    VENUE_USB_DATA,
    VENUE_USB_COMMIT,
    VENUE_USB_CLEAR,
} venue_usb_result_t;

typedef struct {
    char bytes[VENUE_USB_PAYLOAD_MAX];
    uint16_t fields[VENUE_USB_FIELDS];
    uint16_t port;
    uint64_t expires_ms;
} venue_usb_active_t;

typedef struct {
    char bytes[VENUE_USB_PAYLOAD_MAX];
    uint32_t tx;
    uint16_t port;
    uint16_t total, received;
    uint16_t ttl;
    uint64_t epoch, expires_ms;
} venue_usb_stage_t;

typedef struct {
    venue_usb_active_t active;
    venue_usb_stage_t stage;
} venue_usb_state_t;

typedef bool (*venue_usb_clock_fn)(uint64_t epoch_seconds);
bool venue_usb_expire(venue_usb_state_t *state, uint64_t now_ms);
venue_usb_result_t venue_usb_receive(venue_usb_state_t *state, const char *line, size_t length,
                                     uint64_t now_ms, bool in_flight, venue_usb_clock_fn clock);
#endif
