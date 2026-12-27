#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// Private USB ticket. Only the alias is public. Authentication traffic stays
// inside one fresh, authenticated LE Secure Connections link.
enum { EDL_SIZE = 118, EDL_ARM_MS = 20000, EDL_PROOF = 16 };
typedef enum { EDL_NONE, EDL_CENTRAL, EDL_PERIPHERAL } edl_role_t;
typedef struct {
    edl_role_t role;
    uint32_t armed_ms, passkey;
    uint8_t alias[8], proof[3][EDL_PROOF];
    unsigned next;
    bool started, secure;
} edl_t;

void edl_clear(edl_t *link);
bool edl_arm(edl_t *link, char role, const char *ticket, uint32_t now);
void edl_expire(edl_t *link, uint32_t now);
edl_role_t edl_begin(edl_t *link, uint32_t now);
bool edl_secure(edl_t *link, bool encrypted, bool authenticated, unsigned key_size);
const uint8_t *edl_out(const edl_t *link);
bool edl_sent(edl_t *link);
bool edl_receive(edl_t *link, const uint8_t *bytes, size_t length);
bool edl_done(const edl_t *link);
