#include "edith_question.h"

#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include "edith_audio.h"
#include "venue_live.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/base64.h"
#include "mbedtls/sha256.h"

enum { SESSION_LEN = 90, ID_LEN = 32, HASH_LEN = 64, CHUNK = 192 };

static struct {
    question_policy_t policy;
    SemaphoreHandle_t lock;
    i2c_master_bus_handle_t bus;
    FILE *usb;
    char session[SESSION_LEN + 1], id[ID_LEN + 1], hash[HASH_LEN + 1];
    uint8_t *clip;
    size_t clip_bytes;
    unsigned started_ms;
    bool export_requested, exporting, exported;
} bench;

static uint64_t now_ms(void)
{
    return (uint64_t)esp_timer_get_time() / 1000;
}

static void secure_clear(void *data, size_t size)
{
    volatile uint8_t *p = data;
    while (size--)
        *p++ = 0;
}

static void erase_wav(uint8_t *clip)
{
    if (clip) {
        secure_clear(clip, EDITH_AUDIO_WAV_CAPACITY);
        free(clip);
    }
}

static void discard_clip(void)
{
    erase_wav(bench.clip);
    bench.clip = NULL;
    bench.clip_bytes = 0;
    bench.export_requested = false;
    bench.exported = false;
}

static void sync_policy(void)
{
    question_policy_tick(&bench.policy, now_ms());
    if (bench.policy.state != EDITH_QUESTION_WAITING &&
        bench.policy.state != EDITH_QUESTION_SENDING && bench.clip)
        discard_clip();
    if (bench.policy.state == EDITH_QUESTION_IDLE) {
        bench.session[0] = 0;
        bench.id[0] = 0;
        bench.hash[0] = 0;
    }
}

static void hex_encode(const uint8_t *bytes, size_t len, char *out)
{
    const char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < len; ++i) {
        out[2 * i] = digits[bytes[i] >> 4];
        out[2 * i + 1] = digits[bytes[i] & 15];
    }
    out[2 * len] = 0;
}

static bool capture_cancel(void *context)
{
    uint32_t generation = *(const uint32_t *)context;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    bool stop = bench.policy.state != EDITH_QUESTION_RECORDING ||
                bench.policy.generation != generation;
    xSemaphoreGive(bench.lock);
    return stop;
}

static void capture(uint32_t generation)
{
    uint8_t *wav = heap_caps_malloc(EDITH_AUDIO_WAV_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    edith_audio_result_t result = {0};
    esp_err_t err = wav ? edith_audio_capture(bench.bus, wav, EDITH_AUDIO_WAV_CAPACITY,
                                              capture_cancel, &generation, &result) : ESP_ERR_NO_MEM;
    ESP_LOGI("question", "capture %s, %u bytes, weak %d, clipping %d",
             esp_err_to_name(err), (unsigned)result.wav_bytes, result.weak, result.clipping);
    uint8_t sha[32];
    bool usable = err == ESP_OK && !result.weak && result.wav_bytes > EDITH_AUDIO_WAV_HEADER &&
                  result.wav_bytes <= EDITH_AUDIO_WAV_CAPACITY;
    if (usable)
        usable = mbedtls_sha256(wav, result.wav_bytes, sha, 0) == 0;

    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    edith_question_state_t outcome = EDITH_QUESTION_ERROR;
    if (usable)
        outcome = EDITH_QUESTION_WAITING;
    else if (err == ESP_OK && result.weak)
        outcome = EDITH_QUESTION_WEAK;
    if (bench.policy.state == EDITH_QUESTION_RECORDING && bench.policy.generation == generation) {
        if (usable) {
            uint8_t nonce[16];
            esp_fill_random(nonce, sizeof(nonce));
            hex_encode(nonce, sizeof(nonce), bench.id);
            hex_encode(sha, sizeof(sha), bench.hash);
            bench.clip = wav;
            bench.clip_bytes = result.wav_bytes;
            bench.started_ms = (unsigned)(bench.policy.recording_at - bench.policy.armed_at);
            wav = NULL;
        }
        question_policy_finish(&bench.policy, now_ms(), generation, outcome);
        sync_policy();
    }
    xSemaphoreGive(bench.lock);
    erase_wav(wav);
}

static bool same_export(uint32_t generation)
{
    return bench.policy.state == EDITH_QUESTION_WAITING &&
           bench.policy.generation == generation && bench.clip;
}

static void export_clip(uint32_t generation)
{
    char session[SESSION_LEN + 1], id[ID_LEN + 1], hash[HASH_LEN + 1];
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    if (!same_export(generation)) {
        xSemaphoreGive(bench.lock);
        return;
    }
    memcpy(session, bench.session, sizeof(session));
    memcpy(id, bench.id, sizeof(id));
    memcpy(hash, bench.hash, sizeof(hash));
    size_t size = bench.clip_bytes;
    unsigned started = bench.started_ms;
    xSemaphoreGive(bench.lock);

    fprintf(bench.usb, "Q BEGIN %s %s %u %zu %s\n", session, id, started, size, hash);
    for (size_t offset = 0; offset < size; offset += CHUNK) {
        uint8_t raw[CHUNK];
        unsigned char encoded[CHUNK * 4 / 3 + 1];
        size_t bytes = size - offset < CHUNK ? size - offset : CHUNK;
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        sync_policy();
        bool valid = same_export(generation);
        if (valid)
            memcpy(raw, bench.clip + offset, bytes);
        xSemaphoreGive(bench.lock);
        if (!valid)
            goto aborted;
        size_t written;
        int result = mbedtls_base64_encode(encoded, sizeof(encoded), &written, raw, bytes);
        secure_clear(raw, sizeof(raw));
        bool sent = result == 0 &&
                    fprintf(bench.usb, "Q DATA %zu %.*s\n", offset, (int)written, (char *)encoded) >= 0;
        secure_clear(encoded, sizeof(encoded));
        if (!sent)
            goto aborted;
    }
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    bool finished = same_export(generation);
    bench.exported = finished;
    xSemaphoreGive(bench.lock);
    if (finished) {
        fprintf(bench.usb, "Q END %s\n", id);
        fflush(bench.usb);
        return;
    }
aborted:
    fprintf(bench.usb, "Q ABORT %s\n", id);
    fflush(bench.usb);
}

static void worker(void *arg)
{
    (void)arg;
    for (;;) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        sync_policy();
        edith_question_state_t state = bench.policy.state;
        uint32_t generation = bench.policy.generation;
        bool export_requested = bench.export_requested && state == EDITH_QUESTION_WAITING;
        bench.exporting = export_requested;
        bench.export_requested = false;
        xSemaphoreGive(bench.lock);

        if (state == EDITH_QUESTION_RECORDING)
            capture(generation);
        else if (export_requested) {
            export_clip(generation);
            xSemaphoreTake(bench.lock, portMAX_DELAY);
            bench.exporting = false;
            xSemaphoreGive(bench.lock);
        }
        vTaskDelay(pdMS_TO_TICKS(10) + 1);
    }
}

esp_err_t edith_question_init(i2c_master_bus_handle_t bus, FILE *usb_out)
{
    if (!bus || !usb_out)
        return ESP_ERR_INVALID_ARG;
    if (bench.lock)
        return ESP_ERR_INVALID_STATE;
    bench.bus = bus;
    bench.usb = usb_out;
    bench.lock = xSemaphoreCreateMutex();
    if (!bench.lock)
        return ESP_ERR_NO_MEM;
    if (xTaskCreate(worker, "edith_question", 6144, NULL, 4, NULL) != pdPASS) {
        vSemaphoreDelete(bench.lock);
        bench.lock = NULL;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

void edith_question_buttons(bool plus_down, bool minus_down)
{
    if (!bench.lock)
        return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    question_policy_buttons(&bench.policy, now_ms(), plus_down, minus_down);
    sync_policy();
    xSemaphoreGive(bench.lock);
}

edith_question_view_t edith_question_view(void)
{
    if (!bench.lock)
        return (edith_question_view_t){0};
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    edith_question_view_t view = question_policy_view(&bench.policy, now_ms());
    xSemaphoreGive(bench.lock);
    return view;
}

void edith_question_visible(uint32_t generation)
{
    if (!bench.lock)
        return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    question_policy_visible(&bench.policy, now_ms(), generation);
    xSemaphoreGive(bench.lock);
}

static bool identifier(const char *text)
{
    const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
    return *text && text[strspn(text, alphabet)] == 0;
}

static void wifi_complete(venue_result_t result, void *context)
{
    (void)context;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    question_policy_complete(&bench.policy, now_ms(), result == VENUE_DELIVERED);
    sync_policy();
    xSemaphoreGive(bench.lock);
    ESP_LOGI("question", "Wi-Fi delivery result %d", (int)result);
}

bool edith_question_usb_line(const char *line)
{
    if (strncmp(line, "Q ", 2) != 0)
        return false;
    if (!bench.lock)
        return true;
    char command[12], session[SESSION_LEN + 1], id[ID_LEN + 1], hash[HASH_LEN + 1], extra;
    int fields = sscanf(line, "Q %11s %90s %32s %64s %c", command, session, id, hash, &extra);
    if (fields < 2 || !identifier(session)) {
        fprintf(bench.usb, "Q ERROR command\n");
        fflush(bench.usb);
        return true;
    }

    const char *response = "ERROR state";
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    bool matches = strcmp(bench.session, session) == 0;
    if (fields == 2 && strcmp(command, "ARM") == 0 &&
        question_policy_arm(&bench.policy, now_ms())) {
        strcpy(bench.session, session);
        response = "ARMED";
    } else if (fields == 2 && matches && strcmp(command, "DISARM") == 0 &&
               bench.policy.state != EDITH_QUESTION_SENDING) {
        question_policy_disarm(&bench.policy);
        sync_policy();
        response = "DISARMED";
    } else if (fields == 2 && matches && strcmp(command, "WIFI") == 0 &&
               !bench.export_requested && !bench.exporting && !bench.exported && bench.clip &&
               question_policy_send(&bench.policy)) {
        // The bench clock is relative, so never claim an absolute start for late admission.
        if (venue_live_send(bench.session, bench.id, 0, bench.clip, bench.clip_bytes,
                            wifi_complete, NULL)) {
            response = "SENDING";
        } else {
            question_policy_complete(&bench.policy, now_ms(), false);
            response = "ERROR venue";
        }
    } else if (fields == 2 && matches && strcmp(command, "EXPORT") == 0 &&
               !bench.exporting && bench.policy.state == EDITH_QUESTION_WAITING) {
        bench.export_requested = true;
        bench.exported = false;
        response = "EXPORTING";
    } else if (fields == 4 && matches && strcmp(command, "ACK") == 0 &&
               strcmp(bench.id, id) == 0 && strcmp(bench.hash, hash) == 0 &&
               (bench.exported || bench.policy.state == EDITH_QUESTION_SAVED)) {
        question_policy_saved(&bench.policy);
        discard_clip();
        response = "SAVED";
    }
    xSemaphoreGive(bench.lock);
    fprintf(bench.usb, "Q %s %s\n", response, session);
    fflush(bench.usb);
    return true;
}
