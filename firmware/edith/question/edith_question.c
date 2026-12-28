#ifdef ESP_PLATFORM
#include "edith_question.h"
#include "assignment.h"
#include "fleet_wifi.h"
#include "recovery.h"

#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include "edith_audio.h"
#include "voice_opus.h"
#include "venue_live.h"
#include "esp_crc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"
#include "mbedtls/base64.h"
#include "mbedtls/sha256.h"
#endif

enum { SESSION_LEN = 90, ID_LEN = 32, HASH_LEN = 64, CHUNK = 192, PAGE_BYTES = 32 * CHUNK };
typedef enum { NONE, STREAM, PAGE, PROBE, CODEC_PROBE, PACED_PROBE } export_mode_t;

static struct {
    question_policy_t policy;
    SemaphoreHandle_t lock;
    TaskHandle_t parked;
    i2c_master_bus_handle_t bus;
    FILE *usb;
    char session[SESSION_LEN + 1], id[ID_LEN + 1], hash[HASH_LEN + 1];
    uint8_t *clip;
    size_t clip_bytes;
    unsigned started_ms, remaining_ms;
    recovery_t retired;
    recovery_wifi_t reconnect;
    uint64_t restore_until, retry_at;
    bool reading;
    export_mode_t export_requested;
    size_t request_offset, sent_through;
    bool exporting, exported, capturing;
    char checking[SESSION_LEN + 1];
    char delivered[SESSION_LEN + 1];
    bool note, delivered_note, local;
    bool loading_note;
    uint8_t *cached_note;
    size_t cached_bytes;
    uint64_t cache_until, missing_until;
} bench;

// Called with bench.lock held. A notification sent between unlocking and
// waiting is retained. Never notify a worker inside an I2S or SD operation.
static void wake_worker(void)
{
    if (bench.parked) {
        xTaskNotifyGive(bench.parked);
        bench.parked = NULL;
    }
}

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

static void erase_clip(uint8_t *clip, size_t bytes)
{
    if (clip) {
        secure_clear(clip, bytes);
        free(clip);
    }
}

static void discard_clip(void)
{
    erase_clip(bench.clip, bench.clip_bytes);
    bench.clip = NULL;
    bench.clip_bytes = 0;
    bench.remaining_ms = 0;
    bench.export_requested = NONE;
    bench.sent_through = 0;
    bench.exported = false;
}

// Invalidate the internal reference before reporting success. File removal
// is best effort and runs on the worker, never on the display task.
static bool retire(void)
{
    if (recovery_pending()) {
        bench.retired = *recovery_pending();
        if (!recovery_forget()) {
            secure_clear(&bench.retired, sizeof bench.retired);
            return false;
        }
        wake_worker();
    }
    bench.restore_until = bench.retry_at = 0;
    return true;
}

static void sync_policy(void)
{
    uint64_t now = now_ms();
    if (bench.cached_note && now >= bench.cache_until) {
        erase_clip(bench.cached_note, bench.cached_bytes);
        bench.cached_note = NULL;
    }
    bool cancelled = bench.policy.state == EDITH_QUESTION_CANCELLED;
    question_policy_tick(&bench.policy, now);
    if (!bench.clip && bench.restore_until && now >= bench.restore_until && retire())
        question_policy_notice(&bench.policy, now, false);
    if (bench.policy.state != EDITH_QUESTION_WAITING &&
        bench.policy.state != EDITH_QUESTION_SENDING && bench.clip) {
        bool timed_out = !cancelled && bench.policy.state == EDITH_QUESTION_IDLE && bench.remaining_ms;
        if (!retire()) question_policy_disarm(&bench.policy);
        else if (timed_out) question_policy_notice(&bench.policy, now, false);
        discard_clip();
    }
    if (bench.policy.state == EDITH_QUESTION_IDLE) {
        bench.note = bench.local = false;
        if (bench.reconnect.seed[0]) secure_clear(&bench.reconnect, sizeof bench.reconnect);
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

#ifdef ESP_PLATFORM
typedef struct {
    uint32_t generation;
    size_t available, written;
    bool finished;
    export_mode_t probe;
    const uint8_t *pcm;
    uint8_t *out;
    SemaphoreHandle_t done;
    esp_pm_lock_handle_t speed;
    TickType_t yielded;
} encode_job_t;

static edith_audio_action_t capture_control(void *context, size_t pcm_bytes)
{
    encode_job_t *job = context;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    job->available = pcm_bytes;
    edith_audio_action_t action = EDITH_AUDIO_CONTINUE;
    if (bench.policy.state != EDITH_QUESTION_RECORDING || bench.policy.generation != job->generation)
        action = EDITH_AUDIO_CANCEL;
    else if (now_ms() >= bench.policy.recording_until)
        action = EDITH_AUDIO_LIMIT;
    else if (bench.policy.finish_requested)
        action = EDITH_AUDIO_FINISH;
    xSemaphoreGive(bench.lock);
    return action;
}

// Only the encoder waits. The higher-priority capture task keeps draining
// I2S, publishing a monotonically growing prefix under the policy lock.
static size_t await_pcm(void *arg, size_t need)
{
    encode_job_t *job = arg;
    for (;;) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        bool active = job->probe ? bench.exporting && bench.policy.state == EDITH_QUESTION_IDLE :
                      bench.policy.generation == job->generation &&
                      (bench.policy.state == EDITH_QUESTION_RECORDING ||
                       bench.policy.state == EDITH_QUESTION_PREPARING);
        size_t have = job->available;
        bool finished = job->finished;
        xSemaphoreGive(bench.lock);
        if (!active) return 0;
        bool waiting = !finished && have < need;
        if (waiting || xTaskGetTickCount() - job->yielded >= pdMS_TO_TICKS(200)) {
            vTaskDelay(1);
            job->yielded = xTaskGetTickCount();
        }
        if (!waiting) return have < need ? have : need;
    }
}

static void encode_task(void *arg)
{
    encode_job_t *job = arg;
    job->yielded = xTaskGetTickCount();
    job->written = edith_voice_opus_stream(job->pcm, esp_random(), job->out,
                                           EDITH_OPUS_CAPACITY, await_pcm, job);
    xSemaphoreGive(job->done);
    vTaskDeleteWithCaps(NULL);
}

static void begin_encode(encode_job_t *job, const uint8_t *wav)
{
    job->pcm = wav + EDITH_AUDIO_WAV_HEADER;
    job->out = heap_caps_malloc(EDITH_OPUS_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!job->out) return;
    job->done = xSemaphoreCreateBinary();
    if (!job->done) return;
    if (esp_pm_lock_create(ESP_PM_CPU_FREQ_MAX, 0, "voice", &job->speed) == ESP_OK)
        esp_pm_lock_acquire(job->speed);
    // Opus uses variable-sized stack scratch. Keep it off the internal heap.
    if (xTaskCreatePinnedToCoreWithCaps(encode_task, "edith_opus", 96 * 1024, job, 2, NULL,
                                        1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) != pdPASS) {
        vSemaphoreDelete(job->done);
        job->done = NULL;
    }
}

// Join even on cancellation, weak input or driver failure. Neither buffer
// can be destroyed or passed to storage until the encoder has released it.
static uint8_t *finish_encode(encode_job_t *job, size_t *bytes, bool usable)
{
    if (job->done) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        job->available = usable ? *bytes - EDITH_AUDIO_WAV_HEADER : 0;
        job->finished = true;
        xSemaphoreGive(bench.lock);
        xSemaphoreTake(job->done, portMAX_DELAY);
        vSemaphoreDelete(job->done);
    }
    if (job->speed) {
        esp_pm_lock_release(job->speed);
        esp_pm_lock_delete(job->speed);
    }
    if (usable && job->written && job->written < *bytes) {
        *bytes = job->written;
        return job->out;
    }
    erase_clip(job->out, EDITH_OPUS_CAPACITY);
    return NULL;
}

#endif

static void capture(uint32_t generation)
{
    uint8_t *clip = heap_caps_malloc(EDITH_AUDIO_WAV_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    edith_audio_result_t result = {0};
    encode_job_t job = {.generation = generation};
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    bool wireless = bench.policy.wireless && bench.policy.generation == generation;
    uint64_t note_at = wireless && bench.local ? bench.policy.armed_at : 0;
    uint64_t visible_at = bench.policy.recording_at;
    xSemaphoreGive(bench.lock);
    if (clip && wireless) begin_encode(&job, clip);
    esp_err_t err = clip ? edith_audio_capture(bench.bus, clip, EDITH_AUDIO_WAV_CAPACITY,
                                              capture_control, &job, &result) : ESP_ERR_NO_MEM;
    uint64_t closed = now_ms();
    if (note_at && visible_at >= note_at && result.first_frame_ms >= visible_at)
        ESP_LOGI("question", "note startup ms gesture-to-display %u display-to-frame %u lead-frames %u",
                 (unsigned)(visible_at - note_at), (unsigned)(result.first_frame_ms - visible_at),
                 result.lead_frames);
    ESP_LOGI("question", "capture %s, %u bytes, weak %d, clipping %d",
             esp_err_to_name(err), (unsigned)result.wav_bytes, result.weak, result.clipping);
    uint8_t sha[32];
    bool usable = err == ESP_OK && !result.weak && result.wav_bytes > EDITH_AUDIO_WAV_HEADER &&
                  result.wav_bytes <= EDITH_AUDIO_WAV_CAPACITY;
    size_t bytes = result.wav_bytes;
    size_t capacity = EDITH_AUDIO_WAV_CAPACITY;
    edith_question_state_t expected = EDITH_QUESTION_RECORDING;
    if (usable) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        sync_policy();
        if (bench.policy.wireless && bench.policy.state == expected && bench.policy.generation == generation) {
            question_policy_finish(&bench.policy, now_ms(), generation, EDITH_QUESTION_PREPARING);
            expected = EDITH_QUESTION_PREPARING;
            job.generation = generation = bench.policy.generation;
        }
        xSemaphoreGive(bench.lock);
    }
    uint8_t *ogg = finish_encode(&job, &bytes, usable && expected == EDITH_QUESTION_PREPARING);
    uint64_t packed = now_ms();
    if (usable) {
        if (ogg) {
            erase_clip(clip, capacity);
            clip = ogg;
            capacity = EDITH_OPUS_CAPACITY;
        }
        usable = mbedtls_sha256(clip, bytes, sha, 0) == 0;
    }

    recovery_t staged = {0};
    bool written = false;
    uint64_t staging = packed;
    if (usable) {
        uint8_t nonce[16];
        esp_fill_random(nonce, sizeof nonce);
        hex_encode(nonce, sizeof nonce, staged.id);
        hex_encode(sha, sizeof sha, staged.hash);
        if (expected == EDITH_QUESTION_PREPARING) {
            xSemaphoreTake(bench.lock, portMAX_DELAY);
            sync_policy();
            bool write_card = !bench.note || bench.local;
            const char *owner = assignment_voice();
            if (owner && bench.policy.state == expected && bench.policy.generation == generation) {
                strcpy(staged.owner, owner);
                strcpy(staged.session, bench.session);
                staged.bytes = bytes;
                staged.remaining_ms = (unsigned)(bench.policy.armed_until - bench.policy.recording_at);
            }
            xSemaphoreGive(bench.lock);
            staging = now_ms();
            if (staged.bytes && write_card) written = recovery_stage(&staged, clip);
        }
    }
    uint64_t staged_at = now_ms();
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    edith_question_state_t outcome = EDITH_QUESTION_ERROR;
    // A minus press or deadline during encoding or card I/O wins. The
    // uncommitted file cannot be discovered by a subsequent boot.
    bool eligible = bench.policy.state == expected && bench.policy.generation == generation;
    if (eligible && bench.local) {
        bool saved = written && notes_commit(&staged);
        question_policy_note_done(&bench.policy, now_ms(), saved ? EDITH_QUESTION_SAVED :
            err == ESP_OK && result.weak ? EDITH_QUESTION_WEAK : EDITH_QUESTION_ERROR);
        xSemaphoreGive(bench.lock);
        // An uncertain NVS write may already reference this file. Reconcile on boot.
        if (written && !saved && recovery_healthy()) recovery_remove(&staged);
        secure_clear(&staged, sizeof staged);
        erase_clip(clip, capacity);
        return;
    }
    if (written && eligible) {
        uint64_t now = now_ms();
        if (now >= bench.policy.upload_until) {
            eligible = false;
            sync_policy();
        } else {
            bench.reconnect.remaining_ms = (uint32_t)(bench.policy.upload_until - now);
            if (!recovery_commit(&staged, bench.reconnect.seed[0] ? &bench.reconnect : NULL))
                usable = false;
        }
    }
    if (usable)
        outcome = EDITH_QUESTION_WAITING;
    else if (err == ESP_OK && result.weak)
        outcome = EDITH_QUESTION_WEAK;
    if (eligible) {
        if (usable) {
            strcpy(bench.id, staged.id);
            strcpy(bench.hash, staged.hash);
            bench.remaining_ms = staged.remaining_ms;
            bench.clip = clip;
            bench.clip_bytes = bytes;
            bench.started_ms = (unsigned)(bench.policy.recording_at - bench.policy.armed_at);
            clip = NULL;
        }
        question_policy_finish(&bench.policy, now_ms(), generation, outcome);
        sync_policy();
    }
    xSemaphoreGive(bench.lock);
    if (wireless)
        ESP_LOGI("question", "post-mic ms encode %u digest %u card %u commit %u opus %d backed %d",
                 (unsigned)(packed - closed), (unsigned)(staging - packed), (unsigned)(staged_at - staging),
                 (unsigned)(now_ms() - staged_at), ogg != NULL, written && eligible && usable);
    if (written && !eligible) recovery_remove(&staged);
    secure_clear(&staged, sizeof staged);
    erase_clip(clip, capacity);
}

#ifdef ESP_PLATFORM
static bool same_export(uint32_t generation)
{
    return bench.policy.state == EDITH_QUESTION_WAITING &&
           bench.policy.generation == generation && bench.clip;
}

// Deterministic 20-second test pattern. Never reads the mic or a saved clip.
static void probe_bytes(uint8_t *raw, size_t offset, size_t count)
{
    static const uint8_t header[] = {
        0x52,0x49,0x46,0x46,0x24,0xc4,0x09,0x00,0x57,0x41,0x56,0x45,
        0x66,0x6d,0x74,0x20,0x10,0x00,0x00,0x00,0x01,0x00,0x01,0x00,
        0x80,0x3e,0x00,0x00,0x00,0x7d,0x00,0x00,0x02,0x00,0x10,0x00,
        0x64,0x61,0x74,0x61,0x00,0xc4,0x09,0x00
    };
    for (size_t i = 0; i < count; ++i, ++offset)
        raw[i] = offset < sizeof header ? header[offset] : (uint8_t)(offset - sizeof header);
}

// Local USB diagnostic. This never arms a session, exports bytes or starts I2S.
static void probe_codec(export_mode_t mode)
{
    size_t bytes = EDITH_AUDIO_WAV_CAPACITY;
    uint8_t *pattern = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (pattern) probe_bytes(pattern, 0, bytes);
    uint64_t start = now_ms();
    encode_job_t job = {.probe = mode};
    if (pattern) begin_encode(&job, pattern);
    if (job.done && mode == PACED_PROBE) {
        TickType_t tick = xTaskGetTickCount();
        for (unsigned i = 1; i <= EDITH_AUDIO_MAX_FRAMES; ++i) {
            vTaskDelayUntil(&tick, pdMS_TO_TICKS(20));
            xSemaphoreTake(bench.lock, portMAX_DELAY);
            job.available = i * EDITH_AUDIO_FRAME * 2;
            xSemaphoreGive(bench.lock);
        }
    }
    uint64_t closed = now_ms();
    uint8_t *ogg = finish_encode(&job, &bytes, pattern != NULL);
    if (ogg && mode == PACED_PROBE)
        fprintf(bench.usb, "Q PACED %u %" PRIu64 " %" PRIu64 "\n",
                (unsigned)bytes, closed - start, now_ms() - closed);
    else if (ogg) fprintf(bench.usb, "Q OPUS %u %" PRIu64 "\n", (unsigned)bytes, now_ms() - start);
    else fputs("Q ERROR codec\n", bench.usb);
    fflush(bench.usb);
    erase_clip(pattern, EDITH_AUDIO_WAV_CAPACITY);
    erase_clip(ogg, EDITH_OPUS_CAPACITY);
}

static void check_complete(venue_result_t result, void *pattern)
{
    free(pattern);
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    if (result == VENUE_DELIVERED)
        fprintf(bench.usb, "Q CHECKED %s\n", bench.checking);
    else
        fprintf(bench.usb, "Q ERROR check-%d %s\n", (int)result, bench.checking);
    fflush(bench.usb);
    bench.checking[0] = 0;
    xSemaphoreGive(bench.lock);
}

static bool start_check(const char *session)
{
    if (!venue_live_ready(session, 45000)) return false;
    uint8_t *pattern = heap_caps_malloc(EDITH_AUDIO_WAV_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!pattern) return false;
    probe_bytes(pattern, 0, EDITH_AUDIO_WAV_CAPACITY);
    if (!venue_live_send(session, "link-check", 0, pattern, EDITH_AUDIO_WAV_CAPACITY, check_complete, pattern)) {
        free(pattern);
        return false;
    }
    strcpy(bench.checking, session); // bench.lock also gates the completion callback
    return true;
}

bool edith_question_checking(void)
{
    if (!bench.lock) return false;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    bool active = bench.checking[0] != 0;
    xSemaphoreGive(bench.lock);
    return active;
}

static bool export_valid(uint32_t generation, export_mode_t mode)
{
    if (mode == PROBE)
        return bench.policy.state == EDITH_QUESTION_IDLE && bench.policy.generation == generation;
    return same_export(generation);
}

static void export_clip(uint32_t generation, export_mode_t mode, size_t first)
{
    char session[SESSION_LEN + 1], id[ID_LEN + 1], hash[HASH_LEN + 1];
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    if (!export_valid(generation, mode)) {
        xSemaphoreGive(bench.lock);
        return;
    }
    size_t size = mode == PROBE ? EDITH_AUDIO_WAV_CAPACITY : bench.clip_bytes;
    unsigned started = mode == PROBE ? 0 : bench.started_ms;
    if (mode == PROBE) {
        strcpy(session, "probe");
        strcpy(id, "00000000000000000000000000000000");
        strcpy(hash, "5ac1fe3b20ad4da34f8c303b8d120300be488abbfe30f51eede65d3a859e963f");
    } else {
        memcpy(session, bench.session, sizeof(session));
        memcpy(id, bench.id, sizeof(id));
        memcpy(hash, bench.hash, sizeof(hash));
    }
    xSemaphoreGive(bench.lock);

    size_t end = size;
    if (mode == STREAM) {
        fprintf(bench.usb, "Q BEGIN %s %s %u %zu %s\n", session, id, started, size, hash);
    } else {
        if (end > first + PAGE_BYTES) end = first + PAGE_BYTES;
        fprintf(bench.usb, "Q %s %s %s %u %zu %s %zu\n", mode == PROBE ? "TEST" : "BLOCK",
                session, id, started, size, hash, first);
    }
    uint32_t crc = 0;
    for (size_t offset = first; offset < end; offset += CHUNK) {
        uint8_t raw[CHUNK];
        unsigned char encoded[CHUNK * 4 / 3 + 1];
        size_t bytes = end - offset < CHUNK ? end - offset : CHUNK;
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        sync_policy();
        bool valid = export_valid(generation, mode);
        if (valid && mode == PROBE)
            probe_bytes(raw, offset, bytes);
        else if (valid)
            memcpy(raw, bench.clip + offset, bytes);
        xSemaphoreGive(bench.lock);
        if (!valid)
            goto aborted;
        if (mode != STREAM) crc = esp_crc32_le(crc, raw, bytes);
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
    bool finished = export_valid(generation, mode);
    if (finished && mode != PROBE) {
        if (end > bench.sent_through) bench.sent_through = end;
        bench.exported = bench.sent_through == size;
    }
    xSemaphoreGive(bench.lock);
    if (finished) {
        if (mode == STREAM) fprintf(bench.usb, "Q END %s\n", id);
        else fprintf(bench.usb, "Q DONE %zu %08" PRIx32 "\n", first, crc);
        fflush(bench.usb);
        return;
    }
aborted:
    fprintf(bench.usb, "Q ABORT %s\n", id);
    fflush(bench.usb);
}

static void wifi_complete(venue_result_t result, void *context);

static bool start_transfer(void)
{
    // Lock held. The venue client keeps the immutable WAV until its callback.
    if (!bench.clip || !question_policy_send(&bench.policy))
        return false;
    if (venue_live_send(bench.session, bench.id, 0, bench.clip, bench.clip_bytes,
                        wifi_complete, NULL))
        return true;
    question_policy_complete(&bench.policy, now_ms(), false);
    return false;
}

#endif

static void restore(const recovery_t *record)
{
    uint8_t *audio = recovery_read(record);
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    const recovery_t *r = recovery_pending();
    if (r && !strcmp(record->id, r->id) && bench.restore_until) {
        if (audio && question_policy_resume(&bench.policy, now_ms(), bench.restore_until)) {
            strcpy(bench.session, r->session);
            strcpy(bench.id, r->id);
            strcpy(bench.hash, r->hash);
            bench.remaining_ms = r->remaining_ms;
            bench.clip_bytes = r->bytes;
            bench.clip = audio;
            audio = NULL;
            bench.restore_until = bench.retry_at = 0;
        } else {
            bench.retry_at = now_ms() + 5000;
        }
    }
    bench.reading = false;
    xSemaphoreGive(bench.lock);
    erase_clip(audio, record->bytes);
}

static void load_note(const recovery_t *record)
{
    uint8_t *audio = recovery_read(record);
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    const recovery_t *head = notes_first();
    if (head && !strcmp(head->id, record->id) && audio) {
        bench.cached_note = audio;
        bench.cached_bytes = record->bytes;
        bench.cache_until = now_ms() + 30000;
        audio = NULL;
    } else bench.missing_until = now_ms() + 3000;
    bench.loading_note = false;
    xSemaphoreGive(bench.lock);
    erase_clip(audio, record->bytes);
}

#ifdef ESP_PLATFORM
static void worker(void *arg)
{
    (void)arg;
    for (;;) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        bench.parked = NULL;
        sync_policy();
        if (bench.reading || bench.retired.bytes) {
            bool read = bench.reading && recovery_pending();
            recovery_t record = read ? *recovery_pending() : bench.retired;
            if (!read) {
                bench.reading = false;
                secure_clear(&bench.retired, sizeof bench.retired);
            }
            xSemaphoreGive(bench.lock);
            if (read) restore(&record);
            else if (record.bytes) recovery_remove(&record);
            secure_clear(&record, sizeof record);
            continue;
        }
        if (bench.loading_note && bench.policy.state == EDITH_QUESTION_IDLE) {
            const recovery_t *head = notes_first();
            recovery_t record = {0};
            if (head) record = *head;
            else bench.loading_note = false;
            xSemaphoreGive(bench.lock);
            if (record.bytes) load_note(&record);
            secure_clear(&record, sizeof record);
            continue;
        }
        if (bench.policy.state == EDITH_QUESTION_IDLE && !bench.export_requested) {
            bench.parked = xTaskGetCurrentTaskHandle();
            xSemaphoreGive(bench.lock);
            ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(1000));
            continue;
        }
        if (bench.policy.live && bench.policy.send_requested)
            start_transfer();
        edith_question_state_t state = bench.policy.state;
        uint32_t generation = bench.policy.generation;
        export_mode_t mode = bench.export_requested;
        size_t first = bench.request_offset;
        bench.exporting = mode != NONE;
        bench.capturing = state == EDITH_QUESTION_RECORDING;
        bench.export_requested = NONE;
        xSemaphoreGive(bench.lock);

        if (state == EDITH_QUESTION_RECORDING) {
            capture(generation);
            xSemaphoreTake(bench.lock, portMAX_DELAY);
            bench.capturing = false;
            xSemaphoreGive(bench.lock);
        } else if (mode != NONE) {
            bool codec = mode == CODEC_PROBE || mode == PACED_PROBE;
            if (codec) probe_codec(mode);
            else export_clip(generation, mode, first);
            xSemaphoreTake(bench.lock, portMAX_DELAY);
            if (codec) bench.checking[0] = 0;
            bench.exporting = false;
            xSemaphoreGive(bench.lock);
        }
        vTaskDelay(pdMS_TO_TICKS(10) + 1);
    }
}

#endif

bool edith_question_clear_idle(void)
{
    if (!bench.lock) return true;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    bool idle = bench.policy.state == EDITH_QUESTION_IDLE && !bench.clip && !bench.capturing &&
                !bench.exporting && !bench.export_requested && !bench.checking[0] && !bench.reading;
    if (idle) {
        secure_clear(bench.session, sizeof bench.session);
        secure_clear(bench.hash, sizeof bench.hash);
        secure_clear(bench.id, sizeof bench.id);
        secure_clear(bench.checking, sizeof bench.checking);
        secure_clear(bench.delivered, sizeof bench.delivered);
        bench.started_ms = 0;
        bench.request_offset = bench.sent_through = 0;
        bench.exported = false;
    }
    xSemaphoreGive(bench.lock);
    return idle;
}

// The short automatic radio window ended before the original upload
// deadline. Leave the reference available for a supervised desk retry.
void edith_question_suspend_recovery(void)
{
    if (!bench.lock) return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    if (recovery_pending()) {
        bench.restore_until = bench.retry_at = 0;
        if (bench.policy.wireless) {
            discard_clip();
            question_policy_disarm(&bench.policy);
            sync_policy();
        }
    }
    xSemaphoreGive(bench.lock);
}

bool edith_question_return(void)
{
    if (notes_count()) return false;
    if (!bench.lock) return recovery_forget();
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    bool ok = bench.policy.state == EDITH_QUESTION_IDLE && !bench.capturing &&
              !bench.reading && retire();
    xSemaphoreGive(bench.lock);
    return ok;
}

#ifdef ESP_PLATFORM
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
    if (xTaskCreate(worker, "edith_question", 9216, NULL, 4, NULL) != pdPASS) {
        vSemaphoreDelete(bench.lock);
        bench.lock = NULL;
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

#endif

void edith_question_single_tap(uint32_t generation)
{
    if (!bench.lock) return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    if (!bench.note && bench.policy.generation == generation) question_policy_ask(&bench.policy);
    xSemaphoreGive(bench.lock);
}

bool edith_note_begin(uint32_t generation)
{
    if (!bench.lock) return false;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    bool ok = bench.policy.generation == generation && assignment_voice() &&
        recovery_healthy() && !recovery_pending() && !bench.capturing && !bench.reading &&
        !bench.exporting && !bench.export_requested && !bench.checking[0];
    if (ok && bench.note && !bench.local) {
        ok = question_policy_note_tap(&bench.policy);
    } else if (ok && (bench.policy.state == EDITH_QUESTION_IDLE ||
                      (bench.policy.wireless && question_policy_can_start(&bench.policy)))) {
        // Abandon an unstarted room prompt before creating the local note.
        // No room session, automatic restart profile or remote send can follow it.
        question_policy_disarm(&bench.policy);
        sync_policy();
        uint8_t nonce[12];
        esp_fill_random(nonce, sizeof nonce);
        hex_encode(nonce, sizeof nonce, bench.session);
        bench.note = bench.local = true;
        question_policy_note(&bench.policy, now_ms(), notes_count() >= NOTE_CAPACITY);
    } else ok = false;
    xSemaphoreGive(bench.lock);
    return ok;
}

void edith_question_buttons(bool plus_down, bool minus_down)
{
    if (!bench.lock)
        return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    edith_question_state_t before = bench.policy.state;
    question_policy_buttons(&bench.policy, now_ms(), plus_down, minus_down);
    if (bench.local && before != EDITH_QUESTION_CANCELLED && bench.policy.state == EDITH_QUESTION_CANCELLED)
        question_policy_note_done(&bench.policy, now_ms(), EDITH_QUESTION_CANCELLED);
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
    view.backed = recovery_pending() != NULL;
    view.note = bench.note;
    view.local = bench.local;
    view.full = notes_count() >= NOTE_CAPACITY;
    xSemaphoreGive(bench.lock);
    return view;
}

void edith_question_visible(uint32_t generation)
{
    if (!bench.lock)
        return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    question_policy_visible(&bench.policy, now_ms(), generation);
    if (bench.policy.state == EDITH_QUESTION_RECORDING) wake_worker();
    xSemaphoreGive(bench.lock);
}

void edith_question_prompt(uint32_t generation, bool visible)
{
    if (!bench.lock) return;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    if (bench.policy.wireless && !bench.local && generation == bench.policy.generation) {
        if (!visible) bench.policy.prompt_at = 0;
        else if (!bench.policy.prompt_at) bench.policy.prompt_at = now_ms();
    }
    xSemaphoreGive(bench.lock);
}

static bool identifier(const char *text)
{
    const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
    return *text && text[strspn(text, alphabet)] == 0;
}

// Only the authenticated staff link reaches this branch. After reset the
// clock has no relationship to the original room or its upload deadline.
static size_t pending_locked(const recovery_t *r, const char *command, uint64_t now,
                             uint64_t challenge_ms, uint64_t expires_ms, char *reply, size_t capacity)
{
    const char *owner = assignment_voice();
    if (!owner || strcmp(owner, r->owner)) return 0;
    char sid[25], id[33], hash[65], extra;
    unsigned remaining;
    if (sscanf(command, "RESUME %24s %32s %u %c", sid, id, &remaining, &extra) == 3) {
        uint64_t until = challenge_ms + remaining;
        if (strcmp(sid, r->session) || strcmp(id, r->id) || remaining > 3720000 ||
            until <= now || until > expires_ms) return 0;
        if (!bench.restore_until || until < bench.restore_until) bench.restore_until = until;
        if (now >= bench.retry_at) bench.reading = true;
    } else if (sscanf(command, "ACK %24s %32s %64s %c", sid, id, hash, &extra) == 3) {
        if (strcmp(sid, r->session) || strcmp(id, r->id) || strcmp(hash, r->hash) || !retire())
            return 0;
        strcpy(bench.delivered, sid);
        bench.delivered_note = false;
        question_policy_notice(&bench.policy, now, true);
        return snprintf(reply, capacity, "SAVED");
    } else if (sscanf(command, "EXPIRE %24s %32s %c", sid, id, &extra) == 2) {
        if (strcmp(sid, r->session) || strcmp(id, r->id) || !retire()) return 0;
        question_policy_notice(&bench.policy, now, false);
        return snprintf(reply, capacity, "IDLE");
    } else if (strcmp(command, "POLL") && strncmp(command, "OPEN ", 5)) return 0;
    const char *status = bench.reading ? "READING" : now < bench.retry_at ? "MISSING" : "PENDING";
    return snprintf(reply, capacity, "%s %s %s %s %u %u", status, r->session, r->id,
                    r->hash, (unsigned)r->bytes, (unsigned)r->remaining_ms);
}

static size_t remote_locked(const char *command, uint64_t challenge_ms, uint64_t expires_ms,
                            uint8_t *reply, size_t capacity)
{
    question_policy_t *p = &bench.policy;
    uint64_t now = now_ms();
    if (capacity < 192 || now >= expires_ms || bench.export_requested || bench.exporting ||
        bench.checking[0] || (!p->wireless && p->state != EDITH_QUESTION_IDLE)) return 0;
    // Purpose is inside the authenticated command. A room client cannot poll,
    // fetch or acknowledge a private clip, even with the correct IDs.
    if (bench.local) return 0;
    bool note = !strncmp(command, "NOTE ", 5);
    if (note) {
        if (recovery_pending() || !assignment_voice()) return 0;
        command += 5;
        if (p->state == EDITH_QUESTION_IDLE) {
            const recovery_t *head = notes_first();
            if (head && strcmp(head->owner, assignment_voice())) return 0;
            if (!strcmp(command, "NEXT")) {
                if (!head) return snprintf((char *)reply, capacity, "EMPTY");
                if (bench.cached_note)
                    return snprintf((char *)reply, capacity, "NOTE %s %s %u",
                                    head->id, head->hash, (unsigned)head->bytes);
                if (now < bench.missing_until) return snprintf((char *)reply, capacity, "MISSING");
                bench.loading_note = true;
                return snprintf((char *)reply, capacity, "READING");
            }
            if (head && !strncmp(command, "FETCH ", 6) && !strcmp(command + 6, head->id) &&
                bench.cached_note && capacity >= bench.cached_bytes) {
                memcpy(reply, bench.cached_note, bench.cached_bytes);
                return bench.cached_bytes;
            }
            char id[33], hash[65], extra;
            if (head && !bench.retired.bytes && !bench.loading_note &&
                sscanf(command, "COMMIT %32s %64s %c", id, hash, &extra) == 2) {
                bench.retired = *head;
                if (!notes_ack(assignment_voice(), id, hash)) {
                    secure_clear(&bench.retired, sizeof bench.retired);
                    return 0;
                }
                erase_clip(bench.cached_note, bench.cached_bytes);
                bench.cached_note = NULL;
                return snprintf((char *)reply, capacity, "SAVED");
            }
        }
    }
    if (p->state != EDITH_QUESTION_IDLE && note != bench.note) return 0;
    if (!bench.clip && recovery_pending())
        return pending_locked(recovery_pending(), command, now, challenge_ms, expires_ms,
                              (char *)reply, capacity);
    if (!note && !strcmp(command, "PROBE") && p->state == EDITH_QUESTION_IDLE && !bench.capturing &&
        capacity >= EDITH_AUDIO_WAV_CAPACITY) {
        probe_bytes(reply, 0, EDITH_AUDIO_WAV_CAPACITY);
        return EDITH_AUDIO_WAV_CAPACITY;
    }

    char sid[25], id[33], hash[65], extra;
    unsigned duration, grace;
    if (p->state == EDITH_QUESTION_EXPIRED || p->state == EDITH_QUESTION_SAVED) {
        if (strcmp(command, "POLL") && strncmp(command, "OPEN ", 5)) return 0;
        return snprintf((char *)reply, capacity, "%s", p->state == EDITH_QUESTION_SAVED ? "SAVED" : "IDLE");
    }
    if (sscanf(command, "OPEN %24s %u %u %c", sid, &duration, &grace, &extra) == 3 &&
        strlen(sid) == 24 && identifier(sid) && duration <= 3600000 && grace >= 20000 && grace <= 120000) {
        uint64_t deadline = challenge_ms + duration;
        if (note == bench.delivered_note && !strcmp(sid, bench.delivered))
            return snprintf((char *)reply, capacity, "SAVED");
        if (bench.capturing && !p->wireless) return 0;
        bool new_offer = p->state == EDITH_QUESTION_IDLE;
        if (new_offer && (p->plus_raw || (p->plus_changed && now - p->plus_changed <= 450))) return 0;
        if ((!p->wireless || !strcmp(sid, bench.session)) && deadline > now &&
            deadline + grace <= expires_ms &&
            question_policy_open(p, now, deadline, deadline + grace)) {
            if (new_offer) {
                bench.note = note;
                p->note_only = note;
                if (!note) fleet_snapshot(&bench.reconnect);
            }
            strcpy(bench.session, sid);
        } else if (!p->wireless || strcmp(sid, bench.session)) return 0;
    } else if (note && sscanf(command, "EMPTY %24s %32s %64s %c", sid, id, hash, &extra) == 3) {
        if (p->state != EDITH_QUESTION_SENDING || !bench.clip || strcmp(sid, bench.session) ||
            strcmp(id, bench.id) || strcmp(hash, bench.hash)) return 0;
        discard_clip();
        question_policy_unheard(p, now);
        return snprintf((char *)reply, capacity, "UNHEARD");
    } else if (sscanf(command, "GET %24s %32s %c", sid, id, &extra) == 2) {
        if (!p->wireless || strcmp(sid, bench.session) || strcmp(id, bench.id) || !bench.clip ||
            capacity < bench.clip_bytes ||
            (p->state != EDITH_QUESTION_SENDING && !question_policy_send(p))) return 0;
        // Retries use these exact bytes, including the original Ogg serial and digest.
        memcpy(reply, bench.clip, bench.clip_bytes);
        return bench.clip_bytes;
    } else if (sscanf(command, "ACK %24s %32s %64s %c", sid, id, hash, &extra) == 3) {
        if (!p->wireless || (p->state != EDITH_QUESTION_SENDING && p->state != EDITH_QUESTION_WAITING) ||
            !bench.clip || strcmp(sid, bench.session) || strcmp(id, bench.id) ||
            strcmp(hash, bench.hash) || !retire()) return 0;
        strcpy(bench.delivered, sid);
        bench.delivered_note = note;
        if (p->state == EDITH_QUESTION_WAITING) question_policy_send(p);
        question_policy_complete(p, now, true);
        discard_clip();
        return snprintf((char *)reply, capacity, "SAVED");
    } else if (strcmp(command, "POLL")) return 0;

    if (p->state == EDITH_QUESTION_IDLE) return snprintf((char *)reply, capacity, "IDLE");
    if (bench.clip && (p->state == EDITH_QUESTION_WAITING || p->state == EDITH_QUESTION_SENDING))
        return snprintf((char *)reply, capacity, "CLIP %s %s %s %u %u", bench.session, bench.id, bench.hash,
                        (unsigned)bench.clip_bytes, bench.remaining_ms);
    // A 0.42 bridge already understands waiting without a downloadable clip.
    unsigned status = p->state == EDITH_QUESTION_PREPARING ? EDITH_QUESTION_WAITING : p->state;
    return snprintf((char *)reply, capacity, "OPEN %s %u", bench.session, status);
}

size_t edith_question_reply_capacity(const char *command)
{
    if (!strncmp(command, "NOTE FETCH ", 11)) return EDITH_AUDIO_WAV_CAPACITY;
    if (!strcmp(command, "PROBE")) return EDITH_AUDIO_WAV_CAPACITY;
    if (!strncmp(command, "NOTE ", 5)) command += 5;
    size_t capacity = 192;
    if (bench.lock && !strncmp(command, "GET ", 4)) {
        xSemaphoreTake(bench.lock, portMAX_DELAY);
        if (bench.clip_bytes > capacity) capacity = bench.clip_bytes;
        xSemaphoreGive(bench.lock);
    }
    return capacity;
}

size_t edith_question_remote(const char *command, uint64_t challenge_ms, uint64_t expires_ms,
                             uint8_t *reply, size_t capacity)
{
    if (!bench.lock) return 0;
    xSemaphoreTake(bench.lock, portMAX_DELAY);
    sync_policy();
    size_t n = remote_locked(command, challenge_ms, expires_ms, reply, capacity);
    if (bench.reading || bench.loading_note || bench.retired.bytes) wake_worker();
    xSemaphoreGive(bench.lock);
    return n <= capacity ? n : 0;
}

#ifdef ESP_PLATFORM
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
    if (bench.policy.wireless || recovery_pending()) {
        xSemaphoreGive(bench.lock);
        fputs("Q ERROR busy\n", bench.usb);
        fflush(bench.usb);
        return true;
    }
    bool matches = strcmp(bench.session, session) == 0;
    bool free_to_send = !bench.export_requested && !bench.exporting && !bench.checking[0];
    bool probe = fields == 3 && strcmp(command, "PROBE") == 0 && strcmp(session, "probe") == 0 &&
                 bench.policy.state == EDITH_QUESTION_IDLE;
    bool read_page = !bench.policy.live && fields == 3 && matches && strcmp(command, "READ") == 0 &&
                     bench.policy.state == EDITH_QUESTION_WAITING;
    if (fields == 2 && (!strcmp(command, "OPUS") || !strcmp(command, "PACED")) &&
        !strcmp(session, "probe") && free_to_send &&
        !bench.capturing && !bench.clip && bench.policy.state == EDITH_QUESTION_IDLE) {
        strcpy(bench.checking, "probe");
        bench.export_requested = !strcmp(command, "PACED") ? PACED_PROBE : CODEC_PROBE;
        response = NULL;
    } else if (fields == 2 && strcmp(command, "CHECK") == 0 && free_to_send &&
        bench.policy.state == EDITH_QUESTION_IDLE) {
        response = start_check(session) ? NULL : "ERROR venue";
    } else if (fields == 2 && strcmp(command, "LIVE") == 0 && free_to_send &&
        venue_live_ready(session, 350000) && question_policy_live(&bench.policy, now_ms())) {
        strcpy(bench.session, session);
        response = "LIVE";
    } else if (fields == 2 && strcmp(command, "ARM") == 0 &&
        free_to_send && question_policy_arm(&bench.policy, now_ms())) {
        strcpy(bench.session, session);
        fprintf(bench.usb, "Q PAGES %s\n", session);
        response = "ARMED";
    } else if (fields == 2 && matches && strcmp(command, "DISARM") == 0 &&
               bench.policy.state != EDITH_QUESTION_SENDING) {
        question_policy_disarm(&bench.policy);
        sync_policy();
        response = "DISARMED";
    } else if (!bench.policy.live && fields == 2 && matches && strcmp(command, "WIFI") == 0 &&
               free_to_send && !bench.sent_through && bench.clip &&
               bench.policy.state == EDITH_QUESTION_WAITING) {
        response = start_transfer() ? "SENDING" : "ERROR venue";
    } else if ((probe || read_page) && free_to_send && strlen(id) <= 6 &&
               strspn(id, "0123456789") == strlen(id)) {
        size_t offset = (size_t)strtoul(id, NULL, 10);
        if (offset % PAGE_BYTES == 0 && (probe ? offset < EDITH_AUDIO_WAV_CAPACITY :
            (offset < bench.clip_bytes && offset <= bench.sent_through))) {
            bench.export_requested = probe ? PROBE : PAGE;
            bench.request_offset = offset;
            response = NULL; // the worker emits the response
        }
    } else if (!bench.policy.live && fields == 2 && matches && strcmp(command, "EXPORT") == 0 &&
               free_to_send && bench.policy.state == EDITH_QUESTION_WAITING) {
        bench.export_requested = STREAM;
        bench.request_offset = 0;
        bench.exported = false;
        response = "EXPORTING";
    } else if (fields == 4 && matches && strcmp(command, "ACK") == 0 &&
               strcmp(bench.id, id) == 0 && strcmp(bench.hash, hash) == 0 &&
               (bench.exported || bench.policy.state == EDITH_QUESTION_SAVED)) {
        question_policy_saved(&bench.policy);
        discard_clip();
        response = "SAVED";
    }
    if (bench.export_requested) wake_worker();
    xSemaphoreGive(bench.lock);
    if (response) {
        fprintf(bench.usb, "Q %s %s\n", response, session);
        fflush(bench.usb);
    }
    return true;
}
#endif
