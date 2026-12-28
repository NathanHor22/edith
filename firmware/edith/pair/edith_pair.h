/*
 * Edith pairing engine (batches 05-09): portable C99, event driven, no radio,
 * no clock, no heap, no crypto. See README.md in this directory.
 *
 * The host (badge firmware or a simulator) owns the radio and the clock:
 *   - it gives every call the current monotonic time in milliseconds (wraps safely),
 *   - it opens/closes authenticated GATT links and passes received packets in,
 *   - it supplies callbacks to send packets, persist records durably, draw random bytes
 *     and show UI events.
 *
 * A connection is saved only when both wearers approved, both badges persisted the
 * receipt and each received the other's COMMIT. Anything less is reported as
 * PENDING (receipt stored, peer unconfirmed) or FAILED (nothing stored).
 */
#ifndef EDITH_PAIR_H
#define EDITH_PAIR_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define EDP_ID_LEN 16        /* event, assignment, nonce and encounter ids */
#define EDP_NAME_LEN 16      /* display name bytes on the wire (not NUL terminated) */
#define EDP_ADV_LEN 10       /* advertising payload: magic, version|flags, 8 opaque bytes */
#define EDP_ADV_ID_LEN 8
#define EDP_MAX_PACKET 69    /* largest GATT packet (HELLO). Needs ATT MTU >= 72 */
#define EDP_AGE_NONE 0xFFFFFFFFu
#define EDP_PROTO_VERSION 1

#ifndef EDP_MAX_SESSIONS
#define EDP_MAX_SESSIONS 6   /* concurrent links being negotiated */
#endif
#ifndef EDP_MAX_RECORDS
#define EDP_MAX_RECORDS 64   /* RAM cache of receipts for undo/revocation; journal is canonical */
#endif
#ifndef EDP_NONCE_RING
#define EDP_NONCE_RING 16    /* recently seen peer nonces, for replay rejection */
#endif

typedef enum {
    EDP_OK = 0,
    EDP_ERR_ARG = -1,
    EDP_ERR_FULL = -2,
    EDP_ERR_AUTH = -3,
    EDP_ERR_STATE = -4,
    EDP_ERR_STORAGE = -5,
    EDP_ERR_EXPIRED = -6,
    EDP_ERR_NOT_FOUND = -7,
    EDP_ERR_PROTO = -8
} edp_err_t;

/* ---- wire format ------------------------------------------------------- */

typedef enum {
    EDP_MSG_HELLO = 1,       /* ids, fresh nonce, intent flags, consent version, name */
    EDP_MSG_PROBE = 2,       /* timing probe (dink path) */
    EDP_MSG_PROBE_REPLY = 3, /* echo seq + local impact age */
    EDP_MSG_APPROVE = 4,     /* arg = EDP_METHOD_* */
    EDP_MSG_ABSTAIN = 5,     /* arg = EDP_ABSTAIN_* */
    EDP_MSG_COMMIT = 6,      /* sender has durably saved the receipt */
    EDP_MSG_UNDO = 7,        /* sender revoked (persisted) the encounter */
    EDP_MSG_ABORT = 8        /* arg = EDP_REASON_* */
} edp_msg_type_t;

#define EDP_HELLO_INTENT 0x01 /* wearer acted: fresh impact or Meet button */
#define EDP_HELLO_DINK 0x02   /* fresh impact and bump suggestions enabled */

#define EDP_ADV_FLAG_INTENT 0x01 /* advertise "ready to meet now" so peers connect */

enum { EDP_METHOD_MANUAL = 1, EDP_METHOD_DINK = 2 };
enum { EDP_ABSTAIN_AMBIGUOUS = 1, EDP_ABSTAIN_NO_MATCH = 2 };

typedef struct {
    uint8_t type;               /* edp_msg_type_t */
    uint8_t flags;              /* HELLO */
    uint16_t consent;           /* HELLO */
    uint8_t event[EDP_ID_LEN];  /* HELLO */
    uint8_t assignment[EDP_ID_LEN]; /* HELLO */
    uint8_t nonce[EDP_ID_LEN];  /* HELLO */
    char name[EDP_NAME_LEN + 1];/* HELLO, NUL terminated after decode */
    uint8_t enc[EDP_ID_LEN];    /* every message except HELLO */
    uint8_t seq;                /* PROBE, PROBE_REPLY */
    uint8_t arg;                /* APPROVE, ABSTAIN, ABORT */
    uint32_t age_ms;            /* PROBE_REPLY, EDP_AGE_NONE when no fresh impact */
} edp_msg_t;

/* Returns bytes written (0 on bad type / short buffer). */
size_t edp_encode(const edp_msg_t *m, uint8_t *buf, size_t cap);
/* Strict: exact length per type, known version. */
edp_err_t edp_decode(const uint8_t *buf, size_t len, edp_msg_t *m);
/* Advertising payload carries no identity: only flags and a random rotating id. */
edp_err_t edp_adv_decode(const uint8_t *buf, size_t len, uint8_t *flags, uint8_t id[EDP_ADV_ID_LEN]);

/* ---- records and UI events -------------------------------------------- */

typedef enum { EDP_REC_PENDING = 1, EDP_REC_CONFIRMED = 2, EDP_REC_REVOKED = 3 } edp_rec_status_t;

/* A receipt. Persist all fields; the backend matches the two receipts by encounter. */
typedef struct {
    uint8_t event[EDP_ID_LEN];
    uint8_t self[EDP_ID_LEN];
    uint8_t peer[EDP_ID_LEN];
    uint8_t encounter[EDP_ID_LEN];
    uint16_t consent;
    uint8_t method;   /* EDP_METHOD_* */
    uint8_t status;   /* edp_rec_status_t; a later REVOKED always wins */
    char peer_name[EDP_NAME_LEN + 1];
} edp_record_t;

typedef enum {
    EDP_REASON_NONE = 0,
    EDP_REASON_TIMEOUT,
    EDP_REASON_LINK_LOST,
    EDP_REASON_WRONG_EVENT,
    EDP_REASON_AUTH,
    EDP_REASON_REPLAY,
    EDP_REASON_NO_INTENT,
    EDP_REASON_NO_MATCH,
    EDP_REASON_CONSENT,
    EDP_REASON_STORAGE,
    EDP_REASON_REJECTED,
    EDP_REASON_PEER_ABORT,
    EDP_REASON_DUPLICATE,
    EDP_REASON_PROTO
} edp_reason_t;

typedef enum {
    EDP_EV_CONFIRM = 1,  /* show peer_name + code, ask wearer; then edp_approve/edp_reject */
    EDP_EV_SAVED,        /* success: show peer_name, offer undo for cfg.undo_ms */
    EDP_EV_PENDING,      /* receipt stored, peer did not confirm: say "pending", never success */
    EDP_EV_FAILED,       /* nothing saved; if !shown the UI should stay silent */
    EDP_EV_UNDONE,       /* local undo persisted */
    EDP_EV_PEER_UNDID    /* peer revoked; persisted locally (reason STORAGE if write failed) */
} edp_event_type_t;

typedef struct {
    uint8_t type;        /* edp_event_type_t */
    uint8_t reason;      /* edp_reason_t */
    bool shown;          /* FAILED: whether the wearer had seen a prompt for this session */
    bool repeat;         /* SAVED/PENDING: a previous unrevoked record with this peer existed */
    bool bump_hint;      /* CONFIRM: a unique timely bump suggests this peer */
    uint16_t code;       /* CONFIRM/SAVED: 4-digit code derived from the encounter, both sides equal */
    uint32_t link;
    uint8_t peer[EDP_ID_LEN];
    char peer_name[EDP_NAME_LEN + 1];
} edp_event_t;

/* ---- configuration ----------------------------------------------------- */

typedef struct {
    uint8_t event_id[EDP_ID_LEN];      /* provisioned */
    uint8_t assignment_id[EDP_ID_LEN]; /* provisioned */
    char name[EDP_NAME_LEN + 1];       /* shown to the peer over the authenticated link only */
    uint16_t consent_version;
    bool bump_suggestions;             /* opt in to timing hints, always require approval */

    uint32_t adv_rotate_ms, hello_timeout_ms, confirm_timeout_ms, commit_timeout_ms;
    uint32_t intent_ms;       /* Meet button keeps intent this long */
    uint32_t impact_fresh_ms; /* an impact counts as intent this long */
    uint32_t dink_window_ms;  /* max corrected impact difference */
    uint32_t dink_settle_ms;  /* wait after impact before deciding uniqueness */
    uint32_t max_rtt_ms;      /* slower probes cannot prove timing: fall back to manual */
    uint32_t undo_ms;

    void *ctx;
    /* Required. Queue one packet on the link; false if the link cannot take it. */
    bool (*send)(void *ctx, uint32_t link, const uint8_t *buf, size_t len);
    /* Required. Fill with cryptographically secure random bytes (esp_fill_random). */
    void (*random)(void *ctx, uint8_t *buf, size_t len);
    /* Durable write. Return true only after the record is committed (fsync/journal).
       NULL means no storage: nothing can ever be saved. */
    bool (*save)(void *ctx, const edp_record_t *rec);
    /* Optional. Used only for links opened without an authenticated peer id.
       Return true only if the link's credential proves this event + assignment. */
    bool (*authenticate)(void *ctx, uint32_t link, const uint8_t event[EDP_ID_LEN],
                         const uint8_t assignment[EDP_ID_LEN]);
    void (*notify)(void *ctx, const edp_event_t *ev);  /* optional UI sink */
    void (*close_link)(void *ctx, uint32_t link);      /* optional: engine is done with link */
} edp_config_t;

/* ---- engine state (treat as opaque; public only for static allocation) -- */

typedef struct {
    uint8_t state, mine, peer, peer_flags, my_flags, probe_seq;
    bool used, auth_fixed, have_enc, dink, decided, probe_done, probe_match, slow, shown, saved, repeat, bump_hint;
    uint32_t link, deadline, probe_sent;
    uint8_t auth_peer[EDP_ID_LEN], nonce[EDP_ID_LEN], enc[EDP_ID_LEN], peer_id[EDP_ID_LEN];
    char peer_name[EDP_NAME_LEN + 1];
} edp_session_t;

typedef struct {
    edp_record_t rec;
    bool used, live, undoable;
    uint32_t link, saved_at;
} edp_slot_t;

typedef struct {
    edp_config_t cfg;
    edp_session_t s[EDP_MAX_SESSIONS];
    edp_slot_t r[EDP_MAX_RECORDS];
    uint8_t seen[EDP_NONCE_RING][EDP_ID_LEN];
    uint8_t seen_next;
    bool have_impact, have_button, have_adv;
    uint32_t impact_at, button_at, adv_at, impact_matches;
    uint8_t adv_id[EDP_ADV_ID_LEN];
} edp_engine_t;

/* ---- API --------------------------------------------------------------- */

void edp_config_defaults(edp_config_t *cfg);   /* zeroes, then sets the timings */
edp_err_t edp_init(edp_engine_t *e, const edp_config_t *cfg);
/* At boot, feed back journal records (latest status per encounter). Not undoable. */
edp_err_t edp_restore(edp_engine_t *e, const edp_record_t *rec);

void edp_impact(edp_engine_t *e, uint32_t now);      /* accelerometer detected a dink */
void edp_meet_button(edp_engine_t *e, uint32_t now); /* wearer explicitly asked to meet */
/* Fill the 10-byte advertising payload; rotates the opaque id every adv_rotate_ms. */
void edp_advert(edp_engine_t *e, uint32_t now, uint8_t out[EDP_ADV_LEN]);

/* Call after the GATT link is up. auth_peer = assignment proven by BLE pairing with an
   event credential, or NULL to require cfg.authenticate. Sends HELLO. */
edp_err_t edp_link_open(edp_engine_t *e, uint32_t now, uint32_t link, const uint8_t *auth_peer);
edp_err_t edp_link_rx(edp_engine_t *e, uint32_t now, uint32_t link, const uint8_t *buf, size_t len);
void edp_link_closed(edp_engine_t *e, uint32_t now, uint32_t link);
void edp_tick(edp_engine_t *e, uint32_t now);        /* call every 20-50 ms while active */

edp_err_t edp_approve(edp_engine_t *e, uint32_t now, uint32_t link); /* after EDP_EV_CONFIRM */
edp_err_t edp_reject(edp_engine_t *e, uint32_t now, uint32_t link);
/* Revoke the latest record with this peer (within undo_ms of SAVED/PENDING). */
edp_err_t edp_undo(edp_engine_t *e, uint32_t now, const uint8_t peer[EDP_ID_LEN]);

/* True while any session is negotiating (keep the radio boosted / tick running). */
bool edp_busy(const edp_engine_t *e);
uint16_t edp_code(const uint8_t enc[EDP_ID_LEN]);

#ifdef __cplusplus
}
#endif
#endif
