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

int main(void) {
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
    assert(!stage_mic(&p) && p.mode == ST_READY);
    press(&p, 1600, true);
    stage_command(&p, 1650, "WAIT 2 1");
    stage_command(&p, 1700, "CALL 2");
    stage_command(&p, 1750, "GRANT 2");
    assert(!stage_mic(&p) && p.mode == ST_CALL);
    press(&p, 1800, true);
    assert(!strcmp(p.event, "TALK 2"));
    stage_command(&p, 1810, "GRANT 2");
    assert(stage_mic(&p) && !p.visible);
    stage_step(&p, 21810, true, false, false);
    assert(!stage_mic(&p) && !strcmp(p.event, "LEAVE 2"));
    press(&p, 22000, false);
    assert(p.mode == ST_CHOICE && !stage_mic(&p));
    press(&p, 22100, true);
    assert(p.mode == ST_ANON && !strcmp(p.event, "ANON 3"));
    stage_command(&p, 22200, "GRANT 3");
    assert(p.mode == ST_ANON);
    press(&p, 23000, false);
    assert(!stage_mic(&p) && !strcmp(p.event, "CANCEL 3"));
    press(&p, 24000, true);
    stage_command(&p, 24050, "GRANT 4");
    assert(p.mode == ST_LIVE);
    stage_command(&p, 24080, "CLOSE");
    stage_command(&p, 24090, "GRANT 4");
    assert(p.mode == ST_IDLE && !stage_mic(&p));
    stage_command(&p, 25000, "LIVEONLY");
    press(&p, 25100, false);
    assert(p.live_only && p.mode == ST_READY);
    stage_policy_t q = {.mode=ST_POST, .until=60000, .request=1};
    stage_command(&q, 200, "QUEUED 2 300");
    assert(!q.place && q.until == 60000);
    stage_command(&q, 210, "QUEUED 1 300");
    stage_command(&q, 3000, "QUEUED 1 50");
    assert(q.place == 50 && q.until == 300210);
    press(&q, 61000, false);
    assert(!strcmp(q.event, "CANCEL 1") && q.mode == ST_READY);
    stage_command(&q, 62000, "POSTED");
    assert(q.mode == ST_READY);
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
