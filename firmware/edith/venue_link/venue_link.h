#ifndef EDITH_VENUE_LINK_H
#define EDITH_VENUE_LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    VENUE_DELIVERED,
    VENUE_RETRY_LATER,
    VENUE_REJECTED,
    VENUE_BAD_RESPONSE,
    VENUE_WIFI_UNAVAILABLE,
} venue_result_t;

typedef struct {
    bool opted_in;
    const char *ssid;
    const char *passphrase;
    const char *hostname;
    uint16_t port;
    const char *ca_pem;
    const char *device_id;
    const char *device_token;
} venue_provision_t;

typedef struct {
    const char *session_id;
    const char *question_id;
    uint64_t started_unix_ms; /* Zero if no trusted venue timestamp is available. */
    const uint8_t *wav;
    size_t wav_size;
} venue_question_t;

typedef void (*venue_complete_fn)(venue_result_t result, void *context);

/*
 * Starts one asynchronous transfer, or returns false if busy, declined, or invalid.
 * Copies metadata and CA PEM on success. The caller lends immutable WAV through
 * completion. Completion runs on the worker after Wi-Fi and private copies are
 * released. Only VENUE_DELIVERED authorizes retiring the local pending clip.
 */
bool venue_link_start(const venue_provision_t *provision, const venue_question_t *question,
                      venue_complete_fn completed, void *context);
void venue_link_cancel(void);

#endif
