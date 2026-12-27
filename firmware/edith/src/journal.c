#if !defined(_WIN32) && !defined(ESP_PLATFORM) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif
#include "journal.h"
#include <errno.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#endif

// Record layout, little endian: magic, type, flags (bit 0 acknowledged), len, seq, op, event,
// assignment, subject, payload (zero filled), CRC-32 of everything before it, commit = ~CRC.
#define REC      J_RECORD_SIZE
#define HDR      J_HEADER_SIZE
#define O_TYPE   4
#define O_FLAGS  5
#define O_LEN    6
#define O_SEQ    8
#define O_OP     12
#define O_EVENT  28
#define O_ASSIGN 44
#define O_SUBJ   60
#define O_DATA   76
#define O_CRC    172
#define O_COMMIT 176

static const uint8_t rec_magic[4] = {'E', 'J', 'R', '1'};
static const uint8_t sealed[4] = {'E', 'J', 'N', 'L'}, provisional[4] = {'E', 'J', 'N', 'P'};

static uint32_t crc32(const uint8_t *p, uint32_t n) {
    uint32_t c = 0xffffffffu;
    while (n--) {
        c ^= *p++;
        for (int k = 0; k < 8; k++)
            c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
    }
    return ~c;
}

static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v, p[1] = (uint8_t)(v >> 8), p[2] = (uint8_t)(v >> 16),
    p[3] = (uint8_t)(v >> 24);
}

static uint32_t get32(const uint8_t *p) {
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void seal_record(uint8_t *b) {
    uint32_t c = crc32(b, O_CRC);
    put32(b + O_CRC, c);
    put32(b + O_COMMIT, ~c);
}

static void encode(uint8_t *b, uint8_t type, uint8_t flags, uint32_t seq, const j_record_t *r,
                   const uint8_t *op) {
    memset(b, 0, REC);
    memcpy(b, rec_magic, 4);
    b[O_TYPE] = type, b[O_FLAGS] = flags;
    put32(b + O_SEQ, seq);
    memcpy(b + O_OP, op, J_ID_LEN);
    if (r) {
        b[O_LEN] = (uint8_t)r->len, b[O_LEN + 1] = (uint8_t)(r->len >> 8);
        memcpy(b + O_EVENT, r->event, J_ID_LEN);
        memcpy(b + O_ASSIGN, r->assignment, J_ID_LEN);
        memcpy(b + O_SUBJ, r->subject, J_ID_LEN);
        memcpy(b + O_DATA, r->payload, r->len);
    }
    seal_record(b);
}

static bool valid(const uint8_t *b) {
    uint32_t c = crc32(b, O_CRC);
    unsigned len = b[O_LEN] | b[O_LEN + 1] << 8;
    return !memcmp(b, rec_magic, 4) && get32(b + O_CRC) == c && get32(b + O_COMMIT) == ~c &&
           b[O_TYPE] >= J_RECEIPT && b[O_TYPE] <= J_ACK && b[O_FLAGS] <= 1 && len <= J_MAX_PAYLOAD;
}

static void decode(const uint8_t *b, j_record_t *r) {
    memset(r, 0, sizeof *r);
    r->type = b[O_TYPE];
    r->len = (uint16_t)(b[O_LEN] | b[O_LEN + 1] << 8);
    memcpy(r->op, b + O_OP, J_ID_LEN);
    memcpy(r->event, b + O_EVENT, J_ID_LEN);
    memcpy(r->assignment, b + O_ASSIGN, J_ID_LEN);
    memcpy(r->subject, b + O_SUBJ, J_ID_LEN);
    memcpy(r->payload, b + O_DATA, r->len);
}

static bool same(const j_record_t *a, const j_record_t *b) {
    return a->type == b->type && a->len == b->len && !memcmp(a->event, b->event, J_ID_LEN) &&
           !memcmp(a->assignment, b->assignment, J_ID_LEN) &&
           !memcmp(a->subject, b->subject, J_ID_LEN) && !memcmp(a->payload, b->payload, a->len);
}

static void header(uint8_t *h, uint32_t gen) {
    memcpy(h, provisional, 4);
    put32(h + 4, gen);
    put32(h + 8, REC);
    put32(h + 12, crc32(h + 4, 8));
}

// ---- media access, counted ----

static int wr(journal_t *j, int f, uint32_t off, const void *b, uint32_t n) {
    j->bytes_written += n;
    return j->io->write(j->io->ctx, f, off, b, n);
}

static int sync_file(journal_t *j, int f) {
    j->syncs++;
    return j->io->sync(j->io->ctx, f);
}

// Body, sync, commit marker, sync: a cut anywhere leaves either nothing or a partial record.
static j_result_t put_record(journal_t *j, int f, uint32_t off, const uint8_t *b) {
    if (wr(j, f, off, b, O_COMMIT) || sync_file(j, f) ||
        wr(j, f, off + O_COMMIT, b + O_COMMIT, REC - O_COMMIT) || sync_file(j, f)) {
        j->stale = true;
        return J_IO;
    }
    return J_OK;
}

// ---- replay ----

enum { F_FREE, F_SEALED, F_BAD, F_IO };

static int probe(journal_t *j, int f, uint32_t *gen) {
    long n = j->io->size(j->io->ctx, f);
    uint8_t h[HDR];
    if (n < -1) return F_IO; // never mistake an unreadable file for a missing one
    if (n <= 0) return F_FREE;
    if (j->io->read(j->io->ctx, f, 0, h, n < HDR ? (uint32_t)n : HDR)) return F_IO;
    if (n < HDR) // a header write or a clear that was cut short
        return !memcmp(h, sealed, n < 3 ? (size_t)n : 3) && (n < 4 || h[3] == 'L' || h[3] == 'P')
                   ? F_FREE
                   : F_BAD;
    if (!memcmp(h, provisional, 4)) return F_FREE; // compaction that never sealed
    *gen = get32(h + 4);
    if (memcmp(h, sealed, 4) || get32(h + 12) != crc32(h + 4, 8) || get32(h + 8) != REC || !*gen)
        return F_BAD;
    return F_SEALED;
}

static bool apply(journal_t *j, const uint8_t *b, uint32_t off) {
    int i = journal_find(j, b + O_OP);
    if (b[O_TYPE] == J_ACK) {
        if (i < 0) return false;
        j->e[i].acked = true;
        return true;
    }
    if (i >= 0 || j->count == J_MAX_RECORDS) return false;
    j_entry_t *e = &j->e[j->count++];
    memcpy(e->op, b + O_OP, J_ID_LEN);
    memcpy(e->subject, b + O_SUBJ, J_ID_LEN);
    e->type = b[O_TYPE];
    e->acked = b[O_FLAGS] & 1;
    e->seq = get32(b + O_SEQ);
    e->off = off;
    return true;
}

static j_result_t load(journal_t *j) {
    int kind[2];
    uint32_t gen[2] = {0, 0};
    j->count = 0, j->active = -1, j->gen = 0, j->end = 0, j->seq = 1;
    j->damaged = j->torn = j->stale = false;
    for (int f = 0; f < 2; f++) {
        kind[f] = probe(j, f, &gen[f]);
        if (kind[f] == F_IO) {
            j->stale = true;
            return J_IO;
        }
        if (kind[f] == F_BAD) j->damaged = true;
    }
    if (kind[0] == F_SEALED && kind[1] == F_SEALED && gen[0] == gen[1]) j->damaged = true;
    for (int f = 0; f < 2; f++)
        if (kind[f] == F_SEALED && (j->active < 0 || gen[f] > j->gen))
            j->active = f, j->gen = gen[f];
    if (j->active < 0) return j->damaged ? J_DAMAGED : J_OK;

    long n = j->io->size(j->io->ctx, j->active);
    uint32_t off = HDR, last = 0;
    uint8_t b[REC];
    while ((long)off < n) {
        if (n - (long)off < REC) {
            j->torn = true;
            break;
        }
        if (j->io->read(j->io->ctx, j->active, off, b, REC)) {
            j->stale = true;
            return J_IO;
        }
        if (!valid(b) || get32(b + O_SEQ) <= last || !apply(j, b, off)) {
            j->damaged = true;
            break;
        }
        last = get32(b + O_SEQ);
        off += REC;
    }
    j->end = off, j->seq = last + 1;
    return j->damaged ? J_DAMAGED : J_OK;
}

j_result_t journal_open(journal_t *j, const j_io_t *io, uint32_t limit) {
    if (!j || !io) return J_INVALID;
    memset(j, 0, sizeof *j);
    j->io = io, j->limit = limit;
    return load(j);
}

// ---- writes ----

static j_result_t ready(journal_t *j) {
    if (!j || !j->io) return J_INVALID;
    if (j->stale && load(j) == J_IO) return J_IO;
    return j->damaged ? J_DAMAGED : J_OK;
}

// Copy every entry, acknowledged flags folded in, to the other file; verify; then seal. Also
// creates the first generation when the store is empty.
static j_result_t compact(journal_t *j) {
    int from = j->active, to = from < 0 ? 0 : !from;
    uint32_t size = HDR + (uint32_t)j->count * REC;
    uint8_t h[HDR], b[REC];
    if (size > j->limit) return J_FULL;
    header(h, j->gen + 1);
    if (j->io->clear(j->io->ctx, to) || wr(j, to, 0, h, HDR)) goto fail;
    for (unsigned i = 0; i < j->count; i++) {
        if (j->io->read(j->io->ctx, from, j->e[i].off, b, REC)) goto fail;
        if (!valid(b) || memcmp(b + O_OP, j->e[i].op, J_ID_LEN)) {
            j->damaged = true; // the active file changed under us
            return J_DAMAGED;
        }
        b[O_FLAGS] = j->e[i].acked;
        seal_record(b);
        if (wr(j, to, HDR + i * REC, b, REC)) goto fail;
    }
    if (sync_file(j, to)) goto fail;
    for (unsigned i = 0; i < j->count; i++) {
        if (j->io->read(j->io->ctx, to, HDR + i * REC, b, REC)) goto fail;
        if (!valid(b) || memcmp(b + O_OP, j->e[i].op, J_ID_LEN) || b[O_FLAGS] != j->e[i].acked)
            goto fail;
    }
    if (wr(j, to, 3, "L", 1) || sync_file(j, to)) goto fail; // one byte: sealed or not
    j->active = to, j->gen++, j->end = size;
    for (unsigned i = 0; i < j->count; i++)
        j->e[i].off = HDR + i * REC;
    if (from >= 0) j->io->clear(j->io->ctx, from); // lower generation; harmless if it stays
    return J_OK;
fail:
    j->stale = true;
    return J_IO;
}

static j_result_t room(journal_t *j) {
    if (j->active >= 0 && j->end + REC <= j->limit) return J_OK;
    if (HDR + (j->count + 1u) * REC > j->limit) return J_FULL; // compaction cannot help
    j_result_t s = compact(j);
    if (s) return s;
    return j->end + REC <= j->limit ? J_OK : J_FULL;
}

j_result_t journal_append(journal_t *j, const j_record_t *r) {
    if (!r || (r->type != J_RECEIPT && r->type != J_REVOKE) || r->len > J_MAX_PAYLOAD)
        return J_INVALID;
    j_result_t s = ready(j);
    if (s) return s;
    int i = journal_find(j, r->op);
    if (i >= 0) {
        j_record_t old;
        if ((s = journal_read(j, (unsigned)i, &old))) return s;
        return same(&old, r) ? J_DUPLICATE : J_CONFLICT;
    }
    if (j->count == J_MAX_RECORDS) return J_FULL;
    if ((s = room(j))) return s;
    uint8_t b[REC];
    encode(b, r->type, 0, j->seq, r, r->op);
    if ((s = put_record(j, j->active, j->end, b))) return s;
    apply(j, b, j->end);
    j->end += REC, j->seq++;
    return J_OK;
}

j_result_t journal_ack(journal_t *j, const uint8_t op[J_ID_LEN]) {
    if (!op) return J_INVALID;
    j_result_t s = ready(j);
    if (s) return s;
    int i = journal_find(j, op);
    if (i < 0) return J_UNKNOWN_OP;
    if (j->e[i].acked) return J_DUPLICATE;
    if (j->end + REC > j->limit) { // no room for an ack record: fold it into a compacted copy
        j->e[i].acked = true;
        if ((s = compact(j))) j->e[i].acked = false;
        return s;
    }
    uint8_t b[REC];
    encode(b, J_ACK, 0, j->seq, NULL, op);
    if ((s = put_record(j, j->active, j->end, b))) return s;
    j->e[i].acked = true;
    j->end += REC, j->seq++;
    return J_OK;
}

// ---- queries ----

j_result_t journal_read(const journal_t *j, unsigned index, j_record_t *out) {
    uint8_t b[REC];
    if (!j || !j->io || !out || index >= j->count) return J_INVALID;
    if (j->io->read(j->io->ctx, j->active, j->e[index].off, b, REC)) return J_IO;
    if (!valid(b) || memcmp(b + O_OP, j->e[index].op, J_ID_LEN)) return J_DAMAGED;
    decode(b, out);
    return J_OK;
}

int journal_find(const journal_t *j, const uint8_t op[J_ID_LEN]) {
    for (unsigned i = 0; i < j->count; i++)
        if (!memcmp(j->e[i].op, op, J_ID_LEN)) return (int)i;
    return -1;
}

j_state_t journal_state(const journal_t *j, const uint8_t subject[J_ID_LEN]) {
    j_state_t s = J_NONE;
    for (unsigned i = 0; i < j->count; i++) {
        const j_entry_t *e = &j->e[i];
        if (memcmp(e->subject, subject, J_ID_LEN)) continue;
        if (e->type == J_REVOKE) return J_REVOKED;
        if (e->acked)
            s = J_SAVED;
        else if (s == J_NONE)
            s = J_PENDING;
    }
    return s;
}

unsigned journal_pending(const journal_t *j) {
    unsigned n = 0;
    for (unsigned i = 0; i < j->count; i++)
        n += !j->e[i].acked;
    return n;
}

const char *journal_result_name(j_result_t r) {
    static const char *const names[] = {"OK",      "DUPLICATE", "CONFLICT", "UNKNOWN_OP",
                                        "INVALID", "FULL",      "DAMAGED",  "IO"};
    return (unsigned)r < sizeof names / sizeof names[0] ? names[r] : "?";
}

// ---- stdio files ----

static int f_read(void *ctx, int file, uint32_t off, void *buf, uint32_t n) {
    FILE *f = fopen(((j_files_t *)ctx)->path[file], "rb");
    int ok = f && !fseek(f, (long)off, SEEK_SET) && fread(buf, 1, n, f) == n;
    if (f) fclose(f);
    return ok ? 0 : -1;
}

static int finish_write(FILE *f) {
    int ok = fflush(f) == 0;
#ifdef _WIN32
    if (ok) ok = _commit(_fileno(f)) == 0;
#else
    if (ok) ok = fsync(fileno(f)) == 0;
#endif
    return fclose(f) == 0 && ok ? 0 : -1;
}

static int f_write(void *ctx, int file, uint32_t off, const void *buf, uint32_t n) {
    const char *p = ((j_files_t *)ctx)->path[file];
    FILE *f = fopen(p, "r+b");
    if (!f && errno == ENOENT && off == 0) f = fopen(p, "w+b");
    if (!f) return -1;
    int ok = !fseek(f, 0, SEEK_END) && ftell(f) >= (long)off && !fseek(f, (long)off, SEEK_SET) &&
             fwrite(buf, 1, n, f) == n;
    return finish_write(f) == 0 && ok ? 0 : -1;
}

static int f_sync(void *ctx, int file) {
    (void)ctx, (void)file;
    return 0;
}

static int f_clear(void *ctx, int file) {
    FILE *f = fopen(((j_files_t *)ctx)->path[file], "wb");
    return f ? finish_write(f) : -1;
}

static long f_size(void *ctx, int file) {
    errno = 0;
    FILE *f = fopen(((j_files_t *)ctx)->path[file], "rb");
    long n = -2;
    if (!f) return errno == ENOENT ? -1 : -2;
    if (!fseek(f, 0, SEEK_END)) n = ftell(f);
    fclose(f);
    return n;
}

void journal_files(j_files_t *f, const char *dir) {
    for (int i = 0; i < 2;
         i++) { // a path too long fails every call rather than naming another file
        int n = snprintf(f->path[i], sizeof f->path[i], "%s/J%d.BIN", dir, i);
        if (n < 0 || (size_t)n >= sizeof f->path[i]) f->path[i][0] = 0;
    }
    f->io = (j_io_t){f, f_read, f_write, f_sync, f_clear, f_size};
}
