#include "venue_protocol.h"

#include "cJSON.h"
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static bool ascii_alnum(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
}

static bool safe_token(const char *value, size_t limit) {
    if (!value || !*value) return false;
    for (size_t i = 0; value[i]; i++) {
        if (i == limit || !(ascii_alnum(value[i]) || value[i] == '-' || value[i] == '_'))
            return false;
    }
    return true;
}

bool venue_id_valid(const char *value) { return safe_token(value, VENUE_ID_MAX); }
bool venue_token_valid(const char *value) { return safe_token(value, VENUE_TOKEN_MAX); }

bool venue_host_valid(const char *value) {
    if (!value || !ascii_alnum((unsigned char)value[0])) return false;
    size_t label = 0;
    for (size_t i = 0; i <= VENUE_HOST_MAX; i++) {
        unsigned char c = (unsigned char)value[i];
        if (c == '.' || c == '\0') {
            if (!label || value[i - 1] == '-') return false;
            if (!c) return true;
            label = 0;
        } else {
            if (++label > 63 || !(ascii_alnum(c) || (c == '-' && label > 1))) return false;
        }
    }
    return false;
}

static uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

bool venue_wav_valid(const uint8_t *wav, size_t length) {
    return wav && length >= 46 && length <= 640044 && !(length & 1) &&
           memcmp(wav, "RIFF", 4) == 0 && le32(wav + 4) == length - 8 &&
           memcmp(wav + 8, "WAVEfmt ", 8) == 0 && le32(wav + 16) == 16 &&
           le32(wav + 20) == 0x00010001 && le32(wav + 24) == 16000 &&
           le32(wav + 28) == 32000 && le32(wav + 32) == 0x00100002 &&
           memcmp(wav + 36, "data", 4) == 0 && le32(wav + 40) == length - 44;
}

void venue_erase(void *data, size_t length) {
    volatile unsigned char *p = data;
    while (length--) *p++ = 0;
}

static cJSON *parse(const venue_reply_t *reply) {
    if (!reply->length || reply->length >= sizeof(reply->json) ||
        reply->json[reply->length] != '\0' ||
        memchr(reply->json, '\0', reply->length) || strstr(reply->json, "\\u0000")) return NULL;
    cJSON *root = cJSON_ParseWithLengthOpts(reply->json, reply->length + 1, NULL, true);
    if (!cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return NULL;
    }
    return root;
}

static const cJSON *field(const cJSON *object, const char *name) {
    const cJSON *node, *found = NULL;
    cJSON_ArrayForEach(node, object) {
        if (strcmp(node->string, name) == 0) {
            if (found) return NULL;
            found = node;
        }
    }
    return found;
}

static bool text_matches(const cJSON *node, const char *expected) {
    return cJSON_IsString(node) && strcmp(node->valuestring, expected) == 0;
}

static bool positive_number(const cJSON *node) {
    return cJSON_IsNumber(node) && isfinite(node->valuedouble) && node->valuedouble > 0;
}

static bool receipt_valid(const cJSON *receipt, const venue_question_t *q, const char *sha256) {
    if (!cJSON_IsObject(receipt) || cJSON_GetArraySize(receipt) != 5) return false;
    const cJSON *shard = field(receipt, "shard");
    return text_matches(field(receipt, "session"), q->session_id) &&
           text_matches(field(receipt, "id"), q->question_id) &&
           text_matches(field(receipt, "sha256"), sha256) &&
           positive_number(field(receipt, "received")) &&
           cJSON_IsNumber(shard) && shard->valuedouble >= 0 && shard->valuedouble <= 4 &&
           shard->valuedouble == shard->valueint;
}

static venue_result_t finish_upload(const venue_reply_t *reply, const venue_question_t *q,
                                    const char *sha256) {
    if (reply->status == 200 || reply->status == 409) {
        cJSON *root = parse(reply);
        venue_result_t result = VENUE_REJECTED;
        if (reply->status == 200) {
            result = receipt_valid(root, q, sha256) ? VENUE_DELIVERED : VENUE_BAD_RESPONSE;
        } else if (text_matches(field(root, "detail"), "valid unused lease required")) {
            result = VENUE_RETRY_LATER;
        }
        cJSON_Delete(root);
        return result;
    }
    if (reply->status == 410) return VENUE_RETRY_LATER;
    return VENUE_REJECTED;
}

static bool transient(int status) {
    return status == 0 || status == 408 || status == 425 || status == 429 || status >= 500;
}

static venue_result_t attempt(const venue_question_t *q, const char *sha256, venue_http_fn http,
                              void *context, unsigned *retry_after_ms) {
    char path[VENUE_ID_MAX + 32];
    char body[VENUE_ID_MAX + 72];
    if (q->started_unix_ms) {
        snprintf(body, sizeof(body), "{\"question\":\"%s\",\"started_at\":%" PRIu64 ".%03" PRIu64 "}",
                 q->question_id, q->started_unix_ms / UINT64_C(1000), q->started_unix_ms % UINT64_C(1000));
    } else {
        snprintf(body, sizeof(body), "{\"question\":\"%s\"}", q->question_id);
    }
    snprintf(path, sizeof(path), "/voice/v1/sessions/%s/permits", q->session_id);
    venue_reply_t reply = {0};
    http(context, path, NULL, NULL, body, strlen(body), &reply);
    *retry_after_ms = reply.retry_after_ms;
    venue_result_t result = transient(reply.status) ? VENUE_RETRY_LATER : VENUE_REJECTED;
    if (reply.status != 200) {
        venue_erase(&reply, sizeof(reply));
        return result;
    }

    cJSON *root = parse(&reply);
    const cJSON *token = field(root, "token");
    char permit[VENUE_TOKEN_MAX + 1] = {0};
    if (cJSON_GetArraySize(root) == 1 && receipt_valid(field(root, "receipt"), q, sha256)) {
        result = VENUE_DELIVERED;
    } else if (cJSON_GetArraySize(root) == 2 && cJSON_IsString(token) &&
               venue_token_valid(token->valuestring) && positive_number(field(root, "expires"))) {
        memcpy(permit, token->valuestring, strlen(token->valuestring) + 1);
        result = VENUE_RETRY_LATER;
    } else {
        result = VENUE_BAD_RESPONSE;
    }
    if (cJSON_IsString(token)) venue_erase(token->valuestring, strlen(token->valuestring));
    cJSON_Delete(root);
    venue_erase(&reply, sizeof(reply));
    if (*permit) {
        snprintf(path, sizeof(path), "/voice/v1/questions/%s/audio", q->question_id);
        http(context, path, permit, sha256, q->wav, q->wav_size, &reply);
        *retry_after_ms = reply.retry_after_ms;
        result = transient(reply.status) ? VENUE_RETRY_LATER : finish_upload(&reply, q, sha256);
        venue_erase(&reply, sizeof(reply));
        venue_erase(permit, sizeof(permit));
    }
    return result;
}

venue_result_t venue_exchange(const venue_question_t *q, const char *sha256,
                             venue_http_fn http, venue_wait_fn wait, void *context) {
    if (!q || !venue_id_valid(q->session_id) || !venue_id_valid(q->question_id) ||
        !venue_wav_valid(q->wav, q->wav_size) || !sha256 || strlen(sha256) != 64 ||
        strspn(sha256, "0123456789abcdef") != 64 || !http || !wait) return VENUE_REJECTED;
    for (int i = 0; i < 3; i++) {
        unsigned delay = 0;
        venue_result_t result = attempt(q, sha256, http, context, &delay);
        if (result != VENUE_RETRY_LATER) return result;
        if (i == 2 || !wait(context, delay)) break;
    }
    return VENUE_RETRY_LATER;
}
