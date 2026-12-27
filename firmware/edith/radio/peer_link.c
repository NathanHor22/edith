#include "peer_link.h"
#include <string.h>

void edl_clear(edl_t *link) {
    volatile uint8_t *bytes = (volatile uint8_t *)link;
    for (size_t i = 0; i < sizeof *link; ++i) bytes[i] = 0;
}

static bool decode(const char *text, uint8_t *bytes, size_t length) {
    for (size_t i = 0; i < length * 2; ++i) {
        char c = text[i];
        unsigned n;
        if (c >= '0' && c <= '9') n = c - '0';
        else if (c >= 'a' && c <= 'f') n = c - 'a' + 10;
        else return false;
        bytes[i / 2] = (uint8_t)((bytes[i / 2] << 4) | n);
    }
    return true;
}

bool edl_arm(edl_t *link, char role, const char *ticket, uint32_t now) {
    edl_clear(link);
    if ((role != 'C' && role != 'P') || strlen(ticket) != EDL_SIZE ||
        strspn(ticket + 16, "0123456789") < 6) return false;
    for (unsigned i = 16; i < 22; ++i) link->passkey = link->passkey * 10 + ticket[i] - '0';
    if (!decode(ticket, link->alias, sizeof link->alias) ||
        !decode(ticket + 22, (uint8_t *)link->proof, sizeof link->proof)) {
        edl_clear(link);
        return false;
    }
    link->role = role == 'C' ? EDL_CENTRAL : EDL_PERIPHERAL;
    link->armed_ms = now;
    return true;
}

void edl_expire(edl_t *link, uint32_t now) {
    // A tick can carry the loop timestamp just before the USB command completed.
    if (link->role && !link->started && (int32_t)(now - link->armed_ms) >= EDL_ARM_MS) edl_clear(link);
}

edl_role_t edl_begin(edl_t *link, uint32_t now) {
    edl_expire(link, now);
    if (!link->role || link->started) return EDL_NONE;
    link->started = true;
    return link->role;
}

bool edl_secure(edl_t *link, bool encrypted, bool authenticated, unsigned key_size) {
    if (!link->started || link->secure || !encrypted || !authenticated || key_size != 16) {
        edl_clear(link);
        return false;
    }
    link->secure = true;
    link->passkey = 0;
    return true;
}

// Ordered write / read / write fits the default 23-byte ATT MTU. Consume
// outgoing proofs only on successful GATT completion, never on enqueue.
const uint8_t *edl_out(const edl_t *link) {
    if (!link->secure || link->next >= 3 ||
        ((link->role == EDL_PERIPHERAL) != (link->next == 1))) return NULL;
    return link->proof[link->next];
}

bool edl_sent(edl_t *link) {
    if (!edl_out(link)) return false;
    ++link->next;
    return true;
}

bool edl_receive(edl_t *link, const uint8_t *bytes, size_t length) {
    if (link->secure && link->next < 3 && !edl_out(link) && bytes && length == EDL_PROOF) {
        volatile unsigned different = 0;
        for (unsigned i = 0; i < EDL_PROOF; ++i) different |= bytes[i] ^ link->proof[link->next][i];
        if (!different) {
            ++link->next;
            return true;
        }
    }
    edl_clear(link);
    return false;
}

bool edl_done(const edl_t *link) {
    return link->secure && link->next == 3;
}
