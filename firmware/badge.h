#pragma once
#include <stdbool.h>
#include <stdint.h>

// Host-testable policy. All times are monotonic milliseconds (esp_timer_get_time / 1000).
// Call on the badge event task, serialising BLE, touch, timer and IMU events.
typedef uint64_t ms_t;
typedef enum { COMPACT, TOUCH } Board;
typedef enum { SESSION, NETWORKING, QA } Mode;
typedef enum { NO_PEER, MULTIPLE_PEERS, FORMING, PAIRED, REQUESTED, INCOMING, CONNECTED, CANCELLED, SAVE_FAILED } Status;
typedef enum { NO_ACTION, TAP, ACCEPT, UNDO } Action;
typedef struct { uint8_t bytes[16]; } Uuid;
typedef struct {
    Uuid encounter;
    Uuid peer_assignment;
    Action action;
} Receipt;

// Return true only after durable local append. Transmit to the peer after success.
// The radio adapter must authenticate the peer, event, exact encounter and assignment.
typedef bool (*Persist)(void *context, const Receipt *receipt);
typedef struct {
    ms_t until, next_lift, window_start;
    uint8_t lifts;
    Board board;
} Display;

typedef struct {
    ms_t first, last;
    uint8_t count;
} Sample;
#define MAX_PEERS 512
typedef struct {
    Sample seen[MAX_PEERS]; // slot 0 is reserved. Map rotating IDs to stable event-local slots.
    ms_t boost_until, next_boost, last_peer, undo_until;
    uint16_t peer;
    Uuid encounter, peer_assignment;
    Action mine, theirs;
    bool incoming_allowed, remote_allows_incoming, save_failed, ambiguous;
    Persist persist;
    void *context;
} Network;

typedef struct {
    bool screen, imu_interrupt, ble_link, wifi, microphone, speaker;
    uint16_t scan_ms, scan_interval_ms, advertise_ms, heartbeat_ms;
} PowerPlan;

void display_wake(Display *d, ms_t now);
// Only the screen policy can see IMU data. Angle change from a calibrated hanging position.
void display_lift(Display *d, ms_t now, int tilt_degrees, unsigned steady_ms);
void network_init(Network *n, bool accept_incoming, Persist persist, void *context);
void network_observe(Network *n, ms_t now, uint16_t slot, int rssi_dbm);
uint16_t network_candidate(Network *n, ms_t now);
bool network_bind(Network *n, ms_t now, uint16_t slot, Uuid assignment, Uuid encounter, bool remote_allows_incoming);
void network_expire(Network *n, ms_t now);
Status network_status(const Network *n, ms_t now);
bool network_tap(Network *n, ms_t now);
bool network_receive(Network *n, ms_t now, Uuid assignment, Uuid encounter, Action action);
bool network_undo(Network *n, ms_t now);
PowerPlan power_plan(const Display *d, const Network *n, Mode mode, ms_t now, bool qa_recording, bool scheduled_sync);
