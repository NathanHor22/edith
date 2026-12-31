#include "qa_link.h"

#ifdef EDITH_ENROLLED
#include "agenda.h"
#include "stage.h"
#include "edith_question.h"
#include "venue_protocol.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "lwip/sockets.h"
#include "mbedtls/gcm.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>

enum { PORT = 39342, FRAME = 192, IV = 12, TAG = 16, CHUNK = 16384 };
static int listener = -1, peer = -1;
static uint64_t next_accept;
static struct {
    uint8_t challenge[16], request[IV + FRAME + TAG];
    bool upgrade, streaming;
    uint64_t opened, until;
    uint8_t *sealed;
    size_t sent, received, size;
} link_state;

static void finish(void) {
    if (link_state.upgrade || link_state.streaming) stage_close();
    if (peer >= 0) close(peer);
    peer = -1;
    free(link_state.sealed);
    venue_erase(&link_state, sizeof link_state);
}

void qa_close(void) {
    finish();
    if (listener >= 0) close(listener);
    listener = -1;
    next_accept = 0;
}

static bool start(const char *address) {
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(PORT),
                                .sin_addr.s_addr = inet_addr(address)};
    listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (listener >= 0 && !fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (struct sockaddr *)&local, sizeof local) && !listen(listener, 1)) return true;
    qa_close();
    return false;
}

bool qa_draining(void) { return link_state.sealed != NULL; }

static bool prepare(const char *owner, uint64_t expires, const uint8_t request_key[32],
                    const uint8_t response_key[32], bool recovering) {
    uint8_t *packet = link_state.request;
    char command[FRAME];
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, request_key, 256);
    if (!rc) rc = mbedtls_gcm_auth_decrypt(&ctx, FRAME, packet, IV, link_state.challenge,
        sizeof link_state.challenge, packet + IV + FRAME, TAG, packet + IV, (uint8_t *)command);
    mbedtls_gcm_free(&ctx);
    if (rc || command[FRAME - 1] || memcmp(command, owner, 32) || command[32] != ' ') return false;
    const char *operation = recovering ? qa_recovery_operation(command + 33) : command + 33;
    if (!operation) return false;
    size_t capacity = edith_question_reply_capacity(operation);
    uint8_t *plain = heap_caps_malloc(capacity, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    link_state.sealed = heap_caps_malloc(4 + capacity + TAG, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    size_t n = 0;
    if (plain && link_state.sealed) {
        if (!recovering && !strncmp(operation, "STAGE ", 6)) {
            edith_question_view_t view = edith_question_view();
            if (!view.backed && view.state == EDITH_QUESTION_IDLE && !edith_question_checking() &&
                stage_prepare(operation)) {
                link_state.upgrade = true;
                memcpy(plain, "READY", 5);
                n = 5;
            }
        } else if (!recovering && !strncmp(operation, "PLAN ", 5)) {
            if (agenda_receive(operation + 5, (uint32_t)link_state.opened)) {
                memcpy(plain, "OK", 2);
                n = 2;
            }
        } else n = edith_question_remote(operation, link_state.opened, expires, plain, capacity);
    }
    venue_erase(command, sizeof command);
    if (!n) {
        free(plain);
        return false;
    }
    uint32_t length = htonl(n + TAG);
    memcpy(link_state.sealed, &length, 4);
    mbedtls_gcm_init(&ctx);
    rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, response_key, 256);
    if (!rc) rc = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, n, link_state.challenge, IV,
        packet, sizeof link_state.request, plain, link_state.sealed + 4, TAG, link_state.sealed + 4 + n);
    mbedtls_gcm_free(&ctx);
    venue_erase(plain, n);
    free(plain);
    link_state.size = 4 + n + TAG;
    link_state.sent = 0;
    return !rc;
}

static bool again(int n) {
    return n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
}

// Never block the UI on a network read or write. No mic or USB calls here.
bool qa_tick(const char *address, const char *owner, uint64_t expires_ms,
             const uint8_t request_key[32], const uint8_t response_key[32], bool recovering) {
    uint64_t now = esp_timer_get_time() / 1000;
    if (!owner || now >= expires_ms) {
        if (listener >= 0) qa_close();
        return false;
    }
    if (link_state.streaming) {
        if (recovering || !stage_io(peer, now)) { finish(); return false; }
        return true;
    }
    if (peer < 0) {
        if (now < next_accept) return false;
        next_accept = now + 40;
        if (listener < 0 && !start(address)) return false;
        peer = accept(listener, NULL, NULL);
        if (peer < 0) return false;
        link_state.opened = now;
        link_state.until = now + 2000;
        esp_fill_random(link_state.challenge, sizeof link_state.challenge);
    }
    if (now >= link_state.until) {
        finish();
        return false;
    }
    if (!link_state.sealed && link_state.sent < sizeof link_state.challenge) {
        int n = send(peer, link_state.challenge + link_state.sent,
                     sizeof link_state.challenge - link_state.sent, MSG_DONTWAIT);
        if (n > 0) link_state.sent += n;
        else if (!again(n)) finish();
        return false;
    }
    if (!link_state.sealed) {
        int n = recv(peer, link_state.request + link_state.received,
                     sizeof link_state.request - link_state.received, MSG_DONTWAIT);
        if (n <= 0) {
            if (!again(n)) finish();
            return false;
        }
        link_state.received += n;
        if (link_state.received != sizeof link_state.request) return false;
        if (!prepare(owner, expires_ms, request_key, response_key, recovering)) {
            finish();
            return false;
        }
        link_state.until = now + 10000;
    }
    size_t left = link_state.size - link_state.sent;
    int n = send(peer, link_state.sealed + link_state.sent, left > CHUNK ? CHUNK : left, MSG_DONTWAIT);
    if (n <= 0) {
        if (!again(n)) finish();
        return false;
    }
    link_state.sent += n;
    if (link_state.sent != link_state.size) return false;
    if (link_state.upgrade) {
        free(link_state.sealed);
        link_state.sealed = NULL;
        link_state.streaming = true;
        int on = 1;
        setsockopt(peer, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
        return true;
    }
    finish();
    return true;
}
#endif
