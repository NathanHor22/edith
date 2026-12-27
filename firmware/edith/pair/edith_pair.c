/* Edith pairing engine. See edith_pair.h and README.md. */
#include "edith_pair.h"

#include <string.h>

enum { S_HELLO = 1, S_DECIDE, S_CONFIRM, S_COMMIT };

#define ADV_MAGIC 0xEDu
#define HDR 2u
#define LEN_HELLO (HDR + 1u + 2u + 3u * EDP_ID_LEN + EDP_NAME_LEN)
#define LEN_ENC (HDR + EDP_ID_LEN)

/* ---- small helpers ----------------------------------------------------- */

static bool elapsed(uint32_t now, uint32_t since, uint32_t ms) { return (uint32_t)(now - since) >= ms; }
static bool due(uint32_t now, uint32_t deadline) { return (int32_t)(now - deadline) >= 0; }
static bool id_eq(const uint8_t *a, const uint8_t *b) { return memcmp(a, b, EDP_ID_LEN) == 0; }
static bool id_zero(const uint8_t *a)
{
    uint8_t acc = 0;
    for (size_t i = 0; i < EDP_ID_LEN; i++) acc |= a[i];
    return acc == 0;
}
static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void copy_name(char *dst, const char *src)
{
    size_t n = 0;
    while (n < EDP_NAME_LEN && src[n]) n++;
    memcpy(dst, src, n);
    memset(dst + n, 0, EDP_NAME_LEN + 1 - n);
}

uint16_t edp_code(const uint8_t enc[EDP_ID_LEN])
{
    uint32_t v = (uint32_t)enc[0] | ((uint32_t)enc[1] << 8) | ((uint32_t)enc[2] << 16);
    return (uint16_t)(v % 10000u);
}

/* ---- codec ------------------------------------------------------------- */

static size_t msg_len(uint8_t type)
{
    switch (type) {
    case EDP_MSG_HELLO: return LEN_HELLO;
    case EDP_MSG_PROBE: return LEN_ENC + 1;
    case EDP_MSG_PROBE_REPLY: return LEN_ENC + 1 + 4;
    case EDP_MSG_APPROVE: case EDP_MSG_ABSTAIN: case EDP_MSG_ABORT: return LEN_ENC + 1;
    case EDP_MSG_COMMIT: case EDP_MSG_UNDO: return LEN_ENC;
    default: return 0;
    }
}

size_t edp_encode(const edp_msg_t *m, uint8_t *buf, size_t cap)
{
    size_t n = m ? msg_len(m->type) : 0;
    if (!n || !buf || cap < n) return 0;
    buf[0] = EDP_PROTO_VERSION;
    buf[1] = m->type;
    if (m->type == EDP_MSG_HELLO) {
        uint8_t *p = buf + HDR;
        size_t nl = 0;
        *p++ = m->flags;
        *p++ = (uint8_t)m->consent; *p++ = (uint8_t)(m->consent >> 8);
        memcpy(p, m->event, EDP_ID_LEN); p += EDP_ID_LEN;
        memcpy(p, m->assignment, EDP_ID_LEN); p += EDP_ID_LEN;
        memcpy(p, m->nonce, EDP_ID_LEN); p += EDP_ID_LEN;
        while (nl < EDP_NAME_LEN && m->name[nl]) nl++;
        memset(p, 0, EDP_NAME_LEN);
        memcpy(p, m->name, nl);
        return n;
    }
    memcpy(buf + HDR, m->enc, EDP_ID_LEN);
    if (m->type == EDP_MSG_PROBE || m->type == EDP_MSG_PROBE_REPLY) buf[LEN_ENC] = m->seq;
    else if (n > LEN_ENC) buf[LEN_ENC] = m->arg;
    if (m->type == EDP_MSG_PROBE_REPLY) put32(buf + LEN_ENC + 1, m->age_ms);
    return n;
}

edp_err_t edp_decode(const uint8_t *buf, size_t len, edp_msg_t *m)
{
    if (!buf || !m || len < HDR || buf[0] != EDP_PROTO_VERSION) return EDP_ERR_PROTO;
    if (!msg_len(buf[1]) || len != msg_len(buf[1])) return EDP_ERR_PROTO;
    memset(m, 0, sizeof *m);
    m->type = buf[1];
    if (m->type == EDP_MSG_HELLO) {
        const uint8_t *p = buf + HDR;
        m->flags = *p++;
        m->consent = (uint16_t)(p[0] | (p[1] << 8)); p += 2;
        memcpy(m->event, p, EDP_ID_LEN); p += EDP_ID_LEN;
        memcpy(m->assignment, p, EDP_ID_LEN); p += EDP_ID_LEN;
        memcpy(m->nonce, p, EDP_ID_LEN); p += EDP_ID_LEN;
        memcpy(m->name, p, EDP_NAME_LEN);
        return EDP_OK;
    }
    memcpy(m->enc, buf + HDR, EDP_ID_LEN);
    if (m->type == EDP_MSG_PROBE || m->type == EDP_MSG_PROBE_REPLY) m->seq = buf[LEN_ENC];
    else if (len > LEN_ENC) m->arg = buf[LEN_ENC];
    if (m->type == EDP_MSG_PROBE_REPLY) m->age_ms = get32(buf + LEN_ENC + 1);
    return EDP_OK;
}

edp_err_t edp_adv_decode(const uint8_t *buf, size_t len, uint8_t *flags, uint8_t id[EDP_ADV_ID_LEN])
{
    if (!buf || len != EDP_ADV_LEN || buf[0] != ADV_MAGIC || (buf[1] >> 4) != EDP_PROTO_VERSION)
        return EDP_ERR_PROTO;
    if (flags) *flags = (uint8_t)(buf[1] & 0x0F);
    if (id) memcpy(id, buf + 2, EDP_ADV_ID_LEN);
    return EDP_OK;
}

/* ---- engine internals -------------------------------------------------- */

static void notify(edp_engine_t *e, const edp_session_t *s, uint8_t type, uint8_t reason)
{
    edp_event_t ev;
    if (!e->cfg.notify) return;
    memset(&ev, 0, sizeof ev);
    ev.type = type;
    ev.reason = reason;
    if (s) {
        ev.shown = s->shown;
        ev.repeat = s->repeat;
        ev.link = s->link;
        memcpy(ev.peer, s->peer_id, EDP_ID_LEN);
        copy_name(ev.peer_name, s->peer_name);
        if (s->have_enc) ev.code = edp_code(s->enc);
    }
    e->cfg.notify(e->cfg.ctx, &ev);
}

static void notify_slot(edp_engine_t *e, const edp_slot_t *r, uint8_t type, uint8_t reason)
{
    edp_event_t ev;
    if (!e->cfg.notify) return;
    memset(&ev, 0, sizeof ev);
    ev.type = type;
    ev.reason = reason;
    ev.link = r->link;
    ev.code = edp_code(r->rec.encounter);
    memcpy(ev.peer, r->rec.peer, EDP_ID_LEN);
    copy_name(ev.peer_name, r->rec.peer_name);
    e->cfg.notify(e->cfg.ctx, &ev);
}

static bool send_msg(edp_engine_t *e, uint32_t link, const edp_msg_t *m)
{
    uint8_t buf[EDP_MAX_PACKET];
    size_t n = edp_encode(m, buf, sizeof buf);
    return n && e->cfg.send(e->cfg.ctx, link, buf, n);
}

static bool send_enc(edp_engine_t *e, const edp_session_t *s, uint8_t type, uint8_t arg)
{
    edp_msg_t m;
    memset(&m, 0, sizeof m);
    m.type = type;
    m.arg = arg;
    memcpy(m.enc, s->enc, EDP_ID_LEN);
    return send_msg(e, s->link, &m);
}

static bool impact_fresh(const edp_engine_t *e, uint32_t now)
{
    return e->have_impact && !elapsed(now, e->impact_at, e->cfg.impact_fresh_ms);
}

static uint8_t hello_flags(const edp_engine_t *e, uint32_t now)
{
    uint8_t f = 0;
    bool imp = impact_fresh(e, now);
    if (imp || (e->have_button && !elapsed(now, e->button_at, e->cfg.intent_ms))) f |= EDP_HELLO_INTENT;
    if (imp && e->cfg.auto_dink) f |= EDP_HELLO_DINK;
    return f;
}

static edp_session_t *by_link(edp_engine_t *e, uint32_t link)
{
    for (int i = 0; i < EDP_MAX_SESSIONS; i++)
        if (e->s[i].used && e->s[i].link == link) return &e->s[i];
    return NULL;
}

static edp_slot_t *slot_by_peer(edp_engine_t *e, const uint8_t *peer)
{
    for (int i = 0; i < EDP_MAX_RECORDS; i++)
        if (e->r[i].used && id_eq(e->r[i].rec.peer, peer)) return &e->r[i];
    return NULL;
}

static edp_slot_t *slot_by_enc(edp_engine_t *e, const uint8_t *enc)
{
    for (int i = 0; i < EDP_MAX_RECORDS; i++)
        if (e->r[i].used && id_eq(e->r[i].rec.encounter, enc)) return &e->r[i];
    return NULL;
}

/* One cached slot per peer (latest encounter). Evict a non-undoable slot when full. */
static edp_slot_t *slot_for(edp_engine_t *e, const uint8_t *peer)
{
    edp_slot_t *r = slot_by_peer(e, peer);
    int i;
    if (r) return r;
    for (i = 0; i < EDP_MAX_RECORDS; i++) if (!e->r[i].used) return &e->r[i];
    for (i = 0; i < EDP_MAX_RECORDS; i++) if (!e->r[i].live && !e->r[i].undoable) return &e->r[i];
    return NULL;  /* never evict a live encounter or its undo window */
}

static void end_session(edp_engine_t *e, edp_session_t *s, uint8_t reason, bool send_abort, bool close)
{
    uint32_t link = s->link;
    if (send_abort && s->have_enc) send_enc(e, s, EDP_MSG_ABORT, reason);
    notify(e, s, s->saved ? EDP_EV_PENDING : EDP_EV_FAILED, reason);
    memset(s, 0, sizeof *s);
    if (close && e->cfg.close_link) e->cfg.close_link(e->cfg.ctx, link);
}

static void go_manual(edp_engine_t *e, edp_session_t *s, uint32_t now)
{
    s->manual = true;
    s->decided = true;
    if (s->mine == EDP_METHOD_DINK) s->mine = 0;
    if (s->peer == EDP_METHOD_DINK) s->peer = 0;
    s->state = S_CONFIRM;
    s->deadline = now + e->cfg.confirm_timeout_ms;
    if (!s->shown) {
        s->shown = true;
        notify(e, s, EDP_EV_CONFIRM, EDP_REASON_NONE);
    }
}

static void fill_record(const edp_engine_t *e, const edp_session_t *s, edp_record_t *rec, uint8_t status)
{
    memset(rec, 0, sizeof *rec);
    memcpy(rec->event, e->cfg.event_id, EDP_ID_LEN);
    memcpy(rec->self, e->cfg.assignment_id, EDP_ID_LEN);
    memcpy(rec->peer, s->peer_id, EDP_ID_LEN);
    memcpy(rec->encounter, s->enc, EDP_ID_LEN);
    rec->consent = e->cfg.consent_version;
    rec->method = s->mine;
    rec->status = status;
    copy_name(rec->peer_name, s->peer_name);
}

/* Both approvals by the same method -> persist, then COMMIT. Storage failure aborts. */
static void try_commit(edp_engine_t *e, edp_session_t *s, uint32_t now)
{
    edp_record_t rec;
    edp_slot_t *r;
    if (s->saved || !s->mine || s->mine != s->peer) return;
    fill_record(e, s, &rec, EDP_REC_PENDING);
    r = slot_for(e, s->peer_id);
    if (!r || !e->cfg.save || !e->cfg.save(e->cfg.ctx, &rec)) {
        end_session(e, s, EDP_REASON_STORAGE, true, true);
        return;
    }
    s->repeat = r->used && id_eq(r->rec.peer, s->peer_id) && r->rec.status != EDP_REC_REVOKED;
    r->rec = rec;
    r->used = true;
    r->live = true;
    r->undoable = true;
    r->link = s->link;
    r->saved_at = now;
    s->saved = true;
    s->state = S_COMMIT;
    s->deadline = now + e->cfg.commit_timeout_ms;
    send_enc(e, s, EDP_MSG_COMMIT, 0);
}

static bool decide_blocked(const edp_engine_t *e)
{
    for (int i = 0; i < EDP_MAX_SESSIONS; i++) {
        const edp_session_t *s = &e->s[i];
        if (!s->used) continue;
        if (s->state == S_HELLO && (s->my_flags & EDP_HELLO_DINK)) return true;
        if (s->state == S_DECIDE && !s->probe_done) return true;
    }
    return false;
}

/* Automatic approval only when exactly one peer's corrected impact matches ours. */
static void try_decide(edp_engine_t *e, uint32_t now)
{
    int i;
    bool any = false;
    for (i = 0; i < EDP_MAX_SESSIONS; i++)
        if (e->s[i].used && e->s[i].state == S_DECIDE && !e->s[i].decided) any = true;
    if (!any || !e->have_impact || !elapsed(now, e->impact_at, e->cfg.dink_settle_ms) || decide_blocked(e))
        return;
    for (i = 0; i < EDP_MAX_SESSIONS; i++) {
        edp_session_t *s = &e->s[i];
        if (!s->used || s->state != S_DECIDE || s->decided) continue;
        s->decided = true;
        if (!s->probe_match) {
            send_enc(e, s, EDP_MSG_ABSTAIN, EDP_ABSTAIN_NO_MATCH);
            end_session(e, s, EDP_REASON_NO_MATCH, false, true);
        } else if (e->impact_matches == 1 && !s->slow) {
            s->mine = EDP_METHOD_DINK;
            send_enc(e, s, EDP_MSG_APPROVE, EDP_METHOD_DINK);
            try_commit(e, s, now);
        } else {
            send_enc(e, s, EDP_MSG_ABSTAIN, EDP_ABSTAIN_AMBIGUOUS);
            go_manual(e, s, now);
        }
    }
    /* A late extra match makes every unsaved automatic approval ambiguous. */
    if (e->impact_matches > 1)
        for (i = 0; i < EDP_MAX_SESSIONS; i++) {
            edp_session_t *s = &e->s[i];
            if (s->used && s->dink && !s->manual && !s->saved && s->mine == EDP_METHOD_DINK) {
                send_enc(e, s, EDP_MSG_ABSTAIN, EDP_ABSTAIN_AMBIGUOUS);
                go_manual(e, s, now);
            }
        }
}

static void seen_add(edp_engine_t *e, const uint8_t *nonce)
{
    memcpy(e->seen[e->seen_next], nonce, EDP_ID_LEN);
    e->seen_next = (uint8_t)((e->seen_next + 1u) % EDP_NONCE_RING);
}

static bool seen_has(const edp_engine_t *e, const uint8_t *nonce)
{
    for (int i = 0; i < EDP_NONCE_RING; i++) if (id_eq(e->seen[i], nonce)) return true;
    return false;
}

static void on_hello(edp_engine_t *e, edp_session_t *s, const edp_msg_t *m, uint32_t now)
{
    int i;
    if (s->state != S_HELLO) { end_session(e, s, EDP_REASON_PROTO, true, true); return; }
    memcpy(s->peer_id, m->assignment, EDP_ID_LEN);
    copy_name(s->peer_name, m->name);
    s->peer_flags = m->flags;
    if (!id_eq(m->event, e->cfg.event_id)) { end_session(e, s, EDP_REASON_WRONG_EVENT, false, true); return; }
    if (id_eq(m->assignment, e->cfg.assignment_id) || id_zero(m->assignment)) {
        end_session(e, s, EDP_REASON_PROTO, false, true); return;
    }
    if (s->auth_fixed ? !id_eq(s->auth_peer, m->assignment)
                      : !(e->cfg.authenticate && e->cfg.authenticate(e->cfg.ctx, s->link, m->event, m->assignment))) {
        end_session(e, s, EDP_REASON_AUTH, false, true); return;
    }
    if (id_eq(m->nonce, s->nonce) || seen_has(e, m->nonce)) { end_session(e, s, EDP_REASON_REPLAY, false, true); return; }
    seen_add(e, m->nonce);
    for (i = 0; i < EDP_ID_LEN; i++) s->enc[i] = (uint8_t)(s->nonce[i] ^ m->nonce[i]);
    s->have_enc = true;
    if (m->consent != e->cfg.consent_version) { end_session(e, s, EDP_REASON_CONSENT, true, true); return; }
    if (!(m->flags & EDP_HELLO_INTENT) || !(s->my_flags & EDP_HELLO_INTENT)) {
        end_session(e, s, EDP_REASON_NO_INTENT, false, true); return;
    }
    /* Two links between the same badges: both sides keep the lower encounter id. */
    for (i = 0; i < EDP_MAX_SESSIONS; i++) {
        edp_session_t *o = &e->s[i];
        if (o == s || !o->used || !o->have_enc || !id_eq(o->peer_id, s->peer_id)) continue;
        if (memcmp(o->enc, s->enc, EDP_ID_LEN) < 0) { end_session(e, s, EDP_REASON_DUPLICATE, false, true); return; }
        if (o->probe_match && e->impact_matches) e->impact_matches--;   /* same peer, not a second candidate */
        end_session(e, o, EDP_REASON_DUPLICATE, false, true);
    }
    s->dink = (s->my_flags & EDP_HELLO_DINK) && (m->flags & EDP_HELLO_DINK);
    if (s->dink) {
        edp_msg_t p;
        memset(&p, 0, sizeof p);
        p.type = EDP_MSG_PROBE;
        memcpy(p.enc, s->enc, EDP_ID_LEN);
        p.seq = ++s->probe_seq;
        s->probe_sent = now;
        s->state = S_DECIDE;
        s->deadline = now + e->cfg.hello_timeout_ms;
        send_msg(e, s->link, &p);
    } else {
        go_manual(e, s, now);
    }
}

static void on_probe_reply(edp_engine_t *e, edp_session_t *s, const edp_msg_t *m, uint32_t now)
{
    uint32_t rtt = now - s->probe_sent;
    if (s->state != S_DECIDE || s->probe_done || m->seq != s->probe_seq) return;
    s->probe_done = true;
    if (impact_fresh(e, now) && m->age_ms != EDP_AGE_NONE) {
        /* Peer impact on our clock: now - one-way delay - peer age. Raw clocks never cross. */
        uint32_t peer_at = now - rtt / 2u - m->age_ms;
        int32_t d = (int32_t)(peer_at - e->impact_at);
        if (d < 0) d = -d;
        s->slow = rtt > e->cfg.max_rtt_ms;   /* too slow to prove timing: count it, force manual */
        s->probe_match = s->slow || (uint32_t)d <= e->cfg.dink_window_ms;
        if (s->probe_match) e->impact_matches++;
    }
    try_decide(e, now);
}

static void on_commit(edp_engine_t *e, edp_session_t *s, uint32_t now)
{
    edp_slot_t *r = slot_by_enc(e, s->enc);
    edp_record_t rec;
    (void)now;
    if (s->state != S_COMMIT || !r || r->rec.status == EDP_REC_REVOKED) return;
    rec = r->rec;
    rec.status = EDP_REC_CONFIRMED;
    if (!e->cfg.save(e->cfg.ctx, &rec)) { end_session(e, s, EDP_REASON_STORAGE, false, false); return; }
    r->rec.status = EDP_REC_CONFIRMED;
    notify(e, s, EDP_EV_SAVED, EDP_REASON_NONE);
    memset(s, 0, sizeof *s);   /* link stays up; undo still reaches the peer over it */
}

static void on_undo(edp_engine_t *e, const edp_msg_t *m, edp_session_t *s)
{
    edp_slot_t *r = slot_by_enc(e, m->enc);
    edp_record_t rec;
    bool ok;
    if (s && id_eq(s->enc, m->enc)) memset(s, 0, sizeof *s);
    if (!r || r->rec.status == EDP_REC_REVOKED) return;
    rec = r->rec;
    rec.status = EDP_REC_REVOKED;
    ok = e->cfg.save && e->cfg.save(e->cfg.ctx, &rec);
    r->rec.status = EDP_REC_REVOKED;   /* revocation wins in RAM even if the write failed */
    r->undoable = false;
    notify_slot(e, r, EDP_EV_PEER_UNDID, ok ? EDP_REASON_NONE : EDP_REASON_STORAGE);
}

/* ---- public API -------------------------------------------------------- */

void edp_config_defaults(edp_config_t *c)
{
    memset(c, 0, sizeof *c);
    c->consent_version = 1;
    c->auto_dink = true;
    c->adv_rotate_ms = 15u * 60u * 1000u;
    c->hello_timeout_ms = 3000;
    c->confirm_timeout_ms = 20000;
    c->commit_timeout_ms = 5000;
    c->intent_ms = 15000;
    c->impact_fresh_ms = 3000;
    c->dink_window_ms = 250;
    c->dink_settle_ms = 400;
    c->max_rtt_ms = 400;
    c->undo_ms = 30000;
}

edp_err_t edp_init(edp_engine_t *e, const edp_config_t *cfg)
{
    if (!e || !cfg || !cfg->send || !cfg->random || id_zero(cfg->event_id) || id_zero(cfg->assignment_id))
        return EDP_ERR_ARG;
    memset(e, 0, sizeof *e);
    e->cfg = *cfg;
    e->cfg.name[EDP_NAME_LEN] = 0;
    return EDP_OK;
}

edp_err_t edp_restore(edp_engine_t *e, const edp_record_t *rec)
{
    edp_slot_t *r;
    if (!e || !rec || !id_eq(rec->event, e->cfg.event_id) ||
        !id_eq(rec->self, e->cfg.assignment_id)) return EDP_ERR_ARG;
    r = slot_by_enc(e, rec->encounter);
    if (r && !id_eq(r->rec.peer, rec->peer)) return EDP_ERR_AUTH;
    if (r && r->rec.status == EDP_REC_REVOKED) return EDP_OK;   /* revocation wins */
    if (!r) r = slot_for(e, rec->peer);
    if (!r) return EDP_ERR_FULL;
    memset(r, 0, sizeof *r);
    r->rec = *rec;
    r->used = true;
    return EDP_OK;
}

void edp_impact(edp_engine_t *e, uint32_t now)
{
    if (e->have_impact && !elapsed(now, e->impact_at, e->cfg.dink_settle_ms)) return;   /* debounce */
    e->impact_matches = 0;
    e->have_impact = true;
    e->impact_at = now;
}

void edp_meet_button(edp_engine_t *e, uint32_t now)
{
    e->have_button = true;
    e->button_at = now;
}

void edp_advert(edp_engine_t *e, uint32_t now, uint8_t out[EDP_ADV_LEN])
{
    if (!e->have_adv || elapsed(now, e->adv_at, e->cfg.adv_rotate_ms)) {
        e->cfg.random(e->cfg.ctx, e->adv_id, EDP_ADV_ID_LEN);
        e->have_adv = true;
        e->adv_at = now;
    }
    out[0] = ADV_MAGIC;
    out[1] = (uint8_t)((EDP_PROTO_VERSION << 4) | ((hello_flags(e, now) & EDP_HELLO_INTENT) ? EDP_ADV_FLAG_INTENT : 0));
    memcpy(out + 2, e->adv_id, EDP_ADV_ID_LEN);
}

edp_err_t edp_link_open(edp_engine_t *e, uint32_t now, uint32_t link, const uint8_t *auth_peer)
{
    edp_session_t *s = NULL;
    edp_msg_t m;
    int i;
    if (!e) return EDP_ERR_ARG;
    if (!auth_peer && !e->cfg.authenticate) return EDP_ERR_AUTH;   /* never trust by default */
    if (by_link(e, link)) return EDP_ERR_STATE;
    for (i = 0; i < EDP_MAX_SESSIONS && !s; i++) if (!e->s[i].used) s = &e->s[i];
    if (!s) return EDP_ERR_FULL;
    memset(s, 0, sizeof *s);
    s->used = true;
    s->link = link;
    s->state = S_HELLO;
    s->deadline = now + e->cfg.hello_timeout_ms;
    s->my_flags = hello_flags(e, now);
    if (auth_peer) { s->auth_fixed = true; memcpy(s->auth_peer, auth_peer, EDP_ID_LEN); }
    do e->cfg.random(e->cfg.ctx, s->nonce, EDP_ID_LEN); while (id_zero(s->nonce));
    for (i = 0; i < EDP_MAX_RECORDS; i++) if (e->r[i].used && e->r[i].link == link) e->r[i].live = false;
    memset(&m, 0, sizeof m);
    m.type = EDP_MSG_HELLO;
    m.flags = s->my_flags;
    m.consent = e->cfg.consent_version;
    memcpy(m.event, e->cfg.event_id, EDP_ID_LEN);
    memcpy(m.assignment, e->cfg.assignment_id, EDP_ID_LEN);
    memcpy(m.nonce, s->nonce, EDP_ID_LEN);
    copy_name(m.name, e->cfg.name);
    if (!send_msg(e, link, &m)) { memset(s, 0, sizeof *s); return EDP_ERR_STATE; }
    return EDP_OK;
}

edp_err_t edp_link_rx(edp_engine_t *e, uint32_t now, uint32_t link, const uint8_t *buf, size_t len)
{
    edp_msg_t m;
    edp_session_t *s;
    if (!e || edp_decode(buf, len, &m) != EDP_OK) return EDP_ERR_PROTO;
    s = by_link(e, link);
    if (m.type == EDP_MSG_UNDO) {
        /* COMMIT clears the session. The authenticated link binding remains in
           the slot only until disconnect or reuse of the connection handle. */
        const edp_slot_t *r = slot_by_enc(e, m.enc);
        if (!r || !r->live || r->link != link ||
            (s && (!s->have_enc || !id_eq(m.enc, s->enc) || !id_eq(s->peer_id, r->rec.peer))))
            return EDP_ERR_AUTH;
        on_undo(e, &m, s);
        return EDP_OK;
    }
    if (!s) return EDP_ERR_STATE;
    if (m.type == EDP_MSG_HELLO) { on_hello(e, s, &m, now); return EDP_OK; }
    if (!s->have_enc || !id_eq(m.enc, s->enc)) return EDP_ERR_PROTO;   /* stale or replayed */
    switch (m.type) {
    case EDP_MSG_PROBE: {
        edp_msg_t r;
        memset(&r, 0, sizeof r);
        r.type = EDP_MSG_PROBE_REPLY;
        memcpy(r.enc, s->enc, EDP_ID_LEN);
        r.seq = m.seq;
        r.age_ms = impact_fresh(e, now) ? now - e->impact_at : EDP_AGE_NONE;
        send_msg(e, link, &r);
        break;
    }
    case EDP_MSG_PROBE_REPLY: on_probe_reply(e, s, &m, now); break;
    case EDP_MSG_APPROVE:
        if (m.arg != EDP_METHOD_MANUAL && m.arg != EDP_METHOD_DINK) return EDP_ERR_PROTO;
        if (m.arg == EDP_METHOD_DINK && (s->manual || !s->dink)) break;   /* stale auto approval */
        s->peer = m.arg;
        try_commit(e, s, now);
        break;
    case EDP_MSG_ABSTAIN:
        if (s->saved) break;
        if (m.arg == EDP_ABSTAIN_NO_MATCH) end_session(e, s, EDP_REASON_NO_MATCH, false, true);
        else go_manual(e, s, now);
        break;
    case EDP_MSG_COMMIT: on_commit(e, s, now); break;
    case EDP_MSG_ABORT: end_session(e, s, EDP_REASON_PEER_ABORT, false, true); break;
    default: return EDP_ERR_PROTO;
    }
    return EDP_OK;
}

void edp_link_closed(edp_engine_t *e, uint32_t now, uint32_t link)
{
    edp_session_t *s = by_link(e, link);
    (void)now;
    for (int i = 0; i < EDP_MAX_RECORDS; i++) if (e->r[i].used && e->r[i].link == link) e->r[i].live = false;
    if (s) end_session(e, s, EDP_REASON_LINK_LOST, false, false);
}

void edp_tick(edp_engine_t *e, uint32_t now)
{
    for (int i = 0; i < EDP_MAX_SESSIONS; i++) {
        edp_session_t *s = &e->s[i];
        if (s->used && due(now, s->deadline)) end_session(e, s, EDP_REASON_TIMEOUT, true, true);
    }
    for (int i = 0; i < EDP_MAX_RECORDS; i++)
        if (e->r[i].undoable && elapsed(now, e->r[i].saved_at, e->cfg.undo_ms)) e->r[i].undoable = false;
    try_decide(e, now);
}

edp_err_t edp_approve(edp_engine_t *e, uint32_t now, uint32_t link)
{
    edp_session_t *s = e ? by_link(e, link) : NULL;
    if (!s) return EDP_ERR_NOT_FOUND;
    if (s->state != S_CONFIRM || s->mine) return EDP_ERR_STATE;
    s->mine = EDP_METHOD_MANUAL;
    send_enc(e, s, EDP_MSG_APPROVE, EDP_METHOD_MANUAL);
    try_commit(e, s, now);
    return EDP_OK;
}

edp_err_t edp_reject(edp_engine_t *e, uint32_t now, uint32_t link)
{
    edp_session_t *s = e ? by_link(e, link) : NULL;
    (void)now;
    if (!s) return EDP_ERR_NOT_FOUND;
    if (s->saved) return EDP_ERR_STATE;   /* use edp_undo */
    end_session(e, s, EDP_REASON_REJECTED, true, true);
    return EDP_OK;
}

edp_err_t edp_undo(edp_engine_t *e, uint32_t now, const uint8_t peer[EDP_ID_LEN])
{
    edp_slot_t *r = (e && peer) ? slot_by_peer(e, peer) : NULL;
    edp_record_t rec;
    if (!r || r->rec.status == EDP_REC_REVOKED) return EDP_ERR_NOT_FOUND;
    if (!r->undoable || elapsed(now, r->saved_at, e->cfg.undo_ms)) return EDP_ERR_EXPIRED;
    rec = r->rec;
    rec.status = EDP_REC_REVOKED;
    if (!e->cfg.save || !e->cfg.save(e->cfg.ctx, &rec)) return EDP_ERR_STORAGE;   /* never claim it */
    r->rec.status = EDP_REC_REVOKED;
    r->undoable = false;
    for (int i = 0; i < EDP_MAX_SESSIONS; i++)   /* still waiting for COMMIT: drop that session */
        if (e->s[i].used && e->s[i].have_enc && id_eq(e->s[i].enc, rec.encounter)) memset(&e->s[i], 0, sizeof e->s[i]);
    if (r->live) {
        edp_msg_t m;
        memset(&m, 0, sizeof m);
        m.type = EDP_MSG_UNDO;
        memcpy(m.enc, rec.encounter, EDP_ID_LEN);
        send_msg(e, r->link, &m);
    }
    notify_slot(e, r, EDP_EV_UNDONE, EDP_REASON_NONE);
    return EDP_OK;
}

bool edp_busy(const edp_engine_t *e)
{
    for (int i = 0; i < EDP_MAX_SESSIONS; i++) if (e->s[i].used) return true;
    return false;
}
