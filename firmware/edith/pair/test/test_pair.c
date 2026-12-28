/* Host simulation of trusted Edith badges talking over ordered, lossy-at-will links.
 * No radio: each link is a pair of FIFO pipes with per-direction latency. Each badge
 * has its own clock offset. Run via ../test.ps1 (MSVC) or test.sh (clang/gcc). */
#include "../edith_pair.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAXB 200
#define MAXL 256
#define MAXQ 4096
#define MAXE 32
#define MAXJ 16

typedef struct {
    edp_engine_t eng;
    int id;
    uint32_t offset;
    bool storage, auth_answer;
    edp_record_t journal[MAXJ];
    int nj;
    edp_event_t ev[MAXE];
    uint32_t ev_at[MAXE];
    int nev;
    uint8_t hello[EDP_MAX_PACKET];
    size_t hello_len;
} badge_t;

typedef struct {
    int end[2];
    bool up;
    uint32_t lat[2], last[2];
    uint8_t drop_type[2];
} link_t;

typedef struct {
    uint32_t at;
    int link, dir; /* dir 0: end[0] -> end[1] */
    bool close;
    uint8_t buf[EDP_MAX_PACKET];
    size_t len;
} pkt_t;

static badge_t B[MAXB];
static link_t L[MAXL];
static pkt_t Q[MAXQ];
static int nb, nl, nq, fails, checks;
static uint32_t g_now, rng = 1;
static unsigned seen_events[MAXB];
static bool simulate_confirms;

#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)

static uint32_t rnd(void) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return rng; }
static uint32_t now_of(int b) { return g_now + B[b].offset; }
static int badge_index(const badge_t *b) { return (int)(b - B); }
static int peer_of(const uint8_t *assignment) { return (assignment[0] << 8) | assignment[1]; }

/* ---- transport callbacks ----------------------------------------------- */

static void enqueue(int link, int dir, const uint8_t *buf, size_t len, bool close)
{
    link_t *l = &L[link - 1];
    uint32_t at = g_now + l->lat[dir];
    pkt_t *p;
    if (nq >= MAXQ) { printf("queue full\n"); exit(2); }
    if ((int32_t)(at - l->last[dir]) < 0) at = l->last[dir];   /* GATT is ordered per link */
    l->last[dir] = at;
    p = &Q[nq++];
    p->at = at; p->link = link; p->dir = dir; p->close = close; p->len = len;
    if (len) memcpy(p->buf, buf, len);
}

static bool cb_send(void *ctx, uint32_t link, const uint8_t *buf, size_t len)
{
    badge_t *b = ctx;
    link_t *l = &L[link - 1];
    int dir = l->end[0] == badge_index(b) ? 0 : 1;
    if (!l->up) return false;
    if (buf[1] == EDP_MSG_HELLO && !b->hello_len) { memcpy(b->hello, buf, len); b->hello_len = len; }
    if (l->drop_type[dir] == buf[1]) return true;   /* lost in the air */
    enqueue((int)link, dir, buf, len, false);
    return true;
}

static bool cb_save(void *ctx, const edp_record_t *rec)
{
    badge_t *b = ctx;
    if (!b->storage || b->nj >= MAXJ) return false;
    b->journal[b->nj++] = *rec;
    return true;
}

static void cb_random(void *ctx, uint8_t *buf, size_t len)
{
    (void)ctx;
    for (size_t i = 0; i < len; i++) buf[i] = (uint8_t)rnd();
}

static bool cb_auth(void *ctx, uint32_t link, const uint8_t ev[EDP_ID_LEN], const uint8_t as[EDP_ID_LEN])
{
    (void)link; (void)ev; (void)as;
    return ((badge_t *)ctx)->auth_answer;
}

static void cb_notify(void *ctx, const edp_event_t *ev)
{
    badge_t *b = ctx;
    if (b->nev < MAXE) { b->ev_at[b->nev] = g_now; b->ev[b->nev++] = *ev; }
}

static void cb_close(void *ctx, uint32_t link)
{
    link_t *l = &L[link - 1];
    int dir = l->end[0] == badge_index(ctx) ? 0 : 1;
    if (!l->up) return;
    enqueue((int)link, dir, NULL, 0, true);
}

/* ---- simulator --------------------------------------------------------- */

static void sim_reset(int n, uint32_t seed)
{
    memset(B, 0, sizeof B); memset(L, 0, sizeof L);
    memset(seen_events, 0, sizeof seen_events);
    simulate_confirms = true;
    nb = n; nl = 0; nq = 0; g_now = 1000; rng = seed ? seed : 1;
    for (int i = 0; i < n; i++) {
        edp_config_t c;
        edp_config_defaults(&c);
        c.bump_suggestions = true;
        memset(c.event_id, 0xE1, EDP_ID_LEN);
        c.assignment_id[0] = (uint8_t)(i >> 8); c.assignment_id[1] = (uint8_t)i;
        memset(c.assignment_id + 2, 0xA5, EDP_ID_LEN - 2);
        snprintf(c.name, sizeof c.name, "Guest %03d", i);
        c.ctx = &B[i];
        c.send = cb_send; c.save = cb_save; c.random = cb_random; c.notify = cb_notify; c.close_link = cb_close;
        B[i].id = i;
        B[i].storage = true;
        if (edp_init(&B[i].eng, &c) != EDP_OK) { printf("init failed\n"); exit(2); }
    }
}

static void link_down(int link)
{
    link_t *l = &L[link - 1];
    int w = 0;
    l->up = false;
    for (int i = 0; i < nq; i++) if (Q[i].link != link) Q[w++] = Q[i];
    nq = w;
    edp_link_closed(&B[l->end[0]].eng, now_of(l->end[0]), (uint32_t)link);
    edp_link_closed(&B[l->end[1]].eng, now_of(l->end[1]), (uint32_t)link);
}

static void deliver_due(void)
{
    for (;;) {
        int best = -1;
        for (int i = 0; i < nq; i++)
            if ((int32_t)(Q[i].at - g_now) <= 0 && (best < 0 || (int32_t)(Q[i].at - Q[best].at) < 0)) best = i;
        if (best < 0) return;
        {
            pkt_t p = Q[best];
            link_t *l = &L[p.link - 1];
            int to = l->end[1 - p.dir];
            memmove(&Q[best], &Q[best + 1], (size_t)(nq - best - 1) * sizeof Q[0]);
            nq--;
            if (p.close) { if (l->up) link_down(p.link); continue; }
            if (l->up) edp_link_rx(&B[to].eng, now_of(to), (uint32_t)p.link, p.buf, p.len);
        }
    }
}

static void run(uint32_t ms)
{
    for (uint32_t t = 0; t < ms; t++) {
        deliver_due();
        if (g_now % 10 == 0) for (int i = 0; i < nb; i++) edp_tick(&B[i].eng, now_of(i));
        if (simulate_confirms) for (int i = 0; i < nb; i++) {
            for (; seen_events[i] < (unsigned)B[i].nev; ++seen_events[i]) {
                const edp_event_t *ev = &B[i].ev[seen_events[i]];
                if (ev->type == EDP_EV_CONFIRM && ev->bump_hint)
                    edp_approve(&B[i].eng, now_of(i), ev->link);
            }
        }
        g_now++;
    }
    deliver_due();
}

/* Open an authenticated link (transport proved each side's assignment). */
static int link_up(int a, int b, uint32_t lat_ab, uint32_t lat_ba)
{
    int id = ++nl;
    link_t *l = &L[id - 1];
    l->end[0] = a; l->end[1] = b; l->up = true; l->lat[0] = lat_ab; l->lat[1] = lat_ba;
    l->last[0] = l->last[1] = g_now;
    CHECK(edp_link_open(&B[a].eng, now_of(a), (uint32_t)id, B[b].eng.cfg.assignment_id) == EDP_OK);
    CHECK(edp_link_open(&B[b].eng, now_of(b), (uint32_t)id, B[a].eng.cfg.assignment_id) == EDP_OK);
    return id;
}

static void impact(int b) { edp_impact(&B[b].eng, now_of(b)); }
static void button(int b) { edp_meet_button(&B[b].eng, now_of(b)); }

static int count(int b, int type)
{
    int n = 0;
    for (int i = 0; i < B[b].nev; i++) n += B[b].ev[i].type == type;
    return n;
}

static const edp_event_t *find_ev(int b, int type, uint32_t link)
{
    for (int i = 0; i < B[b].nev; i++)
        if (B[b].ev[i].type == type && (!link || B[b].ev[i].link == link)) return &B[b].ev[i];
    return NULL;
}

static int saved_peer(int b)   /* -1 none, -2 more than one */
{
    int peer = -1;
    for (int i = 0; i < B[b].nev; i++)
        if (B[b].ev[i].type == EDP_EV_SAVED) peer = peer == -1 ? peer_of(B[b].ev[i].peer) : -2;
    return peer;
}

static int journal_peers_other_than(int b, int peer)
{
    int n = 0;
    for (int i = 0; i < B[b].nj; i++) n += peer_of(B[b].journal[i].peer) != peer;
    return n;
}

/* ---- tests ------------------------------------------------------------- */

static void test_codec(void)
{
    uint8_t buf[EDP_MAX_PACKET + 4], adv[EDP_ADV_LEN], adv2[EDP_ADV_LEN], id[EDP_ADV_ID_LEN], flags;
    edp_msg_t m, d;
    static const uint8_t types[] = { 1, 2, 3, 4, 5, 6, 7, 8 };
    printf("codec\n");
    for (size_t t = 0; t < sizeof types; t++) {
        size_t n;
        memset(&m, 0, sizeof m);
        m.type = types[t]; m.flags = 3; m.consent = 0x1234; m.seq = 9; m.arg = 2; m.age_ms = 123456;
        memset(m.event, 1, 16); memset(m.assignment, 2, 16); memset(m.nonce, 3, 16); memset(m.enc, 4, 16);
        memcpy(m.name, "ABCDEFGHIJKLMNOP", 16);   /* full 16-byte name, no NUL on the wire */
        m.name[EDP_NAME_LEN] = 0;
        n = edp_encode(&m, buf, sizeof buf);
        CHECK(n > 0 && n <= EDP_MAX_PACKET);
        CHECK(edp_decode(buf, n, &d) == EDP_OK && d.type == m.type);
        if (m.type == EDP_MSG_HELLO)
            CHECK(n == EDP_MAX_PACKET && d.consent == 0x1234 && d.flags == 3 && !memcmp(d.nonce, m.nonce, 16) &&
                  strlen(d.name) == EDP_NAME_LEN);
        else CHECK(!memcmp(d.enc, m.enc, 16));
        if (m.type == EDP_MSG_PROBE_REPLY) CHECK(d.age_ms == 123456 && d.seq == 9);
        if (m.type == EDP_MSG_APPROVE) CHECK(d.arg == 2);
        CHECK(edp_decode(buf, n - 1, &d) == EDP_ERR_PROTO);
        CHECK(edp_decode(buf, n + 1, &d) == EDP_ERR_PROTO);
        CHECK(edp_encode(&m, buf, n - 1) == 0);
        buf[0] = 2; CHECK(edp_decode(buf, n, &d) == EDP_ERR_PROTO);
    }
    m.type = 99; CHECK(edp_encode(&m, buf, sizeof buf) == 0);
    buf[0] = 1; buf[1] = 99; CHECK(edp_decode(buf, 18, &d) == EDP_ERR_PROTO);

    sim_reset(1, 7);
    edp_advert(&B[0].eng, now_of(0), adv);
    CHECK(edp_adv_decode(adv, EDP_ADV_LEN, &flags, id) == EDP_OK && flags == 0);
    CHECK(edp_adv_decode(adv, EDP_ADV_LEN - 1, &flags, id) == EDP_ERR_PROTO);
    for (int i = 0; i + EDP_ADV_ID_LEN <= EDP_ID_LEN; i++)   /* no identity bytes leak */
        CHECK(memcmp(id, B[0].eng.cfg.assignment_id + i, 4) && memcmp(id, B[0].eng.cfg.event_id + i, 4));
    impact(0);
    edp_advert(&B[0].eng, now_of(0), adv2);
    CHECK(!memcmp(adv + 2, adv2 + 2, 8) && (adv2[1] & EDP_ADV_FLAG_INTENT));
    run(15u * 60u * 1000u / 100u);   /* not yet */
    edp_advert(&B[0].eng, now_of(0), adv2);
    CHECK(!memcmp(adv + 2, adv2 + 2, 8));
    g_now += 15u * 60u * 1000u;
    edp_advert(&B[0].eng, now_of(0), adv2);
    CHECK(memcmp(adv + 2, adv2 + 2, 8) != 0 && !(adv2[1] & EDP_ADV_FLAG_INTENT));
}

static void test_100_pairs(void)
{
    uint32_t start[MAXB], ta[100], tb[100], tl[100];
    int within = 0, wrong = 0, prompts = 0;
    printf("100 ideal bump pairs (random clock offsets, 5-60 ms latency, simulated prompt approval)\n");
    sim_reset(200, 12345);
    for (int i = 0; i < 200; i++) B[i].offset = rnd();
    for (int p = 0; p < 100; p++) {   /* pairs dink every ~20 ms; link up 100-250 ms later */
        ta[p] = (uint32_t)p * 20u + rnd() % 10;
        tb[p] = ta[p] + rnd() % 30;
        tl[p] = ta[p] + 100 + rnd() % 150;
    }
    for (uint32_t t = 0; t < 5000; t++) {
        for (int p = 0; p < 100; p++) {
            if (t == ta[p]) { impact(2 * p); start[2 * p] = start[2 * p + 1] = g_now; }
            if (t == tb[p]) impact(2 * p + 1);
            if (t == tl[p]) link_up(2 * p, 2 * p + 1, 5 + rnd() % 56, 5 + rnd() % 56);
        }
        run(1);
    }
    for (int i = 0; i < 200; i++) {
        const edp_event_t *ev = find_ev(i, EDP_EV_SAVED, 0);
        int partner = i ^ 1;
        prompts += count(i, EDP_EV_CONFIRM);
        if (saved_peer(i) != partner) { wrong++; continue; }
        if (ev && (uint32_t)(B[i].ev_at[ev - B[i].ev] - start[i]) <= 2000) within++;
        CHECK(B[i].nj == 2 && B[i].journal[1].status == EDP_REC_CONFIRMED && B[i].journal[0].method == EDP_METHOD_MANUAL);
        CHECK(!memcmp(B[i].journal[1].encounter, B[partner].journal[1].encounter, EDP_ID_LEN));
        CHECK(ev && ev->code == B[partner].ev[0].code);
    }
    printf("  saved within 2 s: %d/200 badges, wrong or missing: %d, prompts: %d\n", within, wrong, prompts);
    CHECK(within == 200 && wrong == 0 && prompts == 200);
}

static void test_manual(void)
{
    const edp_event_t *ca, *cb;
    int l;
    printf("manual Meet button + code compare\n");
    sim_reset(2, 5);
    B[1].offset = 0x7FFFFFFF;
    button(0); button(1);
    l = link_up(0, 1, 30, 30);
    run(300);
    ca = find_ev(0, EDP_EV_CONFIRM, 0); cb = find_ev(1, EDP_EV_CONFIRM, 0);
    CHECK(ca && cb && ca->code == cb->code && !strcmp(ca->peer_name, "Guest 001"));
    CHECK(edp_approve(&B[0].eng, now_of(0), (uint32_t)l) == EDP_OK);
    CHECK(edp_approve(&B[0].eng, now_of(0), (uint32_t)l) == EDP_ERR_STATE);
    run(2000);
    CHECK(count(0, EDP_EV_SAVED) == 0 && count(1, EDP_EV_SAVED) == 0 && B[0].nj == 0);   /* half approval */
    CHECK(edp_approve(&B[1].eng, now_of(1), (uint32_t)l) == EDP_OK);
    run(300);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0 && B[1].journal[0].method == EDP_METHOD_MANUAL);
}

static void test_bystander_and_intent(void)
{
    printf("bystander without intent, isolated impact\n");
    sim_reset(3, 9);
    impact(0); impact(1);
    link_up(0, 1, 20, 20); link_up(0, 2, 20, 20); link_up(1, 2, 20, 20);
    run(1500);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0);
    CHECK(B[2].nj == 0 && count(2, EDP_EV_CONFIRM) == 0 && count(2, EDP_EV_SAVED) == 0);
    CHECK(find_ev(2, EDP_EV_FAILED, 0) && find_ev(2, EDP_EV_FAILED, 0)->reason == EDP_REASON_NO_INTENT &&
          !find_ev(2, EDP_EV_FAILED, 0)->shown);
    /* isolated impact plus proximity: still nothing */
    sim_reset(2, 10);
    impact(0);
    link_up(0, 1, 20, 20);
    run(5000);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && count(0, EDP_EV_CONFIRM) == 0);
}

static void test_wrong_event_and_auth(void)
{
    int l;
    printf("wrong event, authentication\n");
    sim_reset(2, 11);
    B[1].eng.cfg.event_id[0] = 0x77;
    impact(0); impact(1);
    link_up(0, 1, 20, 20);
    run(1500);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && find_ev(0, EDP_EV_FAILED, 0) &&
          find_ev(0, EDP_EV_FAILED, 0)->reason == EDP_REASON_WRONG_EVENT);

    sim_reset(3, 12);
    CHECK(edp_link_open(&B[0].eng, now_of(0), 1, NULL) == EDP_ERR_AUTH);   /* no default trust */
    B[0].eng.cfg.authenticate = cb_auth; B[1].eng.cfg.authenticate = cb_auth;
    impact(0); impact(1);
    l = ++nl; L[l - 1].end[0] = 0; L[l - 1].end[1] = 1; L[l - 1].up = true; L[l - 1].lat[0] = L[l - 1].lat[1] = 20;
    CHECK(edp_link_open(&B[0].eng, now_of(0), (uint32_t)l, NULL) == EDP_OK);
    CHECK(edp_link_open(&B[1].eng, now_of(1), (uint32_t)l, NULL) == EDP_OK);
    run(1500);
    CHECK(B[0].nj == 0 && find_ev(0, EDP_EV_FAILED, 0)->reason == EDP_REASON_AUTH);   /* callback said no */
    B[0].auth_answer = B[1].auth_answer = true;
    impact(0); impact(1);
    l = ++nl; L[l - 1].end[0] = 0; L[l - 1].end[1] = 1; L[l - 1].up = true; L[l - 1].lat[0] = L[l - 1].lat[1] = 20;
    edp_link_open(&B[0].eng, now_of(0), (uint32_t)l, NULL);
    edp_link_open(&B[1].eng, now_of(1), (uint32_t)l, NULL);
    run(1500);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0);
    /* transport authenticated badge 2 but HELLO claims badge 1 */
    sim_reset(3, 13);
    impact(0); impact(1);
    l = ++nl; L[l - 1].end[0] = 0; L[l - 1].end[1] = 1; L[l - 1].up = true; L[l - 1].lat[0] = L[l - 1].lat[1] = 20;
    edp_link_open(&B[0].eng, now_of(0), (uint32_t)l, B[2].eng.cfg.assignment_id);
    edp_link_open(&B[1].eng, now_of(1), (uint32_t)l, B[0].eng.cfg.assignment_id);
    run(1500);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && find_ev(0, EDP_EV_FAILED, 0)->reason == EDP_REASON_AUTH);
}

/* Four people, two pairs, all impacts within 40 ms, every badge sees every other. */
static int four_way(int links[4][4])
{
    sim_reset(4, 21);
    for (int i = 0; i < 4; i++) B[i].offset = rnd();
    impact(0); run(10); impact(1); run(10); impact(2); run(20); impact(3);
    run(100);
    for (int a = 0; a < 4; a++)
        for (int b = a + 1; b < 4; b++) links[a][b] = links[b][a] = link_up(a, b, 10 + rnd() % 40, 10 + rnd() % 40);
    run(1500);
    return 0;
}

static void test_four_person(void)
{
    int k[4][4];
    printf("four-person collision: abstain, then manual codes\n");
    four_way(k);
    for (int i = 0; i < 4; i++) CHECK(count(i, EDP_EV_CONFIRM) == 3 && count(i, EDP_EV_SAVED) == 0 && B[i].nj == 0);
    CHECK(find_ev(0, EDP_EV_CONFIRM, (uint32_t)k[0][1])->code == find_ev(1, EDP_EV_CONFIRM, (uint32_t)k[0][1])->code);
    edp_approve(&B[0].eng, now_of(0), (uint32_t)k[0][1]);
    edp_approve(&B[1].eng, now_of(1), (uint32_t)k[0][1]);
    edp_approve(&B[2].eng, now_of(2), (uint32_t)k[2][3]);
    edp_approve(&B[3].eng, now_of(3), (uint32_t)k[2][3]);
    run(25000);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0 && saved_peer(2) == 3 && saved_peer(3) == 2);
    CHECK(journal_peers_other_than(0, 1) == 0 && journal_peers_other_than(2, 3) == 0);
    CHECK(!edp_busy(&B[0].eng) && !edp_busy(&B[3].eng));

    printf("conflicting choices: A->B, B->C, C->B\n");
    four_way(k);
    edp_approve(&B[0].eng, now_of(0), (uint32_t)k[0][1]);
    edp_approve(&B[1].eng, now_of(1), (uint32_t)k[1][2]);
    edp_approve(&B[2].eng, now_of(2), (uint32_t)k[1][2]);
    run(25000);
    CHECK(saved_peer(0) == -1 && saved_peer(1) == 2 && saved_peer(2) == 1 && saved_peer(3) == -1);
    CHECK(B[0].nj == 0 && B[3].nj == 0 && journal_peers_other_than(1, 2) == 0);

    printf("partial view: A sees B and C, B and C see only A\n");
    sim_reset(3, 22);
    impact(0); impact(1); impact(2);
    link_up(0, 1, 20, 20); link_up(0, 2, 20, 20);
    run(2000);
    for (int i = 0; i < 3; i++) CHECK(count(i, EDP_EV_SAVED) == 0 && B[i].nj == 0);
    for (int i = 1; i <= 2; ++i) {
        CHECK(B[i].nev > 0 && B[i].ev[B[i].nev - 1].type == EDP_EV_CONFIRM &&
              !B[i].ev[B[i].nev - 1].bump_hint);
    }

    printf("two pairs 1.5 s apart in one crowd\n");
    sim_reset(4, 23);
    impact(0); impact(1);
    run(150); link_up(0, 1, 20, 25);
    run(1350);
    impact(2); run(5); impact(3);
    run(150);
    link_up(2, 3, 30, 15); link_up(0, 2, 20, 20); link_up(1, 3, 20, 20); link_up(0, 3, 20, 20);
    run(2000);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0 && saved_peer(2) == 3 && saved_peer(3) == 2);
    for (int i = 0; i < 4; i++) CHECK(count(i, EDP_EV_CONFIRM) == 1 && B[i].nj == 2);

    printf("late third match withdraws an unapproved bump hint\n");
    sim_reset(3, 24);
    simulate_confirms = false;
    impact(0); impact(1); impact(2);
    int first = link_up(0, 1, 15, 15);
    run(600);
    const edp_event_t *hint = find_ev(0, EDP_EV_CONFIRM, (uint32_t)first);
    CHECK(hint && hint->bump_hint && B[0].nj == 0 && B[1].nj == 0);
    link_up(0, 2, 15, 15);
    run(1000);
    CHECK(saved_peer(0) == -1 && saved_peer(1) == -1 && saved_peer(2) == -1);
    CHECK(count(0, EDP_EV_CONFIRM) >= 3 && !B[0].ev[B[0].nev - 1].bump_hint);
    CHECK(edp_approve(&B[0].eng, now_of(0), (uint32_t)first) == EDP_OK);
    run(1000);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && B[2].nj == 0);
}

static void test_clock_and_timing(void)
{
    printf("clock offsets, asymmetric latency, mismatched impacts\n");
    sim_reset(2, 31);
    B[0].offset = 0xFFFFF000u; B[1].offset = 0x12345678u;   /* badge 0 wraps mid-test */
    impact(0); run(20); impact(1);
    run(120);
    link_up(0, 1, 10, 180);
    run(2000);
    CHECK(saved_peer(0) == 1 && saved_peer(1) == 0);

    sim_reset(2, 32);
    impact(0); run(600); impact(1);
    run(100);
    link_up(0, 1, 20, 20);
    run(2000);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && count(0, EDP_EV_CONFIRM) == 0);
    CHECK(find_ev(0, EDP_EV_FAILED, 0) && find_ev(0, EDP_EV_FAILED, 0)->reason == EDP_REASON_NO_MATCH);

    sim_reset(2, 33);   /* too slow to prove timing: manual, never automatic */
    impact(0); impact(1);
    link_up(0, 1, 300, 300);
    run(3000);
    CHECK(count(0, EDP_EV_SAVED) == 0 && count(0, EDP_EV_CONFIRM) == 1 && count(1, EDP_EV_CONFIRM) == 1);
}

static void test_link_loss_and_storage(void)
{
    int l;
    printf("link loss, partial exchange, no storage\n");
    sim_reset(2, 41);   /* link drops after one approval */
    button(0); button(1);
    l = link_up(0, 1, 20, 20);
    run(200);
    edp_approve(&B[0].eng, now_of(0), (uint32_t)l);
    link_down(l);
    run(100);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && count(0, EDP_EV_SAVED) == 0);
    CHECK(find_ev(0, EDP_EV_FAILED, 0)->reason == EDP_REASON_LINK_LOST && find_ev(0, EDP_EV_FAILED, 0)->shown);

    sim_reset(2, 42);   /* A's COMMIT never arrives: B stays pending, never shows success */
    impact(0); impact(1);
    l = link_up(0, 1, 20, 20);
    L[l - 1].drop_type[0] = EDP_MSG_COMMIT;
    run(8000);
    CHECK(saved_peer(0) == 1 && count(1, EDP_EV_SAVED) == 0 && count(1, EDP_EV_PENDING) == 1);
    CHECK(B[1].nj == 1 && B[1].journal[0].status == EDP_REC_PENDING);

    sim_reset(2, 43);   /* link lost while deciding */
    impact(0); impact(1);
    l = link_up(0, 1, 20, 20);
    run(100);
    link_down(l);
    run(1000);
    CHECK(B[0].nj == 0 && B[1].nj == 0 && count(0, EDP_EV_SAVED) == 0 && count(1, EDP_EV_SAVED) == 0);

    sim_reset(2, 44);   /* peer has no storage */
    B[1].storage = false;
    impact(0); impact(1);
    link_up(0, 1, 20, 20);
    run(8000);
    CHECK(count(0, EDP_EV_SAVED) == 0 && count(1, EDP_EV_SAVED) == 0);
    CHECK(find_ev(1, EDP_EV_FAILED, 0)->reason == EDP_REASON_STORAGE && B[1].nj == 0);
    CHECK(count(0, EDP_EV_PENDING) == 1);   /* A holds an unconfirmed receipt, reported as pending */

    sim_reset(2, 45);   /* save callback absent entirely */
    B[0].eng.cfg.save = NULL; B[1].eng.cfg.save = NULL;
    impact(0); impact(1);
    link_up(0, 1, 20, 20);
    run(8000);
    CHECK(count(0, EDP_EV_SAVED) == 0 && count(1, EDP_EV_SAVED) == 0);
}

static void test_repeat_replay_duplicate(void)
{
    int l1, l2, l3;
    uint8_t old[EDP_MAX_PACKET];
    edp_msg_t m;
    size_t n;
    printf("repeated encounters, replay, duplicate links\n");
    sim_reset(2, 51);
    impact(0); impact(1);
    l1 = link_up(0, 1, 20, 20);
    run(2000);
    CHECK(saved_peer(0) == 1 && !find_ev(0, EDP_EV_SAVED, 0)->repeat);
    g_now += 10000;
    impact(0); impact(1);
    l2 = link_up(0, 1, 20, 20);
    run(2000);
    CHECK(count(0, EDP_EV_SAVED) == 2 && B[0].ev[B[0].nev - 1].repeat && B[0].nj == 4);
    CHECK(memcmp(B[0].journal[1].encounter, B[0].journal[3].encounter, EDP_ID_LEN) != 0);

    /* replay A's first HELLO (and an old COMMIT) on a fresh link to B */
    g_now += 10000;
    impact(1);
    l3 = ++nl; L[l3 - 1].end[0] = 0; L[l3 - 1].end[1] = 1; L[l3 - 1].up = true;
    CHECK(edp_link_open(&B[1].eng, now_of(1), (uint32_t)l3, B[0].eng.cfg.assignment_id) == EDP_OK);
    edp_link_rx(&B[1].eng, now_of(1), (uint32_t)l3, B[0].hello, B[0].hello_len);
    CHECK(B[1].ev[B[1].nev - 1].type == EDP_EV_FAILED && B[1].ev[B[1].nev - 1].reason == EDP_REASON_REPLAY);
    memset(&m, 0, sizeof m);
    m.type = EDP_MSG_COMMIT;
    memcpy(m.enc, B[0].journal[0].encounter, EDP_ID_LEN);
    n = edp_encode(&m, old, sizeof old);
    CHECK(edp_link_rx(&B[1].eng, now_of(1), (uint32_t)l2, old, n) == EDP_ERR_STATE);
    CHECK(count(1, EDP_EV_SAVED) == 2 && B[1].nj == 4);
    (void)l1;

    sim_reset(2, 52);   /* both badges connected to each other twice */
    impact(0); impact(1);
    link_up(0, 1, 20, 20); link_up(1, 0, 25, 15);
    run(2000);
    CHECK(count(0, EDP_EV_SAVED) == 1 && count(1, EDP_EV_SAVED) == 1 && B[0].nj == 2 && B[1].nj == 2);
}

static void test_undo_binding(void)
{
    uint8_t packet[EDP_MAX_PACKET];
    edp_msg_t m = {0};
    sim_reset(3, 80);
    impact(0); impact(1);
    int link = link_up(0, 1, 20, 20);
    run(2000);
    CHECK(saved_peer(0) == 1);
    m.type = EDP_MSG_UNDO;
    memcpy(m.enc, B[0].journal[0].encounter, EDP_ID_LEN);
    size_t len = edp_encode(&m, packet, sizeof packet);
    int other = link_up(0, 2, 20, 20);
    CHECK(edp_link_rx(&B[0].eng, now_of(0), (uint32_t)other, packet, len) == EDP_ERR_AUTH);
    link_down(link);
    CHECK(edp_link_rx(&B[0].eng, now_of(0), (uint32_t)link, packet, len) == EDP_ERR_AUTH);
    CHECK(count(0, EDP_EV_PEER_UNDID) == 0);
    CHECK(B[0].journal[B[0].nj-1].status == EDP_REC_CONFIRMED);
    edp_record_t stale = B[0].journal[0];
    stale.self[0] ^= 1;
    CHECK(edp_restore(&B[0].eng, &stale) == EDP_ERR_ARG);
}

static void test_undo(void)
{
    edp_engine_t fresh;
    edp_record_t r;
    printf("undo, expiry, revocation precedence\n");
    sim_reset(4, 61);
    impact(0); impact(1);
    link_up(0, 1, 20, 20);
    run(2000);
    CHECK(saved_peer(0) == 1);
    run(10000);
    CHECK(edp_undo(&B[0].eng, now_of(0), B[1].eng.cfg.assignment_id) == EDP_OK);
    run(100);
    CHECK(B[0].journal[B[0].nj - 1].status == EDP_REC_REVOKED && count(0, EDP_EV_UNDONE) == 1);
    CHECK(B[1].journal[B[1].nj - 1].status == EDP_REC_REVOKED && count(1, EDP_EV_PEER_UNDID) == 1);
    CHECK(edp_undo(&B[0].eng, now_of(0), B[1].eng.cfg.assignment_id) == EDP_ERR_NOT_FOUND);

    impact(2); impact(3);
    link_up(2, 3, 20, 20);
    run(2000);
    CHECK(saved_peer(2) == 3);
    B[2].storage = false;
    CHECK(edp_undo(&B[2].eng, now_of(2), B[3].eng.cfg.assignment_id) == EDP_ERR_STORAGE);
    B[2].storage = true;
    run(30000);
    CHECK(edp_undo(&B[2].eng, now_of(2), B[3].eng.cfg.assignment_id) == EDP_ERR_EXPIRED);
    CHECK(B[2].journal[B[2].nj - 1].status == EDP_REC_CONFIRMED && B[3].journal[B[3].nj - 1].status == EDP_REC_CONFIRMED);

    /* reboot: journal replay where a confirmation arrives after its revocation */
    edp_init(&fresh, &B[1].eng.cfg);
    r = B[1].journal[1]; r.status = EDP_REC_REVOKED;
    edp_restore(&fresh, &r);
    r.status = EDP_REC_CONFIRMED;
    edp_restore(&fresh, &r);
    CHECK(fresh.r[0].rec.status == EDP_REC_REVOKED);
    CHECK(edp_undo(&fresh, 0, B[0].eng.cfg.assignment_id) == EDP_ERR_NOT_FOUND);
}

int main(void)
{
    test_codec();
    test_100_pairs();
    test_manual();
    test_bystander_and_intent();
    test_wrong_event_and_auth();
    test_four_person();
    test_clock_and_timing();
    test_link_loss_and_storage();
    test_repeat_replay_duplicate();
    test_undo();
    test_undo_binding();
    printf("%d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
