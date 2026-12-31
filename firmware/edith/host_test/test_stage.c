#include "stage_policy.h"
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
    puts("Stage consent, waiting, deadline, anonymous isolation and close passed");
}
