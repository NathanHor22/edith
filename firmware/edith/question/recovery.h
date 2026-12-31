#pragma once

#include <stdbool.h>
#include <stdint.h>

// One wireless question. Only the ciphertext goes on removable media.
// The badge's authenticated NVS record is the sole publication point.
typedef struct {
    uint32_t bytes, remaining_ms;
    char owner[33], session[25], id[33], hash[65];
    uint8_t key[32], iv[12], tag[16];
} recovery_t;

// Optional one-use profile, sealed together with the original reference.
// No network data goes on the removable card.
typedef struct {
    uint32_t remaining_ms;
    uint8_t ssid[32], password[64];
    char seed[33];
    uint8_t channel; // optional scan hint in the former trailing padding
    uint8_t reserved[2]; // keep the serialized representation free of implicit padding
} recovery_wifi_t;
_Static_assert(sizeof(recovery_wifi_t) == 136, "preserve the 0.45 checkpoint size");

bool recovery_open(char owner[33], const uint8_t secret[32], const uint8_t seed[16]);
bool recovery_healthy(void);
const recovery_t *recovery_pending(void);
bool recovery_commit(const recovery_t *record, const recovery_wifi_t *wifi);
bool recovery_claim_wifi(recovery_wifi_t *out);
bool recovery_forget(void);

// Separate authenticated NVS entries reference encrypted SD files. Mutations
// are serialised by the capture lock. No network credentials are retained.
enum { NOTE_CAPACITY = 8 };
unsigned notes_count(void);
const recovery_t *notes_first(void);
#ifndef ESP_PLATFORM
// Host tests create pre-upgrade receipts to exercise the recovery path.
bool notes_commit(const recovery_t *record);
#endif

bool notes_ack(const char *owner, const char *id, const char *hash);

// Blocking card operations. Call on the question worker without the UI lock.
// Commit a staged write only if the same capture is still eligible.
bool recovery_stage(recovery_t *record, const uint8_t *audio);
uint8_t *recovery_read(const recovery_t *record);
void recovery_remove(const recovery_t *record);
