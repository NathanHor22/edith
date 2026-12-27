#pragma once
#include <stdbool.h>
#include <stdint.h>

// Bounded, power-cut-safe append-only journal for connection receipts. Portable C, host tested.
//
// Media: two generation files (0 and 1) behind j_io_t. Each starts with a 16-byte header; the
// sealed header with the highest generation is active. Records have a fixed size. Each is written
// as body plus CRC, synced, then a 4-byte commit marker, synced. Replay keeps committed records in
// order. A partial record at the end is a torn tail and is overwritten by the next record. Any
// other invalid record, an unidentified file or a damaged header makes the journal read-only.
//
// Acknowledgements are appended as records. Compaction, run only when the active file is full,
// copies every receipt and revocation, with its acknowledged flag folded in, to the other file
// under a provisional header. It verifies the copy, then seals it with the next generation before
// freeing the old file. Receipts and revocations are never dropped, so duplicate and conflict
// checks and revocations hold until the store is retired; the store is bounded by J_MAX_RECORDS.
#define J_ID_LEN        16
#define J_MAX_PAYLOAD   96  // evidence bytes per record
#define J_MAX_RECORDS   64  // receipts plus revocations per store
#define J_RECORD_SIZE   180 // bytes on media per record, acknowledgements included
#define J_HEADER_SIZE   16
#define J_DEFAULT_LIMIT 16384u // bytes per generation file

enum { J_RECEIPT = 1, J_REVOKE = 2, J_ACK = 3 };

typedef enum {
    J_OK,
    J_DUPLICATE,  // same operation ID and content (or already acknowledged): nothing written
    J_CONFLICT,   // same operation ID, different content: refused
    J_UNKNOWN_OP, // acknowledgement for an operation not in the journal
    J_INVALID,    // malformed request
    J_FULL,       // no room even after compaction
    J_DAMAGED,    // corrupt or unidentified media: read-only
    J_IO,         // a read or write failed: nothing may be assumed stored; retry the same request
} j_result_t;

typedef enum { J_NONE, J_PENDING, J_SAVED, J_REVOKED } j_state_t;

// A receipt, or a revocation that cancels every receipt for its subject, whatever the order.
typedef struct {
    uint8_t type; // J_RECEIPT or J_REVOKE
    uint8_t op[J_ID_LEN], event[J_ID_LEN], assignment[J_ID_LEN], subject[J_ID_LEN];
    uint16_t len;
    uint8_t payload[J_MAX_PAYLOAD];
} j_record_t;

// Two files addressed by offset. All return 0 on success, -1 on failure. size returns -1 if the
// file does not exist and -2 if that cannot be told. write creates the file if needed and never
// leaves a gap. clear empties (or creates) a file and is only used on files the journal has
// identified as its own.
typedef struct {
    void *ctx;
    int (*read)(void *ctx, int file, uint32_t off, void *buf, uint32_t n);
    int (*write)(void *ctx, int file, uint32_t off, const void *buf, uint32_t n);
    int (*sync)(void *ctx, int file);
    int (*clear)(void *ctx, int file);
    long (*size)(void *ctx, int file);
} j_io_t;

typedef struct {
    uint8_t op[J_ID_LEN], subject[J_ID_LEN];
    uint8_t type;
    bool acked;
    uint32_t seq, off;
} j_entry_t;

typedef struct {
    const j_io_t *io;
    uint32_t limit, gen, end, seq;
    int active;   // file holding the current generation, -1 while the store is empty
    bool damaged; // corrupt or unidentified media: no writes
    bool torn;    // replay found a partial record at the end
    bool stale;   // a request failed part way: replay before the next write
    uint16_t count;
    j_entry_t e[J_MAX_RECORDS];
    uint32_t bytes_written, syncs; // since journal_open
} journal_t;

j_result_t journal_open(journal_t *j, const j_io_t *io, uint32_t limit); // replays, never writes
j_result_t journal_append(journal_t *j, const j_record_t *r);
j_result_t journal_ack(journal_t *j, const uint8_t op[J_ID_LEN]);
j_result_t journal_read(const journal_t *j, unsigned index, j_record_t *out);
int journal_find(const journal_t *j, const uint8_t op[J_ID_LEN]); // index, or -1
j_state_t journal_state(const journal_t *j, const uint8_t subject[J_ID_LEN]);
unsigned journal_pending(const journal_t *j); // receipts and revocations not yet acknowledged
const char *journal_result_name(j_result_t r);

// j_io_t over <dir>/J0.BIN and <dir>/J1.BIN. Each write flushes, syncs the descriptor
// and closes its file, so the subsequent sync callback has no outstanding data.
typedef struct {
    char path[2][160];
    j_io_t io;
} j_files_t;

void journal_files(j_files_t *f, const char *dir);
