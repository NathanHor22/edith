#include "venue_protocol.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

#define DIGEST "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
#define RECEIPT "{\"session\":\"sid\",\"id\":\"qid\",\"sha256\":\"" DIGEST "\",\"received\":12.5,\"shard\":0}"
#define LEASE "{\"token\":\"permit-1\",\"expires\":1760000012.1}"

static const uint8_t wav[] = {
    'R','I','F','F',38,0,0,0,'W','A','V','E','f','m','t',' ',
    16,0,0,0,1,0,1,0,0x80,0x3e,0,0,0,0x7d,0,0,2,0,16,0,
    'd','a','t','a',2,0,0,0,1,0,
};
static const venue_question_t question = {"sid", "qid", 1760000000123ULL, wav, sizeof(wav)};

typedef struct {
    bool upload;
    int status;
    unsigned delay;
    const char *body;
} response_t;

typedef struct {
    const response_t *responses;
    size_t length, next;
    unsigned waits, last_delay;
} mock_t;

static void http(void *context, const char *path, const char *permit, const char *sha256,
                 const void *body, size_t length, venue_reply_t *reply) {
    mock_t *mock = context;
    assert(mock->next < mock->length);
    const response_t *response = &mock->responses[mock->next++];
    if (response->upload) {
        assert(strcmp(path, "/voice/v1/questions/qid/audio") == 0);
        assert(permit && strcmp(permit, "permit-1") == 0);
        assert(sha256 && strcmp(sha256, DIGEST) == 0);
        assert(length == sizeof(wav) && memcmp(body, wav, length) == 0);
    } else {
        assert(strcmp(path, "/voice/v1/sessions/sid/permits") == 0);
        assert(!permit && !sha256);
        const char *json = "{\"question\":\"qid\",\"started_at\":1760000000.123}";
        assert(length == strlen(json) && memcmp(body, json, length) == 0);
    }
    reply->status = response->status;
    reply->retry_after_ms = response->delay;
    if (response->body) {
        reply->length = strlen(response->body);
        assert(reply->length < sizeof(reply->json));
        memcpy(reply->json, response->body, reply->length + 1);
    }
}

static bool wait(void *context, unsigned retry_after) {
    mock_t *mock = context;
    mock->waits++;
    mock->last_delay = retry_after;
    return true;
}

static void check(const response_t *responses, size_t length, venue_result_t expected,
                  unsigned waits, unsigned last_delay) {
    mock_t mock = {responses, length, 0, 0, 0};
    assert(venue_exchange(&question, DIGEST, http, wait, &mock) == expected);
    assert(mock.next == length && mock.waits == waits && mock.last_delay == last_delay);
}

#define CHECK(result, waits, delay, ...) do { \
    const response_t responses[] = {__VA_ARGS__}; \
    check(responses, sizeof(responses) / sizeof(responses[0]), result, waits, delay); \
} while (0)

int main(void) {
    assert(venue_host_valid("venue.edith.local"));
    assert(venue_host_valid("127.0.0.1"));
    assert(!venue_host_valid("https://venue.edith.local"));
    assert(!venue_host_valid("venue@other.local"));
    assert(!venue_host_valid("venue..local"));
    assert(!venue_host_valid("venue-.local"));
    assert(!venue_id_valid("sid/audio"));
    assert(!venue_token_valid("token\r\nHost"));
    assert(venue_wav_valid(wav, sizeof(wav)));
    assert(!venue_wav_valid(wav, sizeof(wav) - 2));

    CHECK(VENUE_DELIVERED, 0, 0, {false, 200, 0, LEASE}, {true, 200, 0, RECEIPT});
    CHECK(VENUE_DELIVERED, 1, 0, {false, 200, 0, LEASE}, {true, 0, 0, NULL},
          {false, 200, 0, "{\"receipt\":" RECEIPT "}"});
    CHECK(VENUE_DELIVERED, 2, 0, {false, 429, 1000, NULL}, {false, 200, 0, LEASE},
          {true, 409, 0, "{\"detail\":\"valid unused lease required\"}"},
          {false, 200, 0, LEASE}, {true, 200, 0, RECEIPT});
    CHECK(VENUE_RETRY_LATER, 2, 1000, {false, 429, 1000, NULL}, {false, 429, 1000, NULL},
          {false, 429, 1000, NULL});
    CHECK(VENUE_REJECTED, 0, 0, {false, 307, 0, NULL});
    CHECK(VENUE_REJECTED, 0, 0, {false, 401, 0, NULL});
    CHECK(VENUE_REJECTED, 0, 0, {false, 410, 0, NULL});
    CHECK(VENUE_REJECTED, 0, 0, {false, 200, 0, LEASE},
          {true, 409, 0, "{\"detail\":\"submission ID reused\"}"});
    CHECK(VENUE_BAD_RESPONSE, 0, 0, {false, 200, 0, "{\"token\":\"permit-1\",\"expires\":0}"});
    CHECK(VENUE_BAD_RESPONSE, 0, 0, {false, 200, 0, "{\"receipt\":" RECEIPT ",\"receipt\":" RECEIPT "}"});
    CHECK(VENUE_BAD_RESPONSE, 0, 0, {false, 200, 0, LEASE}, {true, 200, 0, RECEIPT " garbage"});
    CHECK(VENUE_BAD_RESPONSE, 0, 0, {false, 200, 0, LEASE},
          {true, 200, 0, "{\"session\":\"sid\",\"id\":\"qid\",\"sha256\":\"wrong\",\"received\":12,\"shard\":1}"});
    CHECK(VENUE_BAD_RESPONSE, 0, 0, {false, 200, 0, LEASE},
          {true, 200, 0, "{\"session\":\"sid\\u0000wrong\",\"id\":\"qid\",\"sha256\":\"" DIGEST "\",\"received\":12,\"shard\":1}"});

    puts("Venue transport protocol and mock HTTP tests passed.");
}
