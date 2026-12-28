#pragma once
#include <stdbool.h>
#include <stdint.h>

// One provision lasts at most 24 hours. Use monotonic microseconds for
// deadlines and accumulated station time, including init and teardown.
typedef struct {
    int64_t begin, expires, wake, deadline, nap, started, active, recovery_until, awake_until;
    uint32_t attempts, faults, join_ms;
    unsigned rest, backoff;
    bool running, expected_poll;
} fleet_policy_t;

static inline void fleet_begin(fleet_policy_t *p, int64_t t, unsigned ttl, unsigned rest) {
    *p = (fleet_policy_t){.begin = t, .expires = t + (int64_t)ttl * 1000000, .rest = rest};
}

// The desk checks wall time. This second, independent cap limits radio use
// even when the desk or the original access point has disappeared.
static inline void fleet_recover(fleet_policy_t *p, int64_t t, uint32_t remaining_ms) {
    *p = (fleet_policy_t){.begin = t, .expires = t + (int64_t)remaining_ms * 1000,
                          .recovery_until = t + 90000000};
}

static inline bool fleet_recovery_done(const fleet_policy_t *p, int64_t t, bool pending, bool draining) {
    return t >= p->expires || t >= p->recovery_until || (!pending && !draining);
}

static inline void fleet_start(fleet_policy_t *p, int64_t t) {
    p->attempts++;
    p->running = true;
    p->started = t;
    p->deadline = t + 14000000;
}

static inline void fleet_stop(fleet_policy_t *p, int64_t t) {
    if (p->running) p->active += t - p->started;
    p->running = false;
    p->awake_until = 0;
    // Preserve a scheduled rest even when a Bluetooth session or Q&A
    // preempts the short transmit grace period.
    if (p->nap) p->expected_poll = true;
    int64_t wake = p->nap ? t + (int64_t)p->rest * 1000000 : t + 500000;
    if (p->wake < wake) p->wake = wake;
    p->nap = 0;
}

static inline void fleet_joined(fleet_policy_t *p, int64_t t) {
    p->join_ms = (uint32_t)((t - p->started) / 1000);
    // Listen continuously for ARP and the desk only on the first recovery
    // join. A silent association gets a second chance before the 90 s cap.
    if (p->recovery_until && p->attempts == 1) {
        p->awake_until = p->deadline = t + 8000000;
        return;
    }
    // After a scheduled rest we already have a poller. If DHCP succeeds
    // but communication does not resume, retry within the current Lease.
    // Never spin through short joins while the desk is absent.
    p->deadline = t + (p->expected_poll && p->backoff < 2 ? 4000000 : 40000000);
}

static inline bool fleet_sleep_due(const fleet_policy_t *p, int64_t t) {
    return p->awake_until && t >= p->awake_until;
}

static inline void fleet_answered(fleet_policy_t *p, int64_t t) {
    p->expected_poll = false;
    p->backoff = 0;
    p->deadline = t + 40000000;
    if (p->rest) p->nap = t + 500000;
}

static inline void fleet_retry(fleet_policy_t *p, int64_t t, uint32_t jitter) {
    p->faults++;
    p->wake = t + (1000000LL << p->backoff) + jitter % 1000000;
    if (p->backoff < 6) p->backoff++;
}

static inline uint32_t fleet_active_ms(const fleet_policy_t *p, int64_t t) {
    return (uint32_t)((p->active + (p->running ? t - p->started : 0)) / 1000);
}
