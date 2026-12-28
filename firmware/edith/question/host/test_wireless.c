// Compile the badge command handlers and capture/restore transitions against
// a synthetic clock and microphone. The test drives the worker synchronously.
#include "question_policy.h"
#include "recovery.h"
#include "wake.h"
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
typedef unsigned *TaskHandle_t;
static void xTaskNotifyGive(TaskHandle_t task) { ++*task; }
typedef int i2c_master_bus_handle_t;
typedef int esp_err_t;
typedef struct { size_t wav_bytes; int weak; uint64_t first_frame_ms; } edith_audio_result_t;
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
    assert(bench.policy.state == EDITH_QUESTION_ARMED);
    ticks += 10;
    edith_question_buttons(false, false);
    ticks += 40;
    edith_question_buttons(false, false);
    edith_question_single_tap(bench.policy.generation);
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

// Sample the keys every 10 ms just as on the badge. No actual microphone or radio.
static void test_shortcuts(void) {
    enum { HOME, ROOM_DOUBLE, ROOM_SINGLE, ASLEEP_SINGLE, ASLEEP_DOUBLE, LIVE_NOTE };
    for (int mode = HOME; mode <= LIVE_NOTE; ++mode) {
        reset_badge();
        unsigned notifications = 0;
        bench.parked = &notifications;
        if (mode == LIVE_NOTE) assert(ask("NOTE OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
        else if (mode != HOME) assert(ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
        bool twice = mode != ROOM_SINGLE && mode != ASLEEP_SINGLE;
        bool asleep = mode == ASLEEP_SINGLE || mode == ASLEEP_DOUBLE;
        button_t button;
        button_init(&button, 100, false);
        taps_t taps = {0};
        for (unsigned ms = 0; ms <= 900; ms += 10) {
            ticks = 100 + ms;
            bool plus = (ms >= 50 && ms < 130) || (twice && ms >= 240 && ms < 310) ||
                        (mode != ASLEEP_SINGLE && ms >= 800 && ms < 880);
            edith_question_view_t v = edith_question_view();
            edith_question_prompt(v.generation, !asleep || ms >= 100);
            edith_question_buttons(plus, false);
            int edge = button_feed(&button, (uint32_t)ticks, plus);
            bool ready = v.state == EDITH_QUESTION_IDLE || v.state == EDITH_QUESTION_ARMED;
            int tap = note_taps(&taps, &button, edge, (uint32_t)ticks, ready, v.generation, 42);
            if (tap == TAP_DOUBLE) assert(edith_note_begin(v.generation));
            if (tap == TAP_SINGLE) edith_question_single_tap(v.generation);
            if (mode == HOME && ms == 200)
                assert(!ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
            question_policy_t *p = &bench.policy;
            unsigned start = twice ? 270 : 530;
            if (ms < start || mode == ASLEEP_SINGLE) {
                assert(p->state == (mode == HOME ? EDITH_QUESTION_IDLE : EDITH_QUESTION_ARMED));
                continue;
            }
            assert(bench.note == twice && bench.local == (twice && mode != LIVE_NOTE));
            if (twice) assert(!ask("POLL"));
            if (ms < start + 30) {
                assert(p->state == EDITH_QUESTION_SHOW_RECORDING && !p->recording_at);
                assert(!notifications);
                continue;
            }
            if (ms == start + 30) edith_question_visible(p->generation);
            assert(notifications == 1 && !bench.parked);
            assert(p->state == EDITH_QUESTION_RECORDING && p->recording_until - p->recording_at == 20000);
            assert(p->finish_requested == (ms >= 830));
        }
        if (mode == ASLEEP_SINGLE) {
            assert(!notifications);
            continue;
        }
        edith_question_buttons(false, true);
        ticks += 40;
        edith_question_buttons(false, true);
        assert(bench.policy.state == EDITH_QUESTION_CANCELLED && !bench.clip && !notes_count());
    }
    puts("Single question, double private note, wake, room isolation, immediate stop and cancel passed");
}

// With Q&A visible, a short second press, a short first press or a brief
// release between them must never collapse into a request for the room.
static void test_two_presses(void) {
    const unsigned widths[] = {10, 20, 30, 40, 80, 160, 350, 360};
    unsigned room = 0, notes = 0, ignored = 0;
    reset_badge();
    for (unsigned i = 0; i < sizeof widths / sizeof *widths; i++)
    for (unsigned j = 0; j < sizeof widths / sizeof *widths; j++)
    for (unsigned gap = 10; gap <= 360; gap += 10) {
        memset(&bench.policy, 0, sizeof bench.policy);
        ticks = 100;
        assert(ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
        edith_question_prompt(bench.policy.generation, true);
        button_t key;
        button_init(&key, 100, false);
        taps_t taps = {0};
        unsigned second = 50 + widths[i] + gap;
        for (unsigned ms = 0; ms <= second + widths[j] + 450; ms += 10) {
            ticks = 100 + ms;
            bool plus = (ms >= 50 && ms < 50 + widths[i]) ||
                        (ms >= second && ms < second + widths[j]);
            uint32_t gen = bench.policy.generation;
            edith_question_buttons(plus, false);
            int edge = button_feed(&key, (uint32_t)ticks, plus);
            int tap = note_taps(&taps, &key, edge, (uint32_t)ticks, true, gen, 42);
            if (tap == TAP_SINGLE) edith_question_single_tap(gen);
            if (tap == TAP_DOUBLE) assert(edith_note_begin(gen));
            if (bench.policy.state != EDITH_QUESTION_ARMED) break;
        }
        bool valid = widths[i] > BUTTON_DEBOUNCE_MS && widths[i] <= 350 &&
                     widths[j] > BUTTON_DEBOUNCE_MS && gap > BUTTON_DEBOUNCE_MS;
        assert((bench.note && bench.local) == valid);
        if (bench.policy.state == EDITH_QUESTION_ARMED) {
            ++ignored;
            // An isolated retry after the quiet interval must still work.
            uint32_t gen = bench.policy.generation;
            for (unsigned ms = 0; ms <= 500; ms += 10) {
                ticks += 10;
                edith_question_buttons(ms < 80, false);
                int edge = button_feed(&key, (uint32_t)ticks, ms < 80);
                int tap = note_taps(&taps, &key, edge, (uint32_t)ticks, true, gen, 42);
                if (tap == TAP_SINGLE) edith_question_single_tap(gen);
            }
            assert(bench.policy.state == EDITH_QUESTION_SHOW_RECORDING && !bench.note);
        } else if (bench.note && bench.local) ++notes;
        else ++room;
    }
    printf("Two-press sweep: %u private, %u ignored, %u room\n", notes, ignored, room);
    assert(!room && notes && ignored);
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
        assert(bench.policy.state != EDITH_QUESTION_SHOW_RECORDING);
        assert(edith_note_begin(bench.policy.generation));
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
    edith_question_buttons(false, false);
    ticks += 50;
    edith_question_buttons(false, false);
    ticks += 3100;
    assert(ask("POLL") && !strcmp(response, "IDLE") && !edith_question_view().note);
    assert(ask("OPEN abcdefghijklmnopqrstuvwx 60000 45000"));
    assert(!ask("NOTE POLL") && !edith_question_view().note);
    puts("Private note prompt, cancel, retry, isolated transfer and receipt passed");
}

static void offline_capture(void) {
    assert(edith_note_begin(bench.policy.generation));
    assert(edith_question_view().local && bench.policy.state == EDITH_QUESTION_SHOW_RECORDING);
    ticks += 80;
    edith_question_visible(bench.policy.generation);
    ticks += 1000;
    capture(bench.policy.generation);
}

static void test_offline(void) {
    reset_badge();
    missing = true;
    offline_capture();
    assert(!notes_count() && bench.policy.state == EDITH_QUESTION_ERROR);
    missing = false;
    char ids[NOTE_CAPACITY][33];
    for (int i=0; i<NOTE_CAPACITY; ++i) {
        reset_badge();
        assert(notes_count() == (unsigned)i);
        unsigned before = notes_count();
        offline_capture();
        assert(notes_count() == before + 1 && bench.policy.state == EDITH_QUESTION_SAVED);
        assert(!bench.clip && !recovery_pending());
        if (!i) strcpy(ids[0], notes_first()->id);
        assert(!ask("POLL") && !ask("NOTE POLL"));
    }
    reset_badge();
    assert(notes_count() == NOTE_CAPACITY && !strcmp(notes_first()->id, ids[0]));
    assert(edith_note_begin(bench.policy.generation) && bench.policy.state == EDITH_QUESTION_ERROR);
    reset_badge();
    assert(!edith_question_return() && ask("POLL") && !strcmp(response, "IDLE"));
    char other[33] = "ffffffffffffffffffffffffffffffff";
    assert(!boot(other));
    reset_badge();
    for (int i=0; i<NOTE_CAPACITY; ++i) {
        recovery_t next = *notes_first();
        unsigned notifications = 0;
        bench.parked = &notifications;
        assert(!ask("NEXT") && ask("NOTE NEXT") && !strcmp(response, "READING"));
        assert(notifications == 1 && !bench.parked);
        if (!i) {
            missing = true;
            load_note(&next);
            missing = false;
            assert(ask("NOTE NEXT") && !strcmp(response, "MISSING"));
            ticks += 3100;
            assert(ask("NOTE NEXT") && !strcmp(response, "READING"));
        }
        load_note(&next);
        assert(ask("NOTE NEXT") && !strncmp(response, "NOTE ", 5));
        sprintf(command, "NOTE FETCH %s", next.id);
        assert(!ask(command+5) && ask(command)==50128 && !memcmp(response, "RIFF", 4));
        assert(ask(command)==50128);
        sprintf(command, "NOTE COMMIT %s %064d", next.id, 0);
        assert(!ask(command));
        sprintf(command, "NOTE COMMIT %s %s", next.id, next.hash);
        assert(!ask(command+5) && ask(command) && !strcmp(response, "SAVED"));
        assert(!ask(command));
        recovery_remove(&bench.retired);
        reset_badge();
        assert(notes_count() == NOTE_CAPACITY-i-1);
    }
    assert(ask("NOTE NEXT") && !strcmp(response, "EMPTY") && edith_question_return());
    puts("Offline notes: full queue, owner binding, restart, missing card, isolated drain passed");
}

void test_wireless(void) {
    test_offline();
    test_shortcuts();
    test_two_presses();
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
