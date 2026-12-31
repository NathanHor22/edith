
#include "conversation.h"
#include <stdio.h>
#include <string.h>

static void end(memory_t *m, const char *reason) {
    unsigned key = m->key;
    *m = (memory_t){.ready=m->ready, .paired=m->paired};
    if (key && reason) snprintf(m->event, sizeof m->event, "%s %u", reason, key);
}

void memory_drop(memory_t *m) { end(m, "DROP"); }

void memory_command(memory_t *m, uint64_t now, const char *cmd) {
    if (!strcmp(cmd, "MEMREADY")) { m->ready = true; return; }
    if (!strcmp(cmd, "MEMOFF") || !strcmp(cmd, "OPEN") || !strcmp(cmd, "LIVEONLY") ||
        !strcmp(cmd, "CLOSE")) { *m = (memory_t){0}; return; }
    if (!m->paired || !m->ready) return;
    unsigned key;
    char op[8], extra;
    if (sscanf(cmd, "%7s %u %c", op, &key, &extra) != 2 || !key) return;
    if (!strcmp(op, "LIGHT") && !m->key && now < m->until) {
        m->key = key;
        m->until = now + 180000;
    } else if (key == m->key) {
        if (!strcmp(op, "DARK")) end(m, NULL);
        else if ((!strcmp(op, "LISTEN") || (!strcmp(op, "LEASE") && m->listen)) &&
                 m->shown && now < m->until && (!m->listen || now < m->lease)) {
            m->listen = true;
            m->lease = now + 1250;
        }
    }
}

void memory_step(memory_t *m, uint64_t now, bool linked, bool saved, bool stop,
                 const char *peer, const char *encounter) {
    if (!m->ready) return;
    if (!linked && !saved) {
        if (m->key || m->until) memory_drop(m);
        return;
    }
    if (!m->paired && linked && peer && encounter && strlen(peer)==32 && strlen(encounter)==32) {
        m->paired = true;
        m->until = now + 5000;
        snprintf(m->event, sizeof m->event, "PAIRED %s %s", peer, encounter);
    }
    if (!m->key) return;
    if (stop || now >= m->until || (m->listen && now >= m->lease)) {
        end(m, (saved && m->saved && stop) ? "END" : "DROP");
    } else if (saved && !m->saved) {
        m->saved = true;
        snprintf(m->event, sizeof m->event, "SAVED %u", m->key);
    }
}

void memory_drawn(memory_t *m, uint64_t now, bool visible) {
    if (!m->key) return;
    if (!visible) { memory_drop(m); return; }
    m->shown = true;
    if (!m->event[0] && now >= m->pulse) {
        snprintf(m->event, sizeof m->event, "LIT %u", m->key);
        m->pulse = now + 450;
    }
}
