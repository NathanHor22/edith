#include "edith_meeting.h"

#include <stdio.h>
#include <string.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

#define REQUIRE(condition) do { if (!(condition)) return __LINE__; } while (0)

typedef struct {
    edm_t meeting;
    edp_config_t config;
    j_io_t io;
    uint8_t media[2][J_DEFAULT_LIMIT];
    long sizes[2];
    unsigned random_calls, ready_prompts, saved;
    uint8_t share;
    edp_event_t choices[2];
} badge_t;

typedef struct {
    unsigned receiver;
    uint32_t link;
    uint8_t bytes[EDP_MAX_PACKET];
    size_t length;
} frame_t;

static badge_t badges[3];
static const unsigned endpoints[][2] = {{0, 1}, {0, 2}, {1, 2}};
static frame_t frames[24];
static unsigned read_index, write_index;

static int media_read(void *ctx, int file, uint32_t offset, void *buf, uint32_t n)
{
    badge_t *badge = ctx;
    if (badge->sizes[file] < 0 || offset + n > (uint32_t)badge->sizes[file]) return -1;
    memcpy(buf, badge->media[file] + offset, n);
    return 0;
}

static int media_write(void *ctx, int file, uint32_t offset, const void *buf, uint32_t n)
{
    badge_t *badge = ctx;
    if (offset + n > J_DEFAULT_LIMIT) return -1;
    memcpy(badge->media[file] + offset, buf, n);
    if (badge->sizes[file] < (long)(offset + n)) badge->sizes[file] = (long)(offset + n);
    return 0;
}

static int media_sync(void *ctx, int file)
{
    (void)ctx;
    (void)file;
    return 0;
}

static int media_clear(void *ctx, int file)
{
    badge_t *badge = ctx;
    badge->sizes[file] = 0;
    return 0;
}

static long media_size(void *ctx, int file)
{
    const badge_t *badge = ctx;
    return badge->sizes[file];
}

static bool enqueue(void *ctx, uint32_t link, const uint8_t *bytes, size_t length)
{
    if (link < 10 || link > 30 || link % 10 ||
        write_index == sizeof frames / sizeof frames[0] || length > EDP_MAX_PACKET) return false;
    const unsigned *ends = endpoints[link / 10 - 1];
    if (ctx != &badges[ends[0]] && ctx != &badges[ends[1]]) return false;
    frame_t *frame = &frames[write_index++];
    frame->receiver = ctx == &badges[ends[0]] ? ends[1] : ends[0];
    frame->link = link;
    frame->length = length;
    memcpy(frame->bytes, bytes, length);
    return true;
}

static void random_fixture(void *ctx, uint8_t *bytes, size_t length)
{
    badge_t *badge = ctx;
    unsigned index = (unsigned)(badge - badges);
    memset(bytes, (int)(++badge->random_calls + (index + 1) * 32u), length);
}

static void notify_fixture(void *ctx, const edp_event_t *event)
{
    badge_t *badge = ctx;
    if (event->type == EDP_EV_CONFIRM && badge->ready_prompts < 2)
        badge->choices[badge->ready_prompts++] = *event;
    if (event->type == EDP_EV_SAVED) badge->saved++;
}

static int pump(uint32_t now)
{
    while (read_index < write_index) {
        const frame_t *frame = &frames[read_index++];
        REQUIRE(edm_link_rx(&badges[frame->receiver].meeting, now, frame->link,
                            frame->bytes, frame->length) == EDP_OK);
    }
    read_index = write_index = 0;
    return 0;
}

static bool reboot(unsigned i, edm_hmac_fn hmac)
{
    badge_t *b = &badges[i];
    return edm_open(&b->meeting, &b->config, &b->io, J_DEFAULT_LIMIT, hmac, b, b->share) == EDP_OK;
}

static const edp_event_t *choose(const badge_t *b, const badge_t *peer)
{
    for (unsigned i = 0; i < b->ready_prompts; ++i)
        if (!memcmp(b->choices[i].peer, peer->config.assignment_id, EDP_ID_LEN))
            return &b->choices[i];
    return NULL;
}

EXPORT int run_meeting(const char *event_id, const char *assignment_a, const char *assignment_b,
                       const char *assignment_c,
                       uint16_t consent, edm_hmac_fn hmac, char *out)
{
    const char *ids[] = {assignment_a, assignment_b, assignment_c};
    char *approval_a = out;
    char *approval_b = out + EDM_JSON_CAP;
    char *revoke_a = out + EDM_JSON_CAP * 2u;
    char *revoke_b = out + EDM_JSON_CAP * 3u;
    memset(badges, 0, sizeof badges);
    read_index = write_index = 0;
    for (unsigned i = 0; i < 3u; ++i) {
        badge_t *b = &badges[i];
        b->sizes[0] = b->sizes[1] = -1;
        b->io = (j_io_t){b, media_read, media_write, media_sync, media_clear, media_size};
        b->share = i == 0 ? EDM_SHARE_EMAIL | EDM_SHARE_PHONE | EDM_SHARE_LINKEDIN : 0;
        edp_config_defaults(&b->config);
        b->config.ctx = b;
        b->config.send = enqueue;
        b->config.random = random_fixture;
        b->config.notify = notify_fixture;
        b->config.consent_version = consent;
        memcpy(b->config.name, "Fixture only", sizeof "Fixture only");
        REQUIRE(edm_id_hex(b->config.event_id, event_id));
        REQUIRE(edm_id_hex(b->config.assignment_id, ids[i]));
        REQUIRE(reboot(i, hmac));
        edp_meet_button(&b->meeting.pair, 1);
    }
    edm_t *a = &badges[0].meeting;
    edm_t *b = &badges[1].meeting;
    edm_t *c = &badges[2].meeting;
    // The simulated transport proves each assignment before presenting its
    // identity. Nothing at the desk chooses which of these peers will meet.
    REQUIRE(edm_link_open(a, 2, 10, NULL) == EDP_ERR_AUTH);
    for (unsigned i = 0; i < 3u; ++i) {
        edm_t *left = &badges[endpoints[i][0]].meeting;
        edm_t *right = &badges[endpoints[i][1]].meeting;
        uint32_t link = (i + 1) * 10u;
        REQUIRE(edm_link_open(left, 2, link, right->pair.cfg.assignment_id) == EDP_OK);
        REQUIRE(edm_link_open(right, 2, link, left->pair.cfg.assignment_id) == EDP_OK);
    }
    REQUIRE(pump(3) == 0);
    for (unsigned i = 0; i < 3u; ++i)
        REQUIRE(badges[i].ready_prompts == 2 && !badges[i].saved);
    const edp_event_t *ab = choose(&badges[0], &badges[1]);
    const edp_event_t *ba = choose(&badges[1], &badges[0]);
    const edp_event_t *ca = choose(&badges[2], &badges[0]);
    REQUIRE(ab && ba && ca && ab->code == ba->code && ab->link == ba->link);
    REQUIRE(edp_approve(&c->pair, 4, ca->link) == EDP_OK);
    REQUIRE(edp_approve(&a->pair, 4, ab->link) == EDP_OK);
    REQUIRE(pump(4) == 0);
    REQUIRE(!a->journal.count && !b->journal.count && !c->journal.count);
    REQUIRE(edp_approve(&b->pair, 4, ba->link) == EDP_OK);
    REQUIRE(pump(5) == 0 && badges[0].saved == 1 && badges[1].saved == 1);
    REQUIRE(!badges[2].saved && !c->journal.count);
    REQUIRE(edm_receipt_json(a, 0, approval_a, EDM_JSON_CAP) == J_OK);
    REQUIRE(edm_receipt_json(b, 0, approval_b, EDM_JSON_CAP) == J_OK);
    REQUIRE(edm_receipt_json(a, 1, revoke_a, EDM_JSON_CAP) == J_UNKNOWN_OP);
    REQUIRE(edp_undo(&a->pair, 6, b->pair.cfg.assignment_id) == EDP_OK);
    REQUIRE(read_index < write_index);
    const frame_t *undo_frame = &frames[read_index];
    REQUIRE(edm_link_rx(b, 6, 99, undo_frame->bytes, undo_frame->length) == EDP_ERR_AUTH);
    REQUIRE(pump(7) == 0);

    REQUIRE(reboot(0, hmac) && reboot(1, hmac));
    REQUIRE(a->pair.r[0].rec.status == EDP_REC_REVOKED);
    REQUIRE(b->pair.r[0].rec.status == EDP_REC_REVOKED);
    REQUIRE(edp_undo(&a->pair, 8, b->pair.cfg.assignment_id) == EDP_ERR_NOT_FOUND);
    char replay[EDM_JSON_CAP];
    REQUIRE(edm_receipt_json(a, 0, replay, sizeof replay) == J_OK);
    REQUIRE(strcmp(approval_a, replay) == 0);
    REQUIRE(edm_receipt_json(a, 2, revoke_a, EDM_JSON_CAP) == J_OK);
    REQUIRE(edm_receipt_json(b, 2, revoke_b, EDM_JSON_CAP) == J_OK);
    return 0;
}

EXPORT bool fixture_ack(const char *receipt_id, edm_hmac_fn hmac)
{
    char json[EDM_JSON_CAP];
    return edm_ack(&badges[0].meeting, receipt_id) == J_OK && reboot(0, hmac) &&
           edm_receipt_json(&badges[0].meeting, 0, json, sizeof json) == J_UNKNOWN_OP &&
           edm_receipt_json(&badges[0].meeting, 2, json, sizeof json) == J_OK;
}

EXPORT void *fixture_key_slot(unsigned i)
{
    return i < 3u ? &badges[i] : NULL;
}
