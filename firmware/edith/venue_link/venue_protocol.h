#ifndef EDITH_VENUE_PROTOCOL_H
#define EDITH_VENUE_PROTOCOL_H

#include "venue_link.h"

enum {
    VENUE_ID_MAX = 90, VENUE_TOKEN_MAX = 160, VENUE_HOST_MAX = 253,
    VENUE_REPLY_MAX = 512, VENUE_CA_MAX = 4096
};

typedef struct {
    int status; /* Zero means connection or transfer failure. */
    unsigned retry_after_ms;
    char json[VENUE_REPLY_MAX];
    size_t length;
} venue_reply_t;

typedef void (*venue_http_fn)(void *context, const char *path, const char *permit,
                              const char *sha256, const void *body, size_t length,
                              venue_reply_t *reply);
typedef bool (*venue_wait_fn)(void *context, unsigned retry_after_ms);

bool venue_id_valid(const char *value);
bool venue_token_valid(const char *value);
bool venue_host_valid(const char *value);
bool venue_wav_valid(const uint8_t *wav, size_t length);
void venue_erase(void *data, size_t length);
venue_result_t venue_exchange(const venue_question_t *question, const char *sha256,
                             venue_http_fn http, venue_wait_fn wait, void *context);
#endif
