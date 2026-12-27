#include "venue_live.h"
#include "venue_usb_config.h"

#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include <string.h>
#include <sys/time.h>

static venue_usb_state_t state;
static SemaphoreHandle_t state_lock;
static esp_timer_handle_t expiry_timer;
static bool in_flight;
static venue_complete_fn completion;
static void *completion_context;

static uint64_t monotonic_ms(void) {
    return (uint64_t)esp_timer_get_time() / 1000;
}

static bool set_trusted_clock(uint64_t seconds) {
    const time_t epoch = (time_t)seconds;
    if (epoch < 0 || (uint64_t)epoch != seconds) return false;
    const struct timeval time = {.tv_sec = epoch, .tv_usec = 0};
    return settimeofday(&time, NULL) == 0;
}

static void expire_locked(uint64_t now) {
    if (venue_usb_expire(&state, now) && in_flight) venue_link_cancel();
}

static bool arm_locked(uint64_t now) {
    esp_timer_stop(expiry_timer);
    uint64_t next = state.active.expires_ms;
    if (state.stage.expires_ms && (!next || state.stage.expires_ms < next))
        next = state.stage.expires_ms;
    if (!next || esp_timer_start_once(expiry_timer, next > now ? (next - now) * 1000 : 1) == ESP_OK)
        return true;
    venue_erase(&state, sizeof(state));
    if (in_flight) venue_link_cancel();
    return false;
}

static void on_expiry(void *unused) {
    (void)unused;
    xSemaphoreTake(state_lock, portMAX_DELAY);
    const uint64_t now = monotonic_ms();
    expire_locked(now);
    arm_locked(now);
    xSemaphoreGive(state_lock);
}

bool venue_live_init(void) {
    if (state_lock) return true;
    state_lock = xSemaphoreCreateMutex();
    if (!state_lock) return false;
    const esp_timer_create_args_t args = {.callback = on_expiry, .name = "venue-expiry"};
    if (esp_timer_create(&args, &expiry_timer) == ESP_OK) return true;
    vSemaphoreDelete(state_lock);
    state_lock = NULL;
    return false;
}

bool venue_live_clear_idle(void) {
    if (!state_lock) return true;
    xSemaphoreTake(state_lock, portMAX_DELAY);
    bool idle = !in_flight;
    if (idle) {
        esp_timer_stop(expiry_timer);
        venue_erase(&state, sizeof state);
    }
    xSemaphoreGive(state_lock);
    return idle;
}

bool venue_live_usb_line(const char *line, size_t length, FILE *out) {
    if (!line || !length || line[0] != 'V' || (length > 1 && line[1] != ' '))
        return false;
    venue_usb_result_t result = VENUE_USB_ERROR;
    if (state_lock) {
        xSemaphoreTake(state_lock, portMAX_DELAY);
        const uint64_t now = monotonic_ms();
        expire_locked(now);
        result = venue_usb_receive(&state, line, length, now, in_flight, set_trusted_clock);
        if (result == VENUE_USB_CLEAR && in_flight) venue_link_cancel();
        if (!arm_locked(now)) result = VENUE_USB_ERROR;
        xSemaphoreGive(state_lock);
    }
    if (out) {
        switch (result) {
            case VENUE_USB_BEGIN: fputs("V OK BEGIN\n", out); break;
            case VENUE_USB_DATA: fputs("V OK DATA\n", out); break;
            case VENUE_USB_COMMIT: fputs("V OK COMMIT\n", out); break;
            case VENUE_USB_CLEAR: fputs("V OK CLEAR\n", out); break;
            default: fputs("V ERR\n", out); break;
        }
        fflush(out);
    }
    return true;
}

static const char *active_field(venue_usb_field_t field) {
    return state.active.bytes + state.active.fields[field];
}

bool venue_live_ready(const char *session, uint64_t required_ms) {
    if (!state_lock || !venue_id_valid(session)) return false;
    xSemaphoreTake(state_lock, portMAX_DELAY);
    const uint64_t now = monotonic_ms();
    expire_locked(now);
    bool ready = !in_flight && !state.stage.expires_ms &&
                 state.active.expires_ms > now && state.active.expires_ms - now >= required_ms &&
                 strcmp(session, active_field(VENUE_USB_SESSION)) == 0;
    xSemaphoreGive(state_lock);
    return ready;
}

static void on_completion(venue_result_t result, void *unused) {
    (void)unused;
    xSemaphoreTake(state_lock, portMAX_DELAY);
    venue_complete_fn callback = completion;
    void *context = completion_context;
    completion = NULL;
    completion_context = NULL;
    in_flight = false;
    xSemaphoreGive(state_lock);
    callback(result, context);
}

bool venue_live_send(const char *session, const char *id, uint64_t started_unix_ms,
                     const uint8_t *wav, size_t len, venue_complete_fn completed, void *context) {
    if (!state_lock || !venue_id_valid(session) || !completed) return false;
    xSemaphoreTake(state_lock, portMAX_DELAY);
    const uint64_t now = monotonic_ms();
    expire_locked(now);
    bool started = false;
    if (state.active.expires_ms && !in_flight && !state.stage.expires_ms &&
        strcmp(session, active_field(VENUE_USB_SESSION)) == 0) {
        const venue_provision_t provision = {
            .opted_in = true, .ssid = active_field(VENUE_USB_SSID), .passphrase = active_field(VENUE_USB_PASS),
            .hostname = active_field(VENUE_USB_HOST), .port = state.active.port, .ca_pem = active_field(VENUE_USB_CA),
            .device_id = active_field(VENUE_USB_DEVICE), .device_token = active_field(VENUE_USB_TOKEN),
        };
        const venue_question_t question = {
            .session_id = session, .question_id = id, .started_unix_ms = started_unix_ms,
            .wav = wav, .wav_size = len,
        };
        started = venue_link_start(&provision, &question, on_completion, NULL);
        if (started) {
            in_flight = true;
            completion = completed;
            completion_context = context;
        }
    }
    xSemaphoreGive(state_lock);
    return started;
}
