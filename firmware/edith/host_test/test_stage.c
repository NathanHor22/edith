#include "stage_policy.h"
#include "podium.h"
#include "conversation.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>

static void press(stage_policy_t *p, unsigned now, bool plus) {
    p->visible = true;
    p->event[0] = 0;
    stage_step(p, now, true, false, false);
    stage_step(p, now + 1, false, plus, !plus);
}

static void test_repeated_taps(void) {
    stage_policy_t q = {0};
    stage_command(&q, 0, "OPEN");
    // Ignoring an invitation must never request, record or transmit.
    q.visible = true;
    stage_step(&q, 80000, true, false, false);
    assert(q.mode == ST_READY && !q.event[0] && !q.request && !stage_mic(&q));
    press(&q, 80050, true);
    assert(!strcmp(q.event, "JOIN 1"));
    for (unsigned t = 80100; t < 81000; t += 100) {
        press(&q, t, true);
        assert(q.mode == ST_JOIN && q.request == 1 && !q.event[0] && !stage_mic(&q));
    }
    stage_command(&q, 81100, "WAIT 1 4");
    for (unsigned t = 81200; t < 83000; t += 100) {
        press(&q, t, true);
        assert(q.mode == ST_WAIT && q.place == 4 && !q.event[0]);
    }
    stage_command(&q, 83000, "WAIT 1 1");
    assert(q.place == 1 && !stage_mic(&q));
    stage_command(&q, 84000, "CALL 1");
    q.visible = true;
    stage_step(&q, 84001, false, true, false); // still held
    assert(q.mode == ST_CALL && !stage_mic(&q));
    press(&q, 84200, true);
    stage_command(&q, 84250, "GRANT 1");
    assert(stage_mic(&q));
    press(&q, 86000, true);
    assert(!stage_mic(&q) && !strcmp(q.event, "LEAVE 1"));
    for (unsigned t = 86100; t < 90100; t += 100) {
        press(&q, t, true);
        assert(q.mode == ST_DONE && !stage_mic(&q) && !q.event[0] && q.request == 1);
    }
    stage_step(&q, 92500, true, false, false);
    assert(q.mode == ST_READY);
    press(&q, 92600, true);
    assert(!strcmp(q.event, "JOIN 2"));
    stage_command(&q, 92650, "GRANT 1");
    assert(!stage_mic(&q));
}

static void test_explicit_send(void) {
    stage_policy_t q = {0};
    stage_command(&q, 0, "OPEN");
    press(&q, 10, false);
    assert(stage_mic(&q) && !strcmp(q.event, "ANON 1"));
    q.event[0] = 0;
    stage_step(&q, 60010, true, false, false);
    assert(stage_mic(&q));
    stage_step(&q, 60011, true, false, false);
    assert(q.mode == ST_LIMIT && !q.event[0] && !stage_mic(&q));
    stage_policy_t ignored = q;
    stage_step(&ignored, 70011, true, false, false);
    assert(!stage_mic(&ignored) && !strcmp(ignored.event, "CANCEL 1"));
    press(&q, 62000, true);
    assert(q.mode == ST_POST && !strcmp(q.event, "POST 1"));
    press(&q, 62200, true);
    assert(q.mode == ST_POST && !q.event[0]);
    stage_command(&q, 63000, "POSTED");
    assert(q.mode == ST_OK && !stage_mic(&q));
    stage_step(&q, 66000, true, false, false);
    press(&q, 67000, false);
    press(&q, 68000, true);
    assert(q.mode == ST_POST && !strcmp(q.event, "POST 2") && !stage_mic(&q));
}

int main(void) {
    test_repeated_taps();
    test_explicit_send();
    stage_policy_t p = {0};
    stage_command(&p, 0, "OPEN");
    stage_command(&p, 0, "GRANT 0");
    stage_step(&p, 1, false, true, false);
    assert(p.mode == ST_READY && !stage_mic(&p));
    p.visible = true;
    stage_step(&p, 2, false, true, false);
    assert(p.mode == ST_READY);
    press(&p, 5, true);
    assert(p.mode == ST_JOIN && !strcmp(p.event, "JOIN 1"));
    stage_command(&p, 10, "GRANT 3");
    assert(!stage_mic(&p));
    stage_command(&p, 1500, "GRANT 1");
    assert(!stage_mic(&p) && p.mode == ST_FAILED);
    stage_step(&p, 4500, true, false, false);
    press(&p, 4600, true);
    stage_command(&p, 4650, "WAIT 2 1");
    stage_command(&p, 4700, "CALL 2");
    stage_command(&p, 4750, "GRANT 2");
    assert(!stage_mic(&p) && p.mode == ST_CALL);
    press(&p, 4800, true);
    assert(!strcmp(p.event, "TALK 2"));
    stage_command(&p, 4810, "GRANT 2");
    assert(stage_mic(&p) && !p.visible);
    stage_step(&p, 64809, true, false, false);
    assert(stage_mic(&p));
    stage_step(&p, 64810, true, false, false);
    assert(!stage_mic(&p) && !strcmp(p.event, "LEAVE 2"));
    stage_step(&p, 67000, true, false, false);
    press(&p, 68000, false);
    assert(p.mode == ST_ANON && !strcmp(p.event, "ANON 3"));
    stage_command(&p, 68200, "GRANT 3");
    assert(p.mode == ST_ANON);
    press(&p, 69000, false);
    assert(!stage_mic(&p) && !strcmp(p.event, "CANCEL 3"));
    stage_step(&p, 71500, true, false, false);
    press(&p, 72000, true);
    stage_command(&p, 72050, "GRANT 4");
    assert(p.mode == ST_LIVE);
    stage_command(&p, 72080, "CLOSE");
    stage_command(&p, 72090, "GRANT 4");
    assert(p.mode == ST_IDLE && !stage_mic(&p));
    stage_command(&p, 73000, "LIVEONLY");
    press(&p, 73100, false);
    assert(p.live_only && p.mode == ST_IDLE && !stage_mic(&p) && !p.event[0]);
    stage_command(&p, 73200, "BOARDONLY");
    assert(p.board_only && !p.live_only && p.mode == ST_READY);
    press(&p, 73300, false);
    assert(p.mode == ST_IDLE && !stage_mic(&p) && !p.event[0]);
    stage_command(&p, 73400, "BOARDONLY");
    press(&p, 73500, true);
    assert(!strcmp(p.event, "BOARD 5") && stage_mic(&p) && p.until == 133501);
    stage_command(&p, 73550, "GRANT 5");
    assert(p.mode == ST_ANON);
    press(&p, 78000, true);
    assert(p.mode == ST_POST && !stage_mic(&p) && !strcmp(p.event, "POST 5"));
    stage_command(&p, 78100, "POSTED");
    stage_command(&p, 78101, "POSTED 4");
    stage_command(&p, 78102, "FAILED 4");
    assert(p.mode == ST_POST);
    stage_command(&p, 78103, "POSTED 5");
    assert(p.mode == ST_OK);
    stage_policy_t q = {.mode=ST_POST, .until=60000, .request=1};
    stage_command(&q, 200, "QUEUED 2 300");
    assert(!q.place && q.until == 60000);
    stage_command(&q, 210, "QUEUED 1 300");
    stage_command(&q, 3000, "QUEUED 1 50");
    assert(q.place == 50 && q.until == 300210);
    press(&q, 61000, false);
    assert(!strcmp(q.event, "CANCEL 1") && q.mode == ST_DONE);
    stage_command(&q, 62000, "POSTED");
    assert(q.mode == ST_DONE);
    memory_t m = {0};
    const char *peer = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    memory_step(&m, 0, true, false, false, peer, peer);
    assert(!m.paired);
    memory_command(&m, 100, "MEMREADY");
    memory_step(&m, 110, true, false, false, peer, peer);
    assert(!strncmp(m.event, "PAIRED ", 7));
    m.event[0] = 0;
    memory_command(&m, 120, "LIGHT 42");
    memory_command(&m, 130, "LISTEN 42");
    assert(!m.listen);
    memory_drawn(&m, 140, true);
    assert(!strcmp(m.event, "LIT 42"));
    memory_command(&m, 150, "LISTEN 43");
    assert(!m.listen);
    memory_command(&m, 160, "LISTEN 42");
    assert(m.listen);
    memory_step(&m, 1500, true, false, false, peer, peer);
    assert(!m.key && !m.listen && !strcmp(m.event, "DROP 42"));
    memory_command(&m, 1600, "LIGHT 43");
    assert(!m.key);
    m = (memory_t){.ready=true,.paired=true,.shown=true,.key=7,.until=60000};
    memory_step(&m, 31000, false, true, false, NULL, NULL);
    assert(!strcmp(m.event, "SAVED 7"));
    memory_step(&m, 31500, false, true, true, NULL, NULL);
    assert(!strcmp(m.event, "END 7") && !m.key);
    memory_command(&m, 32000, "OPEN");
    assert(!m.ready && !m.listen);
    puts("Meeting indicator, lease, stop and stale commands passed");
    podium_t speaker = {0};
    uint32_t base = UINT32_MAX - 100;
    podium_message(&speaker, "SOON 1 900", base);
    assert(podium_alert(&speaker, base) && podium_active(&speaker, base, false));
    assert(!podium_active(&speaker, base + 6001, false));
    podium_message(&speaker, "UP 2 0", base);
    assert(!podium_button(&speaker, false, true, false, false));
    speaker.shown = true;
    assert(!podium_button(&speaker, true, false, false, false));
    assert(!strcmp(podium_button(&speaker, false, true, false, false), "BEGIN"));
    podium_message(&speaker, "TIMER 3 310", base);
    assert(podium_alert(&speaker, base));
    assert(podium_seconds(&speaker, base + 10000) == 300);
    assert(podium_alert(&speaker, base + 10000));
    assert(!podium_alert(&speaker, base + 11000));
    assert(podium_alert(&speaker, base + 190000));
    assert(podium_alert(&speaker, base + 250000));
    assert(podium_alert(&speaker, base + 310000));
    assert(podium_seconds(&speaker, base + 345000) == -35);
    podium_message(&speaker, "UP 2 0", base);
    assert(speaker.mode == POD_TIMER);
    podium_message(&speaker, "CLEAR", base);
    assert(!podium_active(&speaker, base, false));
    puts("Speaker timer, alert thresholds, clock rollover and stale cues passed");
    puts("Stage consent, waiting, deadline, anonymous isolation and close passed");
}
