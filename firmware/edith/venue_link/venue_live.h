#ifndef EDITH_VENUE_LIVE_H
#define EDITH_VENUE_LIVE_H

#include "venue_link.h"

#include <stdio.h>

/* Call once on the owning application task before accepting USB input. */
bool venue_live_init(void);
bool venue_live_clear_idle(void);
bool venue_live_ready(const char *session, uint64_t required_ms);

/*
 * Consume a complete trusted USB line without CR/LF. Returns false for other
 * commands. Only status markers can be written to out (which may be NULL).
 * The USB caller must drop overlong frames and scrub its receive buffer.
 */
bool venue_live_usb_line(const char *line, size_t length, FILE *out);

/*
 * Only accepts a matching currently opted-in session after USB COMMIT.
 * The caller lends immutable WAV through completion and owns clip retirement.
 */
bool venue_live_send(const char *session, const char *id, uint64_t started_unix_ms,
                     const uint8_t *wav, size_t len, venue_complete_fn completed, void *context);

#endif
