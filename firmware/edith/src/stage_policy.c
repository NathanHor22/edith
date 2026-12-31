#include "stage_policy.h"
#include <stdio.h>
#include <string.h>

bool stage_mic(const stage_policy_t *p) {
    return p->mode == ST_LIVE || p->mode == ST_ANON;
}

static void enter(stage_policy_t *p, stage_mode_t mode, uint64_t until, const char *event) {
    p->mode = mode;
    if (mode == ST_POST) p->place = 0;
    p->released = p->visible = false;
    p->until = until;
    if (event) snprintf(p->event, sizeof p->event, "%s %u", event, p->request);
}

void stage_command(stage_policy_t *p, uint64_t now, const char *cmd) {
    unsigned id, place;
    if (!strcmp(cmd, "CLOSE")) {
        unsigned seq = p->request;
        *p = (stage_policy_t){.request = seq};
    } else if ((!strcmp(cmd, "OPEN") || !strcmp(cmd, "LIVEONLY")) && p->mode == ST_IDLE) {
        p->live_only = !strcmp(cmd, "LIVEONLY");
        enter(p, ST_READY, 0, NULL);
    } else if (!strcmp(cmd, "STOP") && p->mode != ST_IDLE) {
        p->event[0] = 0;
        enter(p, ST_READY, 0, NULL);
    } else if (sscanf(cmd, "GRANT %u", &id) == 1 && p->mode == ST_JOIN && id == p->request) {
        if (now < p->until) enter(p, ST_LIVE, now + 20000, NULL);
        else enter(p, ST_READY, 0, "LEAVE");
    } else if (sscanf(cmd, "WAIT %u %u", &id, &place) == 2 && id == p->request &&
               (p->mode == ST_JOIN || p->mode == ST_WAIT)) {
        p->place = place;
        if (p->mode == ST_JOIN) enter(p, ST_WAIT, 0, NULL);
    } else if (sscanf(cmd, "CALL %u", &id) == 1 && id == p->request &&
               (p->mode == ST_WAIT || p->mode == ST_JOIN)) {
        enter(p, ST_CALL, now + 10000, NULL);
    } else if (p->mode == ST_POST && now < p->until &&
               sscanf(cmd, "QUEUED %u %u", &id, &place) == 2 && id == p->request && place && place <= 500) {
        if (!p->place) p->until = now + 300000;
        p->place = place;
    } else if (p->mode == ST_POST && !strcmp(cmd, "POSTED")) {
        enter(p, ST_OK, now + 2500, NULL);
    } else if (p->mode == ST_POST && !strcmp(cmd, "FAILED")) {
        enter(p, ST_FAILED, now + 3000, NULL);
    }
}

void stage_step(stage_policy_t *p, uint64_t now, bool released, bool plus, bool minus) {
    if (p->until && now >= p->until) {
        if (p->mode == ST_ANON) enter(p, ST_POST, now + 60000, "POST");
        else if (p->mode == ST_POST) enter(p, ST_FAILED, now + 3000, "CANCEL");
        else if (p->mode == ST_OK || p->mode == ST_FAILED) enter(p, ST_READY, 0, NULL);
        else enter(p, ST_READY, 0, "LEAVE");
        return;
    }
    if (!p->visible || p->event[0]) return;
    if (released) p->released = true;
    if (!p->released || plus == minus) return;
    p->released = false;
    switch (p->mode) {
    case ST_READY:
        if (minus) { if (!p->live_only) enter(p, ST_CHOICE, 0, NULL); }
        else { ++p->request; enter(p, ST_JOIN, now + 1200, "JOIN"); }
        break;
    case ST_CALL:
        if (plus) enter(p, ST_JOIN, now + 1200, "TALK");
        else enter(p, ST_READY, 0, "LEAVE");
        break;
    case ST_WAIT:
    case ST_JOIN:
        enter(p, minus && !p->live_only ? ST_CHOICE : ST_READY, 0, "LEAVE");
        break;
    case ST_LIVE:
        enter(p, ST_READY, 0, "LEAVE");
        break;
    case ST_CHOICE:
        if (minus) enter(p, ST_READY, 0, NULL);
        else { ++p->request; enter(p, ST_ANON, now + 20000, "ANON"); }
        break;
    case ST_POST:
        if (minus) enter(p, ST_READY, 0, "CANCEL");
        break;
    case ST_ANON:
        if (minus) enter(p, ST_READY, 0, "CANCEL");
        else enter(p, ST_POST, now + 60000, "POST");
        break;
    default: break;
    }
}
