#include "agenda.h"
#include <stdio.h>
#include <string.h>

static session_t schedule[AGENDA_LIMIT], draft[AGENDA_LIMIT];
static unsigned count, expected, received;
static uint32_t loading_at, visible_until, next_alert_check;
static char batch[13];
static const session_t *current, *upcoming;
static bool managed, confirmed, offline;

void agenda_managed(bool running) {
    managed = true;
    confirmed = running;
    offline = false;
}
void agenda_disconnect(void) {
    if (managed) { confirmed = false; offline = true; }
}
bool agenda_online(void) { return !offline; }

const session_t *agenda_scroll(uint32_t now, int direction) {
    if (!current || !count) return NULL;
    int idx = (int)(current - schedule);
    if (direction < 0) {
        if (!idx || (!managed && (int32_t)(schedule[idx-1].end - now) <= 0))
            return current = NULL;
        --idx;
    } else if (direction > 0 && idx + 1 < (int)count) ++idx;
    current = &schedule[idx];
    next_alert_check = visible_until = now + 15000;
    return current;
}

void agenda_clear(void) {
    memset(schedule, 0, sizeof schedule);
    memset(draft, 0, sizeof draft);
    current = NULL;
    count = received = expected = 0;
    managed = confirmed = offline = false;
    batch[0] = 0;
}

static bool valid_label(const char *s) {
    return s[0] && s[0] != ' ' &&
        !s[strspn(s, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -&/")];
}

static unsigned decimal(const char *p, unsigned length) {
    unsigned n = 0;
    while (length--) n = 10 * n + (unsigned)(*p++ - '0');
    return n;
}

bool agenda_receive(const char *row, uint32_t now) {
    // Fixed-width decimal fields keep out signs, overflow and trailing data.
    session_t next = {0};
    if (strspn(row, "0123456789abcdef") != 12 || row[12] != ' ') return false;
    const char *digits = row + 13;
    if (strspn(digits, "0123456789") != 19 || digits[19] != '|') return false;
    const char *title = digits + 20, *sep = strchr(title, '|');
    if (!sep || (size_t)(sep-title) >= sizeof next.title || strlen(sep+1) >= sizeof next.room)
        return false;
    memcpy(next.title, title, (size_t)(sep-title));
    memcpy(next.room, sep+1, strlen(sep+1));
    if (!valid_label(next.title) || !valid_label(next.room)) return false;
    unsigned index = decimal(digits,2), total = decimal(digits+2,2);
    unsigned offset = decimal(digits+4,6), seconds = decimal(digits+10,5);
    unsigned hour = decimal(digits+15,2), minute = decimal(digits+17,2);
    if (!total || total > AGENDA_LIMIT || index >= total || offset > 172800 ||
        !seconds || seconds > 86400 || hour > 23 || minute > 59) return false;
    if (!index) {
        received = 0;
        expected = total;
        memcpy(batch, row, 12);
        loading_at = now;
    }
    if (index != received || total != expected || memcmp(batch, row, 12) || now - loading_at > 60000)
        return false;
    next.start = loading_at + (offset - 86400u) * 1000u;
    next.end = next.start + seconds * 1000u;
    if (index && (int32_t)(next.start - draft[index - 1].end) < 0) return false;
    snprintf(next.time, sizeof next.time, "%.2s:%.2s", digits + 15, digits + 17);
    draft[received++] = next;
    if (received == expected) {
        // Match only unambiguous titles. Rebroadcasting the same plan must
        // not ring the five-minute reminder again on every reconnect.
        for (unsigned i = 0; i < received; ++i) {
            session_t *entry = &draft[i], *old = NULL;
            unsigned hits = 0;
            for (unsigned j = 0; j < count; ++j)
                if (!strcmp(entry->title, schedule[j].title)) { old = &schedule[j]; ++hits; }
            for (unsigned j = 0; j < received; ++j)
                if (i != j && !strcmp(entry->title, draft[j].title)) ++hits;
            if (hits != 1 || !old) continue;
            if (strcmp(entry->time, old->time) || strcmp(entry->room, old->room))
                entry->moved = true;
            else {
                entry->warned = old->warned;
                entry->started = old->started;
                entry->moved = old->moved;
            }
        }
        memcpy(schedule, draft, sizeof schedule);
        count = received;
        managed = confirmed = offline = false;
        next_alert_check = now;
        current = NULL;
        received = expected = 0;
    }
    return true;
}

bool agenda_started(const session_t *item, uint32_t now) {
    if (managed) return confirmed && item == schedule;
    return (int32_t)(now - item->start) >= 0;
}

bool agenda_available(uint32_t now) {
    return count && (managed || (int32_t)(schedule[count - 1].end - now) > 0);
}

bool agenda_next(const session_t *item) { return item == upcoming; }
bool agenda_has_next(const session_t *item) {
    return count && item == current && item != &schedule[count-1];
}

const session_t *agenda_view(uint32_t now, bool free, bool tap, bool *wake) {
    *wake = false;
    if (!free) {
        current = NULL;
        return NULL;
    }
    if (current && ((int32_t)(now - visible_until) >= 0 || (!managed && (int32_t)(now - current->end) >= 0)))
        current = NULL;
    // Still expire the visible card on time. An explicit tap bypasses the cache.
    if (!agenda_available(now) || (!tap && (int32_t)(now - next_alert_check) < 0))
        return current;
    next_alert_check = schedule[count - 1].end;
    upcoming = NULL;
    for (unsigned i = 0; i < count; ++i) {
        if (!agenda_started(&schedule[i], now)) { upcoming = &schedule[i]; break; }
    }
    session_t *choice = NULL;
    for (unsigned i = 0; i < count; ++i) {
        session_t *item = &schedule[i];
        if (!managed && (int32_t)(now - item->end) >= 0) continue;
        bool started = agenda_started(item, now);
        bool due = started ? !item->started && (managed || now - item->start < 60000u) :
                   !item->warned && item->start - now <= 300000u;
        if (due && !offline) {
            next_alert_check = now; // another reminder may also be due
            item->warned = true;
            item->started = started;
            *wake = true;
            choice = item;
            break;
        }
        choice = item;
        if (tap) break;
        if (!started) {
            next_alert_check = item->warned ? item->start : item->start - 300000u;
            break;
        }
    }
    if (choice && (tap || *wake)) {
        current = choice;
        visible_until = now + 6000;
        if (tap) next_alert_check = visible_until;
        *wake = true;
    }
    return current;
}
