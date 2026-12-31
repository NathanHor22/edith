#include "podium.h"
#include <stdio.h>
#include <string.h>

void podium_message(podium_t *p, const char *cmd, uint32_t now) {
    if (!strcmp(cmd, "CLEAR")) { *p = (podium_t){0}; return; }
    char op[8], extra;
    unsigned version;
    int seconds;
    if (sscanf(cmd, "%7s %u %d %c", op, &version, &seconds, &extra) != 3 ||
        seconds > 172800 || seconds < -172800) return;
    podium_mode_t role = !strcmp(op, "UP") ? POD_UP : !strcmp(op, "SOON") ? POD_SOON :
                         !strcmp(op, "TIMER") ? POD_TIMER : POD_NONE;
    if (!role || !version || version < p->version) return;
    if (role != p->mode || version != p->version)
        *p = (podium_t){.mode=role, .version=version, .bucket=-1};
    p->target = now + (uint32_t)seconds * 1000u;
}

int podium_seconds(const podium_t *p, uint32_t now) {
    int32_t ms = (int32_t)(p->target - now);
    return ms / 1000 + (ms > 0 && ms % 1000 != 0);
}

bool podium_alert(podium_t *p, uint32_t now) {
    if (!p->mode) return false;
    int s = podium_seconds(p, now);
    int bucket = s <= 0 ? 5 : s <= 60 ? 4 : s <= 120 ? 3 : s <= 300 ? 2 : 1;
    if (bucket <= p->bucket) return false;
    p->bucket = bucket;
    p->flash_until = now + 6000;
    return true;
}

bool podium_active(const podium_t *p, uint32_t now, bool qa) {
    return p->mode == POD_TIMER || (p->mode == POD_UP && !qa) ||
        (p->mode == POD_SOON && !qa && (int32_t)(p->flash_until - now) > 0);
}

const char *podium_button(podium_t *p, bool released, bool plus, bool minus, bool qa) {
    if (!p->shown) return NULL;
    if (released) p->released = true;
    if (!p->released || plus == minus) return NULL;
    p->released = false;
    if (p->mode == POD_UP && plus) return "BEGIN";
    if (p->mode != POD_TIMER) return NULL;
    if (minus) return "FINISH";
    return qa ? "NEXT" : "QA";
}
