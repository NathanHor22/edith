#include "badge.h"
#include <string.h>

// Pilot values. Tune with the actual enclosure, worn in a busy room.
#define MIN_RSSI_DBM (-64)
#define PEER_TIMEOUT 6000
#define EVIDENCE_WINDOW 8000

static bool equal(Uuid a, Uuid b) {
    return memcmp(a.bytes, b.bytes, sizeof a.bytes) == 0;
}

void display_wake(Display *d, ms_t now) {
    d->until = now + 6000;
}

void display_lift(Display *d, ms_t now, int tilt_degrees, unsigned steady_ms) {
    if (d->board != COMPACT || now < d->until || now < d->next_lift) return;
    if (tilt_degrees < 45 || tilt_degrees > 125 || steady_ms < 300) return;
    if (now - d->window_start >= 3600000) {
        d->window_start = now;
        d->lifts = 0;
    }
    if (d->lifts >= 24) return;
    ++d->lifts;
    d->next_lift = now + 30000;
    display_wake(d, now);
}

void network_init(Network *n, bool accept_incoming, Persist persist, void *context) {
    memset(n, 0, sizeof *n);
    n->incoming_allowed = accept_incoming;
    n->persist = persist;
    n->context = context;
}

void network_observe(Network *n, ms_t now, uint16_t slot, int rssi_dbm) {
    // Called only for fresh advertisements with recognised event IDs, during breaks.
    if (n->peer || !slot || slot >= MAX_PEERS || rssi_dbm < MIN_RSSI_DBM || rssi_dbm >= 0) return;
    Sample *s = &n->seen[slot];
    if (s->count && now - s->last < 250) return; // ignore repeated scan callbacks
    if (!s->count || now - s->first > EVIDENCE_WINDOW) {
        s->first = now;
        s->count = 0;
    }
    s->last = now;
    if (s->count < 3) ++s->count;
    if (now >= n->next_boost) {
        n->boost_until = now + 4000;
        n->next_boost = now + 30000;
    }
}

uint16_t network_candidate(Network *n, ms_t now) {
    if (n->peer) return 0; // never switch partners underneath an active card
    uint16_t choice = 0;
    n->ambiguous = false;
    for (uint16_t i = 1; i < MAX_PEERS; ++i) {
        const Sample *s = &n->seen[i];
        if (s->count < 3 || now - s->first > EVIDENCE_WINDOW || now - s->last > 3000) continue;
        if (choice) {
            n->ambiguous = true;
            return 0;
        }
        choice = i;
    }
    return choice;
}

bool network_bind(Network *n, ms_t now, uint16_t slot, Uuid assignment, Uuid encounter, bool remote_allows_incoming) {
    const Uuid empty = {{0}};
    if (!slot || equal(assignment,empty) || equal(encounter,empty) ||
        network_candidate(n,now) != slot) return false;
    n->peer = slot;
    n->encounter = encounter;
    n->peer_assignment = assignment;
    n->remote_allows_incoming = remote_allows_incoming;
    n->last_peer = now;
    return true;
}

static bool live(const Network *n, ms_t now) {
    return n->peer && now - n->last_peer < PEER_TIMEOUT;
}

void network_expire(Network *n, ms_t now) {
    if (n->peer && !live(n,now) && now >= n->undo_until) {
        // This clears RAM only. The persistent outbox has an independent lifetime.
        network_init(n, n->incoming_allowed, n->persist, n->context);
    }
}

Status network_status(const Network *n, ms_t now) {
    if (n->mine == UNDO || n->theirs == UNDO) return CANCELLED;
    if (n->save_failed) return SAVE_FAILED;
    if (n->mine && n->theirs && (n->mine == TAP || n->theirs == TAP)) return CONNECTED;
    if (!live(n,now)) return n->ambiguous ? MULTIPLE_PEERS : NO_PEER;
    if (n->mine) return REQUESTED;
    if (n->theirs == TAP) return INCOMING;
    return PAIRED;
}

static bool commit(Network *n, ms_t now, Action action) {
    Receipt r = { n->encounter, n->peer_assignment, action };
    if (!n->persist || !n->persist(n->context, &r)) {
        n->save_failed = true;
        return false;
    }
    n->mine = action;
    n->save_failed = false;
    n->undo_until = action == UNDO ? 0 : now + 30000;
    return true;
}

bool network_tap(Network *n, ms_t now) {
    // Only the explicit middle-button or labelled touch handler may call this.
    if (!live(n,now) || n->mine || n->theirs == UNDO) return false;
    return commit(n,now,TAP);
}

bool network_receive(Network *n, ms_t now, Uuid assignment, Uuid encounter, Action action) {
    if (!live(n,now) || !equal(assignment,n->peer_assignment) || !equal(encounter,n->encounter)) return false;
    if (action == ACCEPT && (!n->remote_allows_incoming || n->mine != TAP)) return false;
    if (action != NO_ACTION && action != ACCEPT && action != TAP && action != UNDO) return false;
    n->last_peer = now;
    if (action == NO_ACTION) return true; // authenticated Bluetooth keepalive
    if (n->theirs == UNDO || n->mine == UNDO) return false;
    if (action == UNDO) {
        n->theirs = UNDO;
        n->undo_until = 0;
        return true;
    }
    if (n->theirs != TAP) n->theirs = action;
    if (action == TAP && n->incoming_allowed && !n->mine) return commit(n,now,ACCEPT);
    return true;
}

bool network_undo(Network *n, ms_t now) {
    if (!n->mine || n->mine == UNDO || now >= n->undo_until) return false;
    return commit(n,now,UNDO);
}

PowerPlan power_plan(const Display *d, const Network *n, Mode mode, ms_t now, bool qa_recording, bool scheduled_sync) {
    PowerPlan p = {0};
    p.microphone = mode == QA && qa_recording;
    p.screen = p.microphone || now < d->until;
    p.imu_interrupt = d->board == COMPACT && !p.screen && now >= d->next_lift &&
                      (d->lifts < 24 || now - d->window_start >= 3600000);
    p.wifi = mode != NETWORKING || scheduled_sync;
    p.heartbeat_ms = mode == NETWORKING ? 0 : 5000;
    if (mode == NETWORKING) {
        p.ble_link = live(n,now);
        if (!n->peer) {
            p.advertise_ms = 500;
            p.scan_interval_ms = 500;
            p.scan_ms = now < n->boost_until ? 300 : 100;
        }
    }
    return p;
}
