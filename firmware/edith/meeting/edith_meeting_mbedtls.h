#ifndef EDITH_MEETING_MBEDTLS_H
#define EDITH_MEETING_MBEDTLS_H

#include "edith_meeting.h"

/* ctx points to the 32-byte binary receipt key held by trusted provisioning. */
bool edm_mbedtls_hmac(void *ctx, const uint8_t *message, size_t length,
                      uint8_t mac[EDM_MAC_LEN]);

#endif
