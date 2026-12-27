#ifndef EDITH_MEETING_H
#define EDITH_MEETING_H

#include "../pair/edith_pair.h"
#include "../src/journal.h"

#define EDM_MAC_LEN 32
#define EDM_JSON_CAP 512
#define EDM_SHARE_EMAIL 1u
#define EDM_SHARE_PHONE 2u
#define EDM_SHARE_LINKEDIN 4u
#define EDM_MAX_LINKS EDP_MAX_RECORDS

typedef bool (*edm_hmac_fn)(void *ctx, const uint8_t *message, size_t length,
                            uint8_t mac[EDM_MAC_LEN]);

typedef struct {
    bool used;
    uint32_t link;
    uint8_t peer[EDP_ID_LEN];
} edm_link_t;

typedef struct {
    edp_engine_t pair;
    edp_config_t transport;
    journal_t journal;
    edm_hmac_fn hmac;
    void *key_ctx;
    uint8_t share_mask;
    bool ready;
    j_result_t storage;
    edm_link_t links[EDM_MAX_LINKS];
} edm_t;

/* Open a dedicated per-assignment journal and restore the pairing cache. Pair callbacks
 * retain their original ctx, except save and authenticate which the bridge supplies. */
edp_err_t edm_open(edm_t *m, const edp_config_t *pair, const j_io_t *io, uint32_t limit,
                   edm_hmac_fn hmac, void *key_ctx, uint8_t share_mask);

/* Lowercase hex, exactly 32 characters. */
bool edm_id_hex(uint8_t out[EDP_ID_LEN], const char *hex);

/* Inject only a link authenticated for the current event and pinned to this peer. */
edp_err_t edm_link_open(edm_t *m, uint32_t now, uint32_t link, const uint8_t peer[EDP_ID_LEN]);
edp_err_t edm_link_rx(edm_t *m, uint32_t now, uint32_t link, const uint8_t *buf, size_t len);
void edm_link_closed(edm_t *m, uint32_t now, uint32_t link);

/* Iterate [0, journal.count). J_UNKNOWN_OP skips acknowledged and local-only records.
 * Wrap JSON objects in {"receipts":[...]} and ACK only a matching durable venue result. */
j_result_t edm_receipt_json(edm_t *m, unsigned index, char *out, size_t cap);
j_result_t edm_ack(edm_t *m, const char *receipt_id);

#endif
