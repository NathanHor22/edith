// Compile the badge command handlers and capture/restore transitions against
// a synthetic clock and microphone. The test drives the worker synchronously.
#include "question_policy.h"
#include "recovery.h"
#include "mbedtls/sha256.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

extern bool missing;
bool boot(char owner[33]);
void esp_fill_random(void *buf, size_t len);
static uint64_t ticks;
static int64_t esp_timer_get_time(void) { return (int64_t)ticks * 1000; }
static char assignment[33] = "aabbccddeeff00112233445566778899";
static const char *assignment_voice(void) { return assignment; }
static recovery_wifi_t network;
static void fleet_snapshot(recovery_wifi_t *out) { *out = network; }

typedef int SemaphoreHandle_t;
typedef int i2c_master_bus_handle_t;
typedef int esp_err_t;
typedef struct { size_t wav_bytes; int weak; } edith_audio_result_t;
#define ESP_OK 0
#define ESP_ERR_NO_MEM -1
#define ESP_LOGI(...) ((void)0)
#define xSemaphoreTake(...) ((void)0)
#define xSemaphoreGive(...) ((void)0)
#define heap_caps_malloc(n, flags) malloc(n)
#define EDITH_AUDIO_WAV_CAPACITY 640044
#define EDITH_AUDIO_WAV_HEADER 44
#define EDITH_OPUS_CAPACITY 640044
#define edith_audio_capture(b, buf, n, cb, gen, result) synthetic(buf, result)
typedef struct { uint32_t generation; } encode_job_t;
#define begin_encode(...) ((void)0)
#define finish_encode(...) NULL
#define probe_bytes(...) assert(0)

static int synthetic(uint8_t *out, edith_audio_result_t *result) {
    memset(out, 0x37, 50128);
    memcpy(out, "RIFF", 4);
    result->wav_bytes = 50128;
    return ESP_OK;
}

#include "../edith_question.c"

static const char sid[] = "abcdefghijklmnopqrstuvwx";
static char command[192], response[EDITH_AUDIO_WAV_CAPACITY];

static size_t ask(const char *op) {
    memset(response, 0, sizeof response);
    return edith_question_remote(op, ticks, 200000, (uint8_t *)response,
                                 edith_question_reply_capacity(op));
}

static void reset_badge(void) {
    discard_clip();
    memset(&bench, 0, sizeof bench);
    bench.lock = 1;
    ticks = 100;
    char owner[33] = {0};
    assert(boot(owner));
    assert(!owner[0] || !strcmp(owner, assignment));
}

static void record(void) {
    reset_badge();
    assert(!recovery_pending());
    assert(ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
    assert(bench.policy.state == EDITH_QUESTION_ARMED);
    edith_question_prompt(bench.policy.generation, true);
    ticks += 500;
    edith_question_buttons(true, false);
    ticks += 50;
    edith_question_buttons(true, false);
    ticks += 50;
    edith_question_visible(bench.policy.generation);
    assert(bench.policy.state == EDITH_QUESTION_RECORDING);
    ticks += 3000;
    capture(bench.policy.generation);
    assert(bench.policy.state == EDITH_QUESTION_WAITING);
    assert(ask("POLL") && !strncmp(response, "CLIP ", 5));
    assert(bench.remaining_ms == 59400);
}

static void confirm(const recovery_t *r) {
    sprintf(command, "ACK %s %s %s", sid, r->id, r->hash);
    assert(ask(command) && !strcmp(response, "SAVED"));
    assert(!bench.clip && !recovery_pending());
}

static void resume(const recovery_t *r, const char *metadata) {
    sprintf(command, "RESUME %s %s 15000", sid, r->id);
    assert(ask(command) && !strncmp(response, "READING ", 8));
    assert(bench.restore_until == 15100);
    sprintf(command, "RESUME %s %s 16000", sid, r->id);
    assert(ask(command) && bench.restore_until == 15100);
    missing = true;
    restore(r);
    missing = false;
    assert(ask("POLL") && !strncmp(response, "MISSING ", 8));
    ticks += 5100;
    sprintf(command, "RESUME %s %s 9800", sid, r->id);
    assert(ask(command) && bench.reading);
    restore(r);
    assert(ask("POLL") && !strncmp(response, "CLIP ", 5) && !strcmp(response + 5, metadata));
    assert(bench.policy.state == EDITH_QUESTION_WAITING && !bench.policy.recording_at);
}

static void test_private_note(void) {
    reset_badge();
    assert(ask("NOTE OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
    assert(edith_question_view().note && bench.policy.state == EDITH_QUESTION_ARMED);
    assert(!ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
    assert(!ask("POLL"));
    // A press while the display sleeps may only wake it.
    ticks += 50;
    edith_question_buttons(true, false);
    ticks += 50;
    edith_question_buttons(true, false);
    assert(bench.policy.state == EDITH_QUESTION_ARMED);
    edith_question_prompt(bench.policy.generation, true);
    for (int i = 0; i < 3; ++i) {
        ticks += 50;
        edith_question_buttons(false, false);
        ticks += 50;
        edith_question_buttons(false, false);
        ticks += 50;
        edith_question_buttons(true, false);
        ticks += 50;
        edith_question_buttons(true, false);
        assert(bench.policy.state == EDITH_QUESTION_SHOW_RECORDING);
        edith_question_visible(bench.policy.generation);
        assert(bench.policy.state == EDITH_QUESTION_RECORDING);
        ticks += 3000;
        capture(bench.policy.generation);
        assert(ask("NOTE POLL") && !strncmp(response, "CLIP ", 5));
        assert(bench.clip && !recovery_pending() && !edith_question_view().backed);
        if (i == 0) {
            edith_question_buttons(false, true);
            ticks += 50;
            edith_question_buttons(false, true);
            assert(bench.policy.state == EDITH_QUESTION_CANCELLED && !bench.clip);
            edith_question_prompt(bench.policy.generation, true);
        } else if (i == 1) {
            sprintf(command, "NOTE GET %s %s", sid, bench.id);
            assert(ask(command) == 50128);
            sprintf(command, "NOTE EMPTY %s %s %s", sid, bench.id, bench.hash);
            assert(!ask(command + 5));
            assert(ask(command) && !strcmp(response, "UNHEARD"));
            assert(bench.policy.state == EDITH_QUESTION_WEAK && !bench.clip);
            edith_question_prompt(bench.policy.generation, true);
        }
    }
    sprintf(command, "NOTE GET %s %s", sid, bench.id);
    assert(!ask(command + 5));
    assert(ask(command) == 50128 && !memcmp(response, "RIFF", 4));
    assert(ask(command) == 50128);
    sprintf(command, "NOTE ACK %s %s %s", sid, bench.id, bench.hash);
    assert(!ask(command + 5));
    assert(ask(command) && !strcmp(response, "SAVED") && !bench.clip);
    assert(edith_question_view().note && !recovery_pending());
    ticks += 3100;
    assert(ask("POLL") && !strcmp(response, "IDLE") && !edith_question_view().note);
    assert(ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
    assert(!ask("NOTE POLL") && !edith_question_view().note);
    puts("Private note prompt, cancel, retry, isolated transfer and receipt passed");
}

void test_wireless(void) {
    test_private_note();
    network = (recovery_wifi_t){0, "test-network", "test-only-passphrase",
                                "00001111222233334444555566667777", 11, {0}};
    recovery_wifi_t claimed;
    missing = true;
    record();
    assert(!recovery_pending() && !edith_question_view().backed);
    reset_badge();
    assert(!recovery_claim_wifi(&claimed));
    missing = false;
    enum { RECEIPT, EXPIRE, RETURN, DISCARD, TIMEOUT, RADIO_LIMIT, RETRY, REBOOT_AFTER_GET };
    for (int scenario = RECEIPT; scenario <= REBOOT_AFTER_GET; ++scenario) {
        record();
        assert(recovery_pending() && edith_question_view().backed);
        recovery_t saved = *recovery_pending();
        char metadata[180];
        strcpy(metadata, response + 5);
        reset_badge();
        assert(!ask("NOTE POLL") && !ask("NOTE OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
        assert(recovery_claim_wifi(&claimed));
        assert(claimed.remaining_ms == 101400 && !strcmp(claimed.seed, network.seed));
        assert(claimed.channel == network.channel);
        assert(!recovery_claim_wifi(&claimed));
        assert(bench.policy.state == EDITH_QUESTION_IDLE && !bench.policy.recording_at);
        assert(ask("POLL") && !strncmp(response, "PENDING ", 8) && !strcmp(response + 8, metadata));
        assert(!ask("PROBE"));
        sprintf(command, "GET %s %s", sid, saved.id);
        assert(!ask(command));
        sprintf(command, "ACK %s %s %064d", sid, saved.id, 0);
        assert(!ask(command));
        sprintf(command, "EXPIRE %s %032d", sid, 0);
        assert(!ask(command));
        assignment[0] = 'f';
        assert(!ask("POLL"));
        assignment[0] = 'a';
        if (scenario >= DISCARD) resume(&saved, metadata);
        switch (scenario) {
        case RECEIPT:
            confirm(&saved);
            break;
        case EXPIRE:
            sprintf(command, "EXPIRE %s %s", sid, saved.id);
            assert(ask(command) && !strcmp(response, "IDLE"));
            assert(bench.policy.state == EDITH_QUESTION_EXPIRED);
            break;
        case RETURN:
            assert(edith_question_return());
            break;
        case DISCARD:
            ticks += 40;
            edith_question_buttons(false, true);
            ticks += 40;
            edith_question_buttons(false, true);
            assert(bench.policy.state == EDITH_QUESTION_IDLE && !bench.clip);
            break;
        case TIMEOUT:
            ticks += 10000;
            assert(ask("POLL") && !strcmp(response, "IDLE"));
            assert(bench.policy.state == EDITH_QUESTION_EXPIRED && !bench.clip);
            break;
        case RADIO_LIMIT:
            edith_question_suspend_recovery();
            assert(bench.policy.state == EDITH_QUESTION_IDLE && !bench.clip && recovery_pending());
            assert(edith_question_clear_idle());
            reset_badge();
            assert(!recovery_claim_wifi(&claimed));
            assert(ask("POLL") && !strcmp(response + 8, metadata));
            assert(edith_question_return());
            break;
        default:
            sprintf(command, "GET %s %s", sid, saved.id);
            assert(ask(command) == 50128 && !memcmp(response, "RIFF", 4));
            assert(ask(command) == 50128 && !memcmp(bench.clip, response, 50128));
            if (scenario == REBOOT_AFTER_GET) reset_badge();
            confirm(&saved);
        }
        assert(!recovery_pending());
        recovery_remove(&saved);
        reset_badge();
        assert(!recovery_pending());
    }
    puts("Badge commands, RAM fallback, missing card, restart, retry, ACK, expiry and return passed");
}
