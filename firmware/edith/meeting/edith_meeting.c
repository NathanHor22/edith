#include "edith_meeting.h"

#include <stdio.h>
#include <string.h>

enum { P_VERSION, P_STATUS, P_CONSENT_HI, P_CONSENT_LO, P_METHOD, P_SHARE, P_PEER,
       P_LENGTH = P_PEER + EDP_ID_LEN };

static const char hex_chars[] = "0123456789abcdef";
static const uint8_t zero_id[EDP_ID_LEN] = {0};

static bool equal_id(const uint8_t *a, const uint8_t *b)
{
    return memcmp(a, b, EDP_ID_LEN) == 0;
}

bool edm_id_hex(uint8_t out[EDP_ID_LEN], const char *hex)
{
    uint8_t bytes[EDP_ID_LEN];
    if (!out || !hex || strlen(hex) != EDP_ID_LEN * 2u) return false;
    for (size_t i = 0; i < EDP_ID_LEN; ++i) {
        const char *hi = strchr(hex_chars, hex[i * 2u]);
        const char *lo = strchr(hex_chars, hex[i * 2u + 1u]);
        if (!hi || !lo) return false;
        bytes[i] = (uint8_t)(((hi - hex_chars) << 4) | (lo - hex_chars));
    }
    memcpy(out, bytes, sizeof bytes);
    return true;
}

static void hex_encode(char *out, const uint8_t *bytes, size_t length)
{
    for (size_t i = 0; i < length; ++i) {
        out[i * 2u] = hex_chars[bytes[i] >> 4];
        out[i * 2u + 1u] = hex_chars[bytes[i] & 15u];
    }
    out[length * 2u] = '\0';
}

static bool storage_mac(edm_t *m, const j_record_t *entry, uint8_t mac[EDM_MAC_LEN])
{
    static const char domain[] = "edith-meeting-storage-v1";
    uint8_t message[sizeof domain + 3u * EDP_ID_LEN + P_LENGTH];
    memcpy(message, domain, sizeof domain);
    memcpy(message + sizeof domain, entry->event, EDP_ID_LEN);
    memcpy(message + sizeof domain + EDP_ID_LEN, entry->assignment, EDP_ID_LEN);
    memcpy(message + sizeof domain + 2u * EDP_ID_LEN, entry->subject, EDP_ID_LEN);
    memcpy(message + sizeof domain + 3u * EDP_ID_LEN, entry->payload, P_LENGTH);
    return m->hmac(m->key_ctx, message, sizeof message, mac);
}

static j_result_t read_record(edm_t *m, unsigned i, j_record_t *entry)
{
    uint8_t mac[EDM_MAC_LEN];
    j_result_t result = journal_read(&m->journal, i, entry);
    if (result != J_OK) return result;
    const uint8_t *p = entry->payload;
    if (entry->len != P_LENGTH || p[P_VERSION] != 1 ||
        !equal_id(entry->event, m->pair.cfg.event_id) ||
        !equal_id(entry->assignment, m->pair.cfg.assignment_id) ||
        equal_id(entry->subject, zero_id) || equal_id(p + P_PEER, zero_id) ||
        equal_id(p + P_PEER, entry->assignment) ||
        (p[P_STATUS] != EDP_REC_PENDING && p[P_STATUS] != EDP_REC_CONFIRMED && p[P_STATUS] != EDP_REC_REVOKED) ||
        entry->type != (p[P_STATUS] == EDP_REC_REVOKED ? J_REVOKE : J_RECEIPT) ||
        (p[P_CONSENT_HI] == 0 && p[P_CONSENT_LO] == 0) ||
        (p[P_METHOD] != EDP_METHOD_MANUAL && p[P_METHOD] != EDP_METHOD_DINK) ||
        p[P_SHARE] > 7u || (p[P_STATUS] != EDP_REC_PENDING && p[P_SHARE] != 0))
        return J_DAMAGED;
    if (!storage_mac(m, entry, mac)) return J_IO;
    return equal_id(mac, entry->op) ? J_OK : J_DAMAGED;
}

static void decode_record(edp_record_t *record, const j_record_t *entry)
{
    const uint8_t *p = entry->payload;
    memset(record, 0, sizeof *record);
    memcpy(record->event, entry->event, EDP_ID_LEN);
    memcpy(record->self, entry->assignment, EDP_ID_LEN);
    memcpy(record->encounter, entry->subject, EDP_ID_LEN);
    memcpy(record->peer, p + P_PEER, EDP_ID_LEN);
    record->consent = (uint16_t)(((uint16_t)p[P_CONSENT_HI] << 8) | p[P_CONSENT_LO]);
    record->method = p[P_METHOD];
    record->status = p[P_STATUS];
}

static bool save(void *ctx, const edp_record_t *record)
{
    edm_t *m = ctx;
    j_record_t entry = {0};
    uint8_t mac[EDM_MAC_LEN];
    if (!m->ready) return false;
    entry.type = record->status == EDP_REC_REVOKED ? J_REVOKE : J_RECEIPT;
    entry.len = P_LENGTH;
    memcpy(entry.event, record->event, EDP_ID_LEN);
    memcpy(entry.assignment, record->self, EDP_ID_LEN);
    memcpy(entry.subject, record->encounter, EDP_ID_LEN);
    entry.payload[P_VERSION] = 1;
    entry.payload[P_STATUS] = record->status;
    entry.payload[P_METHOD] = record->method;
    entry.payload[P_CONSENT_HI] = (uint8_t)(record->consent >> 8);
    entry.payload[P_CONSENT_LO] = (uint8_t)record->consent;
    entry.payload[P_SHARE] = record->status == EDP_REC_PENDING ? m->share_mask : 0;
    memcpy(entry.payload + P_PEER, record->peer, EDP_ID_LEN);
    if (!storage_mac(m, &entry, mac)) {
        m->storage = J_IO;
        return false;
    }
    memcpy(entry.op, mac, EDP_ID_LEN);

    /* Fail closed after uncertain writes. Reopen from storage before resuming. */
    if (m->journal.stale || m->journal.damaged) {
        m->storage = m->journal.damaged ? J_DAMAGED : J_IO;
        return false;
    }
    unsigned approvals = 0;
    bool have_approval = false;
    for (unsigned i = 0; i < m->journal.count; ++i) {
        j_record_t prior;
        m->storage = read_record(m, i, &prior);
        if (m->storage != J_OK) return false;
        if (prior.payload[P_STATUS] == EDP_REC_PENDING) ++approvals;
        if (!equal_id(prior.subject, entry.subject)) continue;
        if (equal_id(prior.op, entry.op)) return true;
        if (prior.payload[P_STATUS] == record->status ||
            !equal_id(prior.payload + P_PEER, record->peer) ||
            prior.payload[P_METHOD] != entry.payload[P_METHOD] ||
            prior.payload[P_CONSENT_HI] != entry.payload[P_CONSENT_HI] ||
            prior.payload[P_CONSENT_LO] != entry.payload[P_CONSENT_LO] ||
            prior.type == J_REVOKE) {
            m->storage = J_CONFLICT;
            return false;
        }
        if (prior.payload[P_STATUS] == EDP_REC_PENDING) have_approval = true;
    }
    const unsigned media_limit = (m->journal.limit - J_HEADER_SIZE) / J_RECORD_SIZE - 1u;
    const unsigned limit = media_limit < J_MAX_RECORDS ? media_limit : J_MAX_RECORDS;
    if (record->status == EDP_REC_PENDING && approvals >= limit / 3u) {
        m->storage = J_FULL;
        return false;
    }
    if (record->status != EDP_REC_PENDING && !have_approval) {
        m->storage = J_UNKNOWN_OP;
        return false;
    }
    m->storage = journal_append(&m->journal, &entry);
    return m->storage == J_OK || m->storage == J_DUPLICATE;
}

static bool send(void *ctx, uint32_t link, const uint8_t *bytes, size_t length)
{
    edm_t *m = ctx;
    return m->transport.send(m->transport.ctx, link, bytes, length);
}

static void random_bytes(void *ctx, uint8_t *bytes, size_t length)
{
    edm_t *m = ctx;
    m->transport.random(m->transport.ctx, bytes, length);
}

static void notify(void *ctx, const edp_event_t *event)
{
    edm_t *m = ctx;
    if (m->transport.notify) m->transport.notify(m->transport.ctx, event);
}

static edm_link_t *find_link(edm_t *m, uint32_t link)
{
    for (unsigned i = 0; i < EDM_MAX_LINKS; ++i) {
        if (m->links[i].used && m->links[i].link == link) return &m->links[i];
    }
    return NULL;
}

static void close_link(void *ctx, uint32_t link)
{
    edm_t *m = ctx;
    edm_link_t *binding = find_link(m, link);
    if (binding) binding->used = false;
    if (m->transport.close_link) m->transport.close_link(m->transport.ctx, link);
}

edp_err_t edm_open(edm_t *m, const edp_config_t *cfg, const j_io_t *io, uint32_t limit,
                   edm_hmac_fn hmac, void *key_ctx, uint8_t share_mask)
{
    if (!m || !cfg || !io || !io->read || !io->write || !io->sync || !io->clear || !io->size ||
        !cfg->send || !cfg->random || !hmac || share_mask > 7u || !cfg->consent_version ||
        limit < J_HEADER_SIZE + 4u * J_RECORD_SIZE)
        return EDP_ERR_ARG;
    edp_config_t pair = *cfg;
    memset(m, 0, sizeof *m);
    m->transport = pair;
    m->hmac = hmac;
    m->key_ctx = key_ctx;
    m->share_mask = share_mask;
    pair.ctx = m;
    pair.save = save;
    pair.authenticate = NULL;
    pair.send = send;
    pair.random = random_bytes;
    pair.notify = notify;
    pair.close_link = close_link;
    edp_err_t result = edp_init(&m->pair, &pair);
    if (result != EDP_OK) return result;
    m->storage = journal_open(&m->journal, io, limit);
    if (m->storage != J_OK) return EDP_ERR_STORAGE;
    for (unsigned i = 0; i < m->journal.count; ++i) {
        j_record_t entry;
        edp_record_t record;
        m->storage = read_record(m, i, &entry);
        if (m->storage != J_OK) return EDP_ERR_STORAGE;
        decode_record(&record, &entry);
        result = edp_restore(&m->pair, &record);
        if (result != EDP_OK) return result;
    }
    m->ready = true;
    return EDP_OK;
}

edp_err_t edm_link_open(edm_t *m, uint32_t now, uint32_t link, const uint8_t peer[EDP_ID_LEN])
{
    if (!m || !m->ready) return EDP_ERR_STATE;
    if (!peer || equal_id(peer, zero_id) || equal_id(peer, m->pair.cfg.assignment_id)) return EDP_ERR_AUTH;
    if (find_link(m, link)) return EDP_ERR_STATE;
    for (unsigned i = 0; i < EDM_MAX_LINKS; ++i) {
        edm_link_t *binding = &m->links[i];
        if (binding->used) continue;
        binding->used = true;
        binding->link = link;
        memcpy(binding->peer, peer, EDP_ID_LEN);
        edp_err_t result = edp_link_open(&m->pair, now, link, peer);
        if (result != EDP_OK) binding->used = false;
        return result;
    }
    return EDP_ERR_FULL;
}

edp_err_t edm_link_rx(edm_t *m, uint32_t now, uint32_t link, const uint8_t *buf, size_t len)
{
    if (!m || !m->ready) return EDP_ERR_STATE;
    if (!find_link(m, link)) return EDP_ERR_AUTH;
    if (!buf) return EDP_ERR_PROTO;
    m->storage = J_OK;
    edp_err_t result = edp_link_rx(&m->pair, now, link, buf, len);
    if (result == EDP_OK && m->storage != J_OK && m->storage != J_DUPLICATE)
        return EDP_ERR_STORAGE;
    return result;
}

void edm_link_closed(edm_t *m, uint32_t now, uint32_t link)
{
    if (!m || !m->ready) return;
    edm_link_t *binding = find_link(m, link);
    if (!binding) return;
    binding->used = false;
    edp_link_closed(&m->pair, now, link);
}


static void share_strings(uint8_t mask, char *text, char *json)
{
    static const char *const names[] = {"email", "linkedin", "phone"};
    static const uint8_t bits[] = {EDM_SHARE_EMAIL, EDM_SHARE_LINKEDIN, EDM_SHARE_PHONE};
    char *t = text;
    char *j = json;
    *j++ = '[';
    for (unsigned i = 0; i < 3u; ++i) {
        if (!(mask & bits[i])) continue;
        if (t != text) {
            *t++ = ',';
            *j++ = ',';
        }
        const size_t length = strlen(names[i]);
        memcpy(t, names[i], length);
        t += length;
        *j++ = '"';
        memcpy(j, names[i], length);
        j += length;
        *j++ = '"';
    }
    *t = '\0';
    *j++ = ']';
    *j = '\0';
}

j_result_t edm_receipt_json(edm_t *m, unsigned index, char *out, size_t cap)
{
    if (!out || !cap) return J_INVALID;
    out[0] = '\0';
    if (!m || !m->ready || index >= m->journal.count) return J_INVALID;
    if (m->journal.stale || m->journal.damaged) return m->journal.damaged ? J_DAMAGED : J_IO;
    if (m->journal.e[index].acked) return J_UNKNOWN_OP;
    j_record_t entry;
    j_result_t result = read_record(m, index, &entry);
    if (result != J_OK) return result;
    if (entry.payload[P_STATUS] == EDP_REC_CONFIRMED) return J_UNKNOWN_OP;
    edp_record_t record;
    decode_record(&record, &entry);
    char rid[33], event[33], encounter[33], self[33], peer[33], mac_hex[65];
    char share[24], share_json[32], canonical[256];
    uint8_t mac[EDM_MAC_LEN];
    hex_encode(rid, entry.op, EDP_ID_LEN);
    hex_encode(event, record.event, EDP_ID_LEN);
    hex_encode(encounter, record.encounter, EDP_ID_LEN);
    hex_encode(self, record.self, EDP_ID_LEN);
    hex_encode(peer, record.peer, EDP_ID_LEN);
    share_strings(entry.payload[P_SHARE], share, share_json);
    const char *kind = record.status == EDP_REC_REVOKED ? "revoke" : "approve";
    const int length = snprintf(canonical, sizeof canonical,
        "edith-receipt-v1\n%s\n%s\n%s\n%s\n%s\n%s\n%u\n%s",
        rid, event, encounter, self, peer, kind, (unsigned)record.consent, share);
    if (length < 0 || (size_t)length >= sizeof canonical) return J_INVALID;
    if (!m->hmac(m->key_ctx, (const uint8_t *)canonical, (size_t)length, mac)) return J_IO;
    hex_encode(mac_hex, mac, EDM_MAC_LEN);
    const int written = snprintf(out, cap,
        "{\"receipt_id\":\"%s\",\"event_id\":\"%s\",\"encounter_id\":\"%s\","
        "\"assignment_id\":\"%s\",\"peer_assignment_id\":\"%s\",\"kind\":\"%s\","
        "\"consent_version\":%u,\"share\":%s,\"mac\":\"%s\"}",
        rid, event, encounter, self, peer, kind, (unsigned)record.consent, share_json, mac_hex);
    if (written < 0 || (size_t)written >= cap) {
        out[0] = '\0';
        return J_INVALID;
    }
    return J_OK;
}

j_result_t edm_ack(edm_t *m, const char *receipt_id)
{
    uint8_t op[EDP_ID_LEN];
    if (!m || !m->ready || !edm_id_hex(op, receipt_id)) return J_INVALID;
    if (m->journal.stale || m->journal.damaged) return m->journal.damaged ? J_DAMAGED : J_IO;
    const int i = journal_find(&m->journal, op);
    if (i < 0) return J_UNKNOWN_OP;
    j_record_t entry;
    j_result_t result = read_record(m, (unsigned)i, &entry);
    if (result != J_OK) return result;
    if (entry.payload[P_STATUS] == EDP_REC_CONFIRMED) return J_UNKNOWN_OP;
    return journal_ack(&m->journal, op);
}
