// Host tests for the B03 journal: synthetic records over an in-memory medium that can lose power at
// any write, plus one pass over real files when a scratch folder is given.
#include "journal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            printf("FAIL line %d: %s\n", __LINE__, #c);                                            \
            fails++;                                                                               \
        }                                                                                          \
    } while (0)

// ---- medium: two files; a cut at mutation `cut` applies none, half or all of that write ----

#define CAP 16384
typedef struct {
    uint8_t d[2][CAP], s[2][CAP]; // current and last synced contents
    long n[2], sn[2];             // sizes, -1 absent
    int muts, cut, tear;
    int dead, unreadable;
} mem_t;

static int m_read(void *ctx, int f, uint32_t off, void *buf, uint32_t n) {
    mem_t *m = ctx;
    if (m->dead || (long)(off + n) > m->n[f]) return -1;
    memcpy(buf, m->d[f] + off, n);
    return 0;
}

static int m_cut(mem_t *m) {
    return m->muts++ == m->cut;
}

static int m_write(void *ctx, int f, uint32_t off, const void *buf, uint32_t n) {
    mem_t *m = ctx;
    if (m->dead || (long)off > (m->n[f] < 0 ? 0 : m->n[f]) || off + n > CAP) return -1;
    int cut = m_cut(m);
    uint32_t k = !cut ? n : m->tear == 0 ? 0 : m->tear == 1 ? n / 2 : n;
    memcpy(m->d[f] + off, buf, k);
    if (m->n[f] < (long)(off + k)) m->n[f] = (long)(off + k);
    if (cut) m->dead = 1;
    return cut ? -1 : 0;
}

static int m_sync(void *ctx, int f) {
    mem_t *m = ctx;
    if (m->dead) return -1;
    memcpy(m->s[f], m->d[f], CAP);
    m->sn[f] = m->n[f];
    return 0;
}

static int m_clear(void *ctx, int f) {
    mem_t *m = ctx;
    if (m->dead) return -1;
    int cut = m_cut(m);
    if (!cut || m->tear) m->n[f] = 0;
    if (cut) m->dead = 1;
    return cut ? -1 : 0;
}

static long m_size(void *ctx, int f) {
    mem_t *m = ctx;
    return m->unreadable ? -2 : m->n[f];
}

static mem_t mem, snap;
static const j_io_t mio = {&mem, m_read, m_write, m_sync, m_clear, m_size};

static void m_reset(void) {
    memset(&mem, 0, sizeof mem);
    mem.n[0] = mem.n[1] = mem.sn[0] = mem.sn[1] = -1;
    mem.cut = -1;
}

// Power returns. lose: writes since the last sync are lost, as with an unflushed cache.
static void m_reboot(int lose) {
    if (lose)
        for (int f = 0; f < 2; f++)
            memcpy(mem.d[f], mem.s[f], CAP), mem.n[f] = mem.sn[f];
    mem.dead = 0, mem.cut = -1, mem.muts = 0;
}

static int m_same(const mem_t *a, const mem_t *b) {
    for (int f = 0; f < 2; f++)
        if (a->n[f] != b->n[f] || (a->n[f] > 0 && memcmp(a->d[f], b->d[f], (size_t)a->n[f])))
            return 0;
    return 1;
}

// ---- synthetic records ----

static void id(uint8_t *out, const char *tag, int n) {
    char s[J_ID_LEN + 1];
    memset(out, 0, J_ID_LEN);
    snprintf(s, sizeof s, "%s-%02d", tag, n);
    memcpy(out, s, strlen(s));
}

static j_record_t rec(int type, int op, char subject) {
    j_record_t r;
    memset(&r, 0, sizeof r);
    r.type = (uint8_t)type;
    id(r.op, "OP", op);
    id(r.event, "EV", 3);
    id(r.assignment, "AS", op);
    id(r.subject, "SUBJ", subject);
    r.len = (uint16_t)snprintf((char *)r.payload, J_MAX_PAYLOAD, "synthetic evidence %d", op);
    return r;
}

static j_result_t ack(journal_t *j, int op) {
    uint8_t o[J_ID_LEN];
    id(o, "OP", op);
    return journal_ack(j, o);
}

static j_state_t state(const journal_t *j, char subject) {
    uint8_t s[J_ID_LEN];
    id(s, "SUBJ", subject);
    return journal_state(j, s);
}

static int has(const journal_t *j, int op, int acked) {
    uint8_t o[J_ID_LEN];
    id(o, "OP", op);
    int i = journal_find(j, o);
    return i >= 0 && (!acked || j->e[i].acked);
}

static int same_index(const journal_t *a, const journal_t *b) {
    if (a->count != b->count || a->gen != b->gen || a->end != b->end) return 0;
    for (unsigned i = 0; i < a->count; i++)
        if (memcmp(a->e[i].op, b->e[i].op, J_ID_LEN) || a->e[i].type != b->e[i].type ||
            a->e[i].acked != b->e[i].acked || a->e[i].seq != b->e[i].seq)
            return 0;
    return 1;
}

static journal_t j, k;

// ---- power cut at every write boundary, then reboot twice and replay the same requests ----

// Receipts (R), revocations (V) and acknowledgements (K). With room for 9 records the script
// compacts on an append twice and folds an acknowledgement into a compaction once.
typedef struct {
    char kind, subject;
    int op;
} step_t;
static const step_t script[] = {
    {'R', 'A', 1}, {'R', 'B', 2}, {'K', 0, 1},   {'V', 'B', 3}, {'K', 0, 2},
    {'R', 'C', 4}, {'V', 'D', 5}, {'R', 'D', 6}, {'K', 0, 3},   {'R', 'E', 7},
    {'K', 0, 7},   {'K', 0, 4},   {'R', 'F', 8}, {'K', 0, 8},   {'K', 0, 6},
};
#define STEPS  (int)(sizeof script / sizeof script[0])
#define LIMIT9 (J_HEADER_SIZE + 9 * J_RECORD_SIZE)

static j_result_t run_step(journal_t *jj, const step_t *s) {
    if (s->kind == 'K') return ack(jj, s->op);
    j_record_t r = rec(s->kind == 'R' ? J_RECEIPT : J_REVOKE, s->op, s->subject);
    return journal_append(jj, &r);
}

static void check_final(const journal_t *jj) {
    CHECK(jj->count == 8 && journal_pending(jj) == 1 && !jj->damaged);
    for (int op = 1; op <= 8; op++)
        CHECK(has(jj, op, op != 5));
    CHECK(state(jj, 'A') == J_SAVED && state(jj, 'B') == J_REVOKED);
    CHECK(state(jj, 'C') == J_SAVED && state(jj, 'D') == J_REVOKED);
    CHECK(state(jj, 'E') == J_SAVED && state(jj, 'F') == J_SAVED && state(jj, 'G') == J_NONE);
}

static void test_power_cuts(void) {
    m_reset();
    CHECK(journal_open(&j, &mio, LIMIT9) == J_OK);
    for (int i = 0; i < STEPS; i++)
        CHECK(run_step(&j, &script[i]) == J_OK);
    check_final(&j);
    CHECK(j.gen == 4); // created, then three compactions
    printf("script: %d requests, %u bytes written, %u syncs, %d writes\n", STEPS,
           (unsigned)j.bytes_written, (unsigned)j.syncs, mem.muts);
    int total = mem.muts, runs = 0;

    // mode 0: reboot, writes kept; 1: reboot, unsynced writes lost; 2: the medium recovers without
    // a reboot and the same journal_t carries on.
    for (int mode = 0; mode < 3; mode++)
        for (int tear = 0; tear < 3; tear++)
            for (int cut = 0; cut < total; cut++) {
                int done[STEPS] = {0}, n;
                m_reset();
                mem.cut = cut, mem.tear = tear;
                CHECK(journal_open(&j, &mio, LIMIT9) == J_OK);
                for (n = 0; n < STEPS; n++) {
                    j_result_t r = run_step(&j, &script[n]);
                    if (r == J_IO) break;
                    CHECK(r == J_OK);
                    done[n] = 1;
                }
                CHECK(mem.dead); // every cut lands inside the script
                runs++;

                if (mode == 2) {
                    mem.dead = 0, mem.cut = -1;
                } else {
                    m_reboot(mode);
                    snap = mem;
                    CHECK(journal_open(&j, &mio, LIMIT9) == J_OK && !j.damaged);
                    CHECK(m_same(&mem, &snap));     // replay never writes
                    for (int i = 0; i < STEPS; i++) // every confirmed request survived the cut
                        if (done[i]) CHECK(has(&j, script[i].op, script[i].kind == 'K'));
                    CHECK(journal_open(&k, &mio, LIMIT9) == J_OK && same_index(&j, &k));
                }

                for (int i = 0; i < STEPS; i++) { // the sender retries everything
                    j_result_t r = run_step(&j, &script[i]);
                    CHECK(r == J_OK || r == J_DUPLICATE);
                    if (done[i]) CHECK(r == J_DUPLICATE);
                }
                check_final(&j);
                m_reboot(0);
                CHECK(journal_open(&k, &mio, LIMIT9) == J_OK && same_index(&j, &k));
                check_final(&k);
            }
    printf("power cuts: %d runs over %d write boundaries\n", runs, total);
}

// ---- single behaviours ----

static void test_basic(void) {
    m_reset();
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK && j.active < 0 && j.count == 0);
    CHECK(mem.n[0] == -1 && mem.n[1] == -1); // opening an empty store creates nothing
    j_record_t a = rec(J_RECEIPT, 1, 'A'), b = a, out;
    CHECK(journal_append(&j, &a) == J_OK && j.count == 1 && journal_pending(&j) == 1);
    CHECK(journal_read(&j, 0, &out) == J_OK && out.len == a.len &&
          !memcmp(out.payload, a.payload, a.len) && !memcmp(out.subject, a.subject, J_ID_LEN));
    uint32_t written = j.bytes_written;
    CHECK(journal_append(&j, &a) == J_DUPLICATE && j.bytes_written == written);
    b.payload[0] ^= 1;
    CHECK(journal_append(&j, &b) == J_CONFLICT);
    b = a, b.type = J_REVOKE;
    CHECK(journal_append(&j, &b) == J_CONFLICT);
    b = a, b.assignment[0] ^= 1;
    CHECK(journal_append(&j, &b) == J_CONFLICT && j.count == 1 && j.bytes_written == written);
    CHECK(ack(&j, 9) == J_UNKNOWN_OP);
    CHECK(ack(&j, 1) == J_OK && state(&j, 'A') == J_SAVED && journal_pending(&j) == 0);
    CHECK(ack(&j, 1) == J_DUPLICATE);
    b = a, b.type = J_ACK;
    CHECK(journal_append(&j, &b) == J_INVALID);
    b = rec(J_RECEIPT, 2, 'B'), b.len = J_MAX_PAYLOAD + 1;
    CHECK(journal_append(&j, &b) == J_INVALID);
    b.len = J_MAX_PAYLOAD; // a full evidence payload fits
    CHECK(journal_append(&j, &b) == J_OK && journal_read(&j, 1, &out) == J_OK &&
          out.len == J_MAX_PAYLOAD);
    CHECK(journal_open(&k, &mio, J_DEFAULT_LIMIT) == J_OK && same_index(&j, &k));
    CHECK(journal_append(&k, &a) == J_DUPLICATE); // still idempotent after a reboot
}

static void test_revocation(void) {
    m_reset();
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK);
    j_record_t r1 = rec(J_RECEIPT, 1, 'A'), v1 = rec(J_REVOKE, 2, 'A');
    j_record_t v2 = rec(J_REVOKE, 3, 'B'), r2 = rec(J_RECEIPT, 4, 'B');
    CHECK(journal_append(&j, &r1) == J_OK && state(&j, 'A') == J_PENDING);
    CHECK(journal_append(&j, &v1) == J_OK && state(&j, 'A') == J_REVOKED);
    CHECK(journal_append(&j, &v2) == J_OK);
    CHECK(journal_append(&j, &r2) == J_OK && state(&j, 'B') == J_REVOKED); // late receipt loses
    CHECK(ack(&j, 4) == J_OK && ack(&j, 1) == J_OK && state(&j, 'B') == J_REVOKED);
    CHECK(journal_open(&k, &mio, J_DEFAULT_LIMIT) == J_OK);
    CHECK(state(&k, 'A') == J_REVOKED && state(&k, 'B') == J_REVOKED && journal_pending(&k) == 2);
}

static void test_full(void) {
    m_reset();
    CHECK(journal_open(&j, &mio, J_HEADER_SIZE + 3 * J_RECORD_SIZE) == J_OK);
    for (int op = 1; op <= 3; op++) {
        j_record_t r = rec(J_RECEIPT, op, 'A');
        CHECK(journal_append(&j, &r) == J_OK);
    }
    j_record_t r4 = rec(J_RECEIPT, 4, 'B');
    CHECK(journal_append(&j, &r4) == J_FULL);
    for (int op = 1; op <= 3; op++) // no room for ack records: each is folded into a compaction
        CHECK(ack(&j, op) == J_OK);
    CHECK(journal_pending(&j) == 0 && j.gen == 4);
    CHECK(journal_append(&j, &r4) == J_FULL);
    CHECK(journal_open(&k, &mio, J_HEADER_SIZE + 3 * J_RECORD_SIZE) == J_OK && same_index(&j, &k));
    CHECK(journal_pending(&k) == 0 && k.count == 3);

    m_reset(); // slots run out before bytes at the default limit
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK);
    for (int op = 0; op < J_MAX_RECORDS; op++) {
        j_record_t r = rec(J_RECEIPT, op, 'A');
        CHECK(journal_append(&j, &r) == J_OK);
    }
    j_record_t extra = rec(J_RECEIPT, 99, 'A');
    CHECK(journal_append(&j, &extra) == J_FULL && j.count == J_MAX_RECORDS);
    CHECK(ack(&j, 0) == J_OK);
    CHECK(journal_open(&k, &mio, J_DEFAULT_LIMIT) == J_OK && k.count == J_MAX_RECORDS);
}

static void build(int records) {
    m_reset();
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK);
    for (int op = 1; op <= records; op++) {
        j_record_t r = rec(J_RECEIPT, op, 'A');
        CHECK(journal_append(&j, &r) == J_OK);
    }
}

static void test_torn(void) {
    for (int tear = 0; tear < 3; tear++)
        for (int write = 0; write < 2; write++) { // cut the body or the commit marker
            build(2);
            j_record_t r = rec(J_RECEIPT, 3, 'A');
            mem.cut = mem.muts + write, mem.tear = tear;
            CHECK(journal_append(&j, &r) == J_IO);
            m_reboot(0);
            int committed = write == 1 && tear == 2;
            CHECK(journal_open(&k, &mio, J_DEFAULT_LIMIT) == J_OK && !k.damaged);
            CHECK(k.count == 2 + committed && k.torn == (!committed && (write || tear)));
            j_record_t r4 = rec(J_RECEIPT, 4, 'A');
            CHECK(journal_append(&k, &r4) == J_OK); // overwrites the torn tail
            CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK && !j.torn && !j.damaged);
            CHECK(j.count == 3 + committed && has(&j, 4, 0));
        }
}

static void corrupt_at(long off, int file) {
    build(4);
    mem.d[file][off] ^= 0x40;
    snap = mem;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED && j.damaged);
    j_record_t r = rec(J_RECEIPT, 9, 'A');
    CHECK(journal_append(&j, &r) == J_DAMAGED && ack(&j, 1) == J_DAMAGED);
    CHECK(m_same(&mem, &snap)); // read-only
}

static void test_corrupt(void) {
    corrupt_at(J_HEADER_SIZE + J_RECORD_SIZE + 50, 0); // middle record
    CHECK(j.count == 1);
    corrupt_at(J_HEADER_SIZE + 3 * J_RECORD_SIZE + 20, 0); // last record, fully written
    CHECK(j.count == 3);
    corrupt_at(J_HEADER_SIZE + 4 * J_RECORD_SIZE - 1, 0); // last commit marker
    corrupt_at(5, 0);                                     // header generation
    build(3);                                             // valid records out of order
    uint8_t tmp[J_RECORD_SIZE], *r2 = mem.d[0] + J_HEADER_SIZE + J_RECORD_SIZE;
    memcpy(tmp, r2, J_RECORD_SIZE), memcpy(r2, r2 + J_RECORD_SIZE, J_RECORD_SIZE);
    memcpy(r2 + J_RECORD_SIZE, tmp, J_RECORD_SIZE);
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED && j.count == 2);
    build(1);
    mem.n[0] = J_HEADER_SIZE + J_RECORD_SIZE + 100; // 100 bytes of garbage after the last commit
    memset(mem.d[0] + J_HEADER_SIZE + J_RECORD_SIZE, 0xa5, 100);
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK && j.torn); // shorter: a torn tail
    mem.n[0] = J_HEADER_SIZE + 2 * J_RECORD_SIZE;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED); // a full record's worth: corrupt
}

static void test_unidentified(void) {
    static const char user[] = "notes from the user, not ours\n";
    m_reset();
    memcpy(mem.d[0], user, sizeof user), mem.n[0] = sizeof user;
    snap = mem;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED);
    j_record_t r = rec(J_RECEIPT, 1, 'A');
    CHECK(journal_append(&j, &r) == J_DAMAGED && m_same(&mem, &snap));

    build(2); // a valid store beside an unknown second file
    memcpy(mem.d[1], user, sizeof user), mem.n[1] = sizeof user;
    snap = mem;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED && j.count == 2);
    CHECK(journal_append(&j, &r) == J_DAMAGED && m_same(&mem, &snap));

    m_reset(); // a header cut short is ours and free
    memcpy(mem.d[0], "EJN", 3), mem.n[0] = 3;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_OK && journal_append(&j, &r) == J_OK);
    m_reset();
    memcpy(mem.d[0], "EJX", 3), mem.n[0] = 3;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_DAMAGED);

    m_reset(); // unreadable media is never taken for an empty store
    mem.unreadable = 1;
    CHECK(journal_open(&j, &mio, J_DEFAULT_LIMIT) == J_IO);
    CHECK(journal_append(&j, &r) == J_IO && mem.n[0] == -1 && mem.n[1] == -1);
}

// Real files through C stdio, in a folder the test script empties first.
static void test_files(const char *dir) {
    static j_files_t files;
    journal_files(&files, dir);
    const uint32_t limit = J_HEADER_SIZE + 5 * J_RECORD_SIZE; // R1 K1 R2 K2 R3, compact, R4 R5
    CHECK(journal_open(&j, &files.io, limit) == J_OK && j.active < 0);
    for (int op = 1; op <= 5; op++) {
        j_record_t r = rec(J_RECEIPT, op, 'A');
        CHECK(journal_append(&j, &r) == J_OK);
        if (op < 3) CHECK(ack(&j, op) == J_OK);
    }
    j_record_t again = rec(J_RECEIPT, 2, 'A');
    CHECK(journal_append(&j, &again) == J_DUPLICATE && j.gen == 2 && j.active == 1);
    CHECK(files.io.size(&files, 0) == 0); // the old generation was freed
    CHECK(journal_open(&k, &files.io, limit) == J_OK && same_index(&j, &k));
    CHECK(k.count == 5 && journal_pending(&k) == 3 && !k.torn);
}

int main(int argc, char **argv) {
    test_basic();
    test_revocation();
    test_full();
    test_torn();
    test_corrupt();
    test_unidentified();
    test_power_cuts();
    if (argc > 1) test_files(argv[1]);
    printf(fails ? "journal: %d FAILED\n" : "journal: all tests passed\n", fails);
    return fails != 0;
}
