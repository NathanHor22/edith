#include "stage.h"
#include "radio.h"
#include "assignment.h"
#include "agenda.h"
#include "edith_audio.h"
#include "venue_protocol.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mbedtls/gcm.h"
#include <stdatomic.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

// Only the main loop touches sockets or UI state. The I2S worker has a
// bounded queue and a generation fence across stops, grants and reconnects.
stage_policy_t stage;
podium_t podium;
memory_t memory;
typedef struct { uint32_t epoch; int16_t samples[EDITH_AUDIO_FRAME]; } pcm_t;
static QueueHandle_t audio;
static atomic_uint epoch;
static atomic_bool busy, failed;
static unsigned playing;
// Set before starting the only capture worker, unchanged until it releases busy.
// A stalled display or socket must never let question audio run past the turn.
static uint64_t mic_deadline;
static bool mic_expired(void) {
    return mic_deadline && (uint64_t)esp_timer_get_time() / 1000 >= mic_deadline;
}
static i2c_master_bus_handle_t microphone;
static struct {
    uint8_t up[32], down[32], in[2+192+16], out[2+645+16];
    unsigned got, size, sent;
    uint32_t tx, rx;
    uint64_t last, wrote;
} wire;

static bool frame(void *context, const int16_t *samples) {
    unsigned generation = (unsigned)(uintptr_t)context;
    if (atomic_load(&epoch) != generation || mic_expired()) return false;
    pcm_t data = {.epoch = generation};
    memcpy(data.samples, samples, sizeof data.samples);
    bool ok = xQueueSend(audio, &data, 0) == pdTRUE;
    venue_erase(&data, sizeof data);
    return ok;
}

static void stream(void *arg) {
    edith_audio_stream(microphone, frame, arg);
    if (atomic_load(&epoch) == (unsigned)(uintptr_t)arg && !mic_expired()) atomic_store(&failed, true);
    atomic_store(&busy, false);
    vTaskDelete(NULL);
}

static void stop(void) {
    atomic_fetch_add(&epoch, 1);
    playing = 0;
    if (audio) {
        pcm_t data;
        while (xQueueReceive(audio, &data, 0)) {}
        venue_erase(&data, sizeof data);
    }
}

void stage_close(void) {
    radio_scout_stop((uint32_t)(esp_timer_get_time()/1000));
    stop();
    venue_erase(&wire, sizeof wire);
    stage = (stage_policy_t){0};
    memory = (memory_t){0};
    podium = (podium_t){0};
    assignment_hint("");
    agenda_disconnect();
}

void stage_drawn(i2c_master_bus_handle_t bus, bool visible) {
    stage.visible = visible;
    if (!stage_mic(&stage) && !memory.listen) { if (playing) stop(); return; }
    if (!visible) { stop(); atomic_store(&failed, true); return; }
    if (playing || atomic_load(&failed)) return;
    if (!audio) audio = xQueueCreate(4, sizeof(pcm_t));
    if (!audio || atomic_exchange(&busy, true)) { atomic_store(&failed, true); return; }
    microphone = bus;
    mic_deadline = stage_mic(&stage) ? stage.until : 0;
    playing = atomic_fetch_add(&epoch, 1) + 1;
    if (xTaskCreate(stream, "stage-pcm", 6144, (void *)(uintptr_t)playing, 6, NULL) != pdPASS) {
        atomic_store(&busy, false);
        atomic_store(&failed, true);
    }
}

bool stage_prepare(const char *cmd) {
    if (strlen(cmd) != 135 || cmd[70] != ' ') return false;
    stage_close();
    atomic_store(&failed, false);
    for (unsigned i = 0; i < 64; ++i) {
        const char *p = cmd + 6 + 2*i + (i >= 32);
        if (strspn(p, "0123456789abcdef") < 2) return false;
        unsigned x;
        if (sscanf(p, "%2x", &x) != 1) return false;
        (i < 32 ? wire.up : wire.down)[i % 32] = (uint8_t)x;
    }
    wire.last = esp_timer_get_time() / 1000;
    return memcmp(wire.up, wire.down, 32) != 0;
}

static bool packet(bool write, uint8_t *buf, unsigned n, uint8_t *plain) {
    uint32_t *seq = write ? &wire.tx : &wire.rx;
    if (*seq == UINT32_MAX) return false;
    uint8_t nonce[12] = {0};
    uint32_t be = htonl((*seq)++);
    memcpy(nonce + 8, &be, 4);
    mbedtls_gcm_context ctx;
    mbedtls_gcm_init(&ctx);
    int rc = mbedtls_gcm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, write ? wire.up : wire.down, 256);
    if (!rc && write)
        rc = mbedtls_gcm_crypt_and_tag(&ctx, MBEDTLS_GCM_ENCRYPT, n, nonce, 12,
            buf, 2, plain, buf + 2, 16, buf + 2 + n);
    if (!rc && !write)
        rc = mbedtls_gcm_auth_decrypt(&ctx, n, nonce, 12, buf, 2, buf + 2 + n,
            16, buf + 2, plain);
    mbedtls_gcm_free(&ctx);
    return !rc;
}

static bool receive(int peer, uint64_t now) {
    for (int i = 0; i < 6; ++i) {
        unsigned goal = wire.got < 2 ? 2 : 18 + (wire.in[0] << 8) + wire.in[1];
        if (goal > sizeof wire.in || goal == 18) return false;
        int n = recv(peer, wire.in + wire.got, goal - wire.got, MSG_DONTWAIT);
        if (n < 0 && (errno == EWOULDBLOCK || errno == EAGAIN)) return true;
        if (n <= 0) return false;
        wire.got += n;
        if (goal > 2 && wire.got == goal) {
            uint8_t msg[193];
            if (!packet(false, wire.in, goal - 18, msg)) return false;
            msg[goal - 18] = 0;
            const char *cmd = (char *)msg;
            if (!strncmp(cmd, "SCOUT ", 6)) {
                if (stage.mode == ST_IDLE && !memory.key) radio_scout((uint32_t)now, cmd+6);
            } else if (!strcmp(cmd, "REST")) {
                assignment_hint("");
                radio_scout_stop((uint32_t)now);
            } else if (!strncmp(cmd, "HINT ", 5) && radio_background()) assignment_hint(cmd+5);
            else if (!strncmp(cmd, "PLAN ", 5)) {
                if (!agenda_receive(cmd + 5, (uint32_t)now)) return false;
                agenda_managed(false);
            } else if (!strcmp(cmd, "BEGAN")) agenda_managed(true);
            else if (!strcmp(cmd, "EMPTY")) agenda_clear();
            else {
                memory_command(&memory, now, cmd);
                podium_message(&podium, cmd, (uint32_t)now);
                stage_command(&stage, now, cmd);
                if (stage.mode != ST_IDLE || memory.key) radio_scout_stop((uint32_t)now);
            }
            wire.got = 0;
            wire.last = now;
        }
    }
    return true;
}

bool stage_io(int peer, uint64_t now) {
    if (now - wire.last > 1800 || !receive(peer, now)) return false;
    bool error = atomic_exchange(&failed, false);
    if (error && memory.key) memory_drop(&memory);
    if (error && stage_mic(&stage)) {
        snprintf(stage.event, sizeof stage.event, "%s %u",
            stage.mode == ST_LIVE ? "LEAVE" : "CANCEL", stage.request);
        stage.mode = ST_FAILED;
        stage.until = now + 3000;
        stage.visible = false;
    }
    if (!stage_mic(&stage) && !memory.listen && playing) stop();
    if (wire.sent == wire.size) {
        uint8_t plain[645];
        unsigned n;
        pcm_t p;
        if (stage.event[0]) {
            n = strlen(stage.event);
            memcpy(plain, stage.event, n);
            stage.event[0] = 0;
        } else if (memory.event[0]) {
            n = strlen(memory.event);
            memcpy(plain, memory.event, n);
            memory.event[0] = 0;
        } else if (playing && !mic_expired() && (stage_mic(&stage) || memory.listen) &&
                   xQueueReceive(audio, &p, 0)) {
            if (p.epoch != playing) return true;
            uint32_t id = htonl(memory.listen ? memory.key : stage.request);
            plain[0] = memory.listen ? 'M' : stage.mode == ST_LIVE ? 'L' : stage.board_only ? 'B' : 'A';
            memcpy(plain + 1, &id, 4);
            memcpy(plain + 5, p.samples, sizeof p.samples);
            n = 5 + sizeof p.samples;
            venue_erase(&p, sizeof p);
        } else if (!playing && radio_report((uint32_t)now, plain)) {
            n = 20;
        } else if (now - wire.wrote >= 750) {
            memcpy(plain, "PING", 4);
            n = 4;
        } else return true;
        wire.out[0] = n >> 8;
        wire.out[1] = n & 255;
        if (!packet(true, wire.out, n, plain)) return false;
        venue_erase(plain, n);
        wire.size = n + 18;
        wire.sent = 0;
        wire.wrote = now;
    }
    if (now - wire.wrote > 250) return false;
    int sent = send(peer, wire.out + wire.sent, wire.size - wire.sent, MSG_DONTWAIT);
    if (sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return true;
    if (sent <= 0) return false;
    wire.sent += sent;
    return true;
}
