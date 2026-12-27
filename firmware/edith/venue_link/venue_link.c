#include "venue_link.h"
#include "venue_protocol.h"

#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "mbedtls/sha256.h"
#include "sdkconfig.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>

enum { GOT_IP = BIT0, LOST_WIFI = BIT1, JOIN_MS = 8000, TRANSFER_MS = 25000, IO_MS = 3500 };

typedef struct {
    wifi_config_t wifi;
    char host[VENUE_HOST_MAX + 1];
    char device[VENUE_ID_MAX + 1];
    char auth[VENUE_TOKEN_MAX + sizeof("Bearer ")];
    char session[VENUE_ID_MAX + 1];
    char question_id[VENUE_ID_MAX + 1];
    uint16_t port;
    char ca[VENUE_CA_MAX + 1];
    venue_question_t question;
    venue_complete_fn completed;
    void *context;
    EventGroupHandle_t events;
    esp_netif_t *netif;
    int64_t deadline_us;
} transfer_t;

static atomic_flag busy = ATOMIC_FLAG_INIT;
static atomic_bool abort_requested;

void venue_link_cancel(void) {
    atomic_store(&abort_requested, true);
}

static void station_event(void *context, esp_event_base_t base, int32_t id, void *data) {
    transfer_t *transfer = context;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED)
        xEventGroupSetBits(transfer->events, LOST_WIFI);
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP &&
        ((ip_event_got_ip_t *)data)->esp_netif == transfer->netif)
        xEventGroupSetBits(transfer->events, GOT_IP);
}

static bool network_ready(const transfer_t *transfer) {
    return !atomic_load(&abort_requested) && esp_timer_get_time() < transfer->deadline_us &&
           !(xEventGroupGetBits(transfer->events) & LOST_WIFI);
}

static EventBits_t wait_station(transfer_t *transfer, EventBits_t mask, unsigned timeout) {
    const TickType_t start = xTaskGetTickCount();
    const TickType_t max_wait = pdMS_TO_TICKS(timeout);
    const TickType_t slice = pdMS_TO_TICKS(50) + 1;
    while (!atomic_load(&abort_requested)) {
        const TickType_t elapsed = xTaskGetTickCount() - start;
        if (elapsed >= max_wait) break;
        const TickType_t remaining = max_wait - elapsed;
        const EventBits_t bits = xEventGroupWaitBits(transfer->events, mask, pdFALSE, pdFALSE,
                                                    remaining < slice ? remaining : slice);
        if (bits & mask) return bits;
    }
    return 0;
}

static int timeout_ms(const transfer_t *transfer) {
    const int64_t remaining = (transfer->deadline_us - esp_timer_get_time()) / 1000;
    return remaining < 1 ? 1 : (remaining > IO_MS ? IO_MS : (int)remaining);
}

static unsigned retry_ms(const char *value) {
    unsigned seconds = 0;
    if (!value || !*value) return 0;
    for (; *value; value++) {
        if (*value < '0' || *value > '9') return 0;
        if (seconds >= 60) return 60000;
        seconds = seconds * 10 + (unsigned)(*value - '0');
    }
    return seconds > 60 ? 60000 : seconds * 1000;
}

static esp_err_t response_header(esp_http_client_event_t *event) {
    if (event->event_id == HTTP_EVENT_ON_HEADER &&
        strcasecmp(event->header_key, "Retry-After") == 0) {
        venue_reply_t *reply = event->user_data;
        reply->retry_after_ms = retry_ms(event->header_value);
    }
    return ESP_OK;
}

static void request(void *context, const char *path, const char *permit,
                    const char *sha256, const void *body, size_t length, venue_reply_t *reply) {
    const transfer_t *transfer = context;
    if (!network_ready(transfer)) return;
    const esp_http_client_config_t config = {
        .host = transfer->host, .path = path, .port = transfer->port,
        .transport_type = HTTP_TRANSPORT_OVER_SSL,
        .cert_pem = transfer->ca, .skip_cert_common_name_check = false,
        .disable_auto_redirect = true, .max_authorization_retries = -1,
        .timeout_ms = timeout_ms(transfer),
        .method = permit ? HTTP_METHOD_PUT : HTTP_METHOD_POST,
        .event_handler = response_header, .user_data = reply,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) return;

    if (esp_http_client_set_header(client, "Authorization", transfer->auth) != ESP_OK ||
        esp_http_client_set_header(client, "X-Device", transfer->device) != ESP_OK ||
        esp_http_client_set_header(client, "Content-Type", permit ? "audio/wav" : "application/json") != ESP_OK)
        goto cleanup;
    if (permit &&
        (esp_http_client_set_header(client, "X-Permit", permit) != ESP_OK ||
         esp_http_client_set_header(client, "X-Session", transfer->session) != ESP_OK ||
         esp_http_client_set_header(client, "X-SHA256", sha256) != ESP_OK))
        goto cleanup;
    if (esp_http_client_open(client, (int)length) != ESP_OK) goto cleanup;

    for (size_t offset = 0; offset < length;) {
        if (!network_ready(transfer)) goto cleanup;
        const size_t remaining = length - offset;
        const int chunk = remaining < 4096 ? (int)remaining : 4096;
        esp_http_client_set_timeout_ms(client, timeout_ms(transfer));
        const int sent = esp_http_client_write(client, (const char *)body + offset, chunk);
        if (sent <= 0) goto cleanup;
        offset += (size_t)sent;
    }

    if (!network_ready(transfer)) goto cleanup;
    esp_http_client_set_timeout_ms(client, timeout_ms(transfer));
    const int64_t size = esp_http_client_fetch_headers(client);
    if (size < 0) goto cleanup;
    const int status = esp_http_client_get_status_code(client);
    if (status != 200 && status != 409) {
        reply->status = status;
        goto cleanup;
    }
    if (size >= VENUE_REPLY_MAX) {
        reply->status = status; /* A bounded parser will refuse the truncated response. */
        goto cleanup;
    }
    while (reply->length < sizeof(reply->json) - 1) {
        if (!network_ready(transfer)) goto cleanup;
        esp_http_client_set_timeout_ms(client, timeout_ms(transfer));
        const int count = esp_http_client_read(client, reply->json + reply->length,
                                               (int)(sizeof(reply->json) - 1 - reply->length));
        if (count < 0) goto cleanup;
        if (count == 0) break;
        reply->length += (size_t)count;
        if (esp_http_client_is_complete_data_received(client)) break;
    }
    if (!esp_http_client_is_complete_data_received(client)) reply->length = 0;
    reply->status = status;
cleanup:
    esp_http_client_cleanup(client);
}

static bool wait_retry(void *context, unsigned retry_after_ms) {
    transfer_t *transfer = context;
    const unsigned delay = retry_after_ms + 250 + esp_random() % 751;
    if (!network_ready(transfer) || (int64_t)delay * 1000 >= transfer->deadline_us - esp_timer_get_time())
        return false;
    wait_station(transfer, LOST_WIFI, delay);
    return network_ready(transfer);
}

static venue_result_t run_transfer(transfer_t *transfer) {
    unsigned char hash[32];
    char sha256[65];
    static const char hex[] = "0123456789abcdef";
    if (mbedtls_sha256(transfer->question.wav, transfer->question.wav_size, hash, 0) != 0)
        return VENUE_REJECTED;
    for (size_t i = 0; i < sizeof(hash); i++) {
        sha256[i * 2] = hex[hash[i] >> 4];
        sha256[i * 2 + 1] = hex[hash[i] & 15];
    }
    sha256[64] = '\0';
    transfer->deadline_us = esp_timer_get_time() + (int64_t)TRANSFER_MS * 1000;
    return venue_exchange(&transfer->question, sha256, request, wait_retry, transfer);
}

static void worker(void *data) {
    transfer_t *transfer = data;
    venue_result_t result = VENUE_WIFI_UNAVAILABLE;
    esp_event_handler_instance_t wifi_handler = NULL, ip_handler = NULL;
    bool initialized = false, started = false;
    wifi_mode_t existing;
    if (atomic_load(&abort_requested)) goto done;
    const esp_err_t netif_result = esp_netif_init();
    if (netif_result != ESP_OK && netif_result != ESP_ERR_INVALID_STATE) goto done;
    const esp_err_t event_result = esp_event_loop_create_default();
    if (event_result != ESP_OK && event_result != ESP_ERR_INVALID_STATE) goto done;
    if (esp_wifi_get_mode(&existing) != ESP_ERR_WIFI_NOT_INIT) goto done;

    transfer->events = xEventGroupCreate();
    if (!transfer->events) goto done;
    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    config.nvs_enable = false;
    if (esp_wifi_init(&config) != ESP_OK) goto done;
    initialized = true;
    const esp_netif_config_t station_config = ESP_NETIF_DEFAULT_WIFI_STA();
    transfer->netif = esp_netif_new(&station_config);
    if (!transfer->netif ||
        esp_netif_attach_wifi_station(transfer->netif) != ESP_OK ||
        esp_wifi_set_default_wifi_sta_handlers() != ESP_OK ||
        esp_event_handler_instance_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, station_event,
                                            transfer, &wifi_handler) != ESP_OK ||
        esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, station_event,
                                            transfer, &ip_handler) != ESP_OK ||
        esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK ||
        esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_STA, &transfer->wifi) != ESP_OK)
        goto done;

    venue_erase(&transfer->wifi, sizeof(transfer->wifi));
    if (atomic_load(&abort_requested) || esp_wifi_start() != ESP_OK) goto done;
    started = true;
    if (esp_wifi_connect() != ESP_OK) goto done;
    const EventBits_t bits = wait_station(transfer, GOT_IP | LOST_WIFI, JOIN_MS);
    if (!atomic_load(&abort_requested) && (bits & (GOT_IP | LOST_WIFI)) == GOT_IP)
        result = run_transfer(transfer);

done:
    if (wifi_handler) esp_event_handler_instance_unregister(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, wifi_handler);
    if (ip_handler) esp_event_handler_instance_unregister(IP_EVENT, IP_EVENT_STA_GOT_IP, ip_handler);
    if (started) {
        esp_wifi_disconnect();
        esp_wifi_stop();
    }
    if (transfer->netif) esp_netif_destroy_default_wifi(transfer->netif);
    if (initialized) esp_wifi_deinit();
    if (transfer->events) vEventGroupDelete(transfer->events);
    const venue_complete_fn completed = transfer->completed;
    void *context = transfer->context;
    venue_erase(transfer, sizeof(*transfer));
    free(transfer);
    atomic_flag_clear(&busy);
    completed(result, context);
    vTaskDelete(NULL);
}

bool venue_link_start(const venue_provision_t *p, const venue_question_t *q,
                      venue_complete_fn completed, void *context) {
#if !defined(CONFIG_MBEDTLS_HAVE_TIME_DATE) || defined(CONFIG_ESP_TLS_INSECURE) || \
    !defined(CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS) || defined(CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE) || \
    CONFIG_LOG_MAXIMUM_LEVEL > 3
    (void)p;
    (void)q;
    (void)completed;
    (void)context;
    (void)worker;
    return false;
#else
    if (!p || !p->opted_in || !q || !completed || !p->ssid || !p->passphrase ||
        !p->port || !venue_host_valid(p->hostname) || !p->ca_pem ||
        strncmp(p->ca_pem, "-----BEGIN CERTIFICATE-----", 27) != 0 ||
        !venue_id_valid(p->device_id) || !venue_token_valid(p->device_token) ||
        !venue_id_valid(q->session_id) || !venue_id_valid(q->question_id) ||
        !venue_wav_valid(q->wav, q->wav_size) || time(NULL) < (time_t)1704067200)
        return false;
    const size_t ssid = strnlen(p->ssid, 33);
    const size_t pass = strnlen(p->passphrase, 64);
    const size_t cert = strnlen(p->ca_pem, VENUE_CA_MAX + 1);
    if (!ssid || ssid > 32 || pass < 8 || pass > 63 || cert > VENUE_CA_MAX ||
        atomic_flag_test_and_set(&busy))
        return false;
    atomic_store(&abort_requested, false);

    transfer_t *transfer = calloc(1, sizeof(*transfer));
    if (transfer) {
        memcpy(transfer->wifi.sta.ssid, p->ssid, ssid);
        memcpy(transfer->wifi.sta.password, p->passphrase, pass);
        transfer->wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
        transfer->wifi.sta.pmf_cfg.capable = true;
        transfer->wifi.sta.sae_pwe_h2e = WPA3_SAE_PWE_BOTH;
        strcpy(transfer->host, p->hostname);
        strcpy(transfer->device, p->device_id);
        snprintf(transfer->auth, sizeof(transfer->auth), "Bearer %s", p->device_token);
        strcpy(transfer->session, q->session_id);
        strcpy(transfer->question_id, q->question_id);
        memcpy(transfer->ca, p->ca_pem, cert + 1);
        transfer->port = p->port;
        transfer->question = *q;
        transfer->question.session_id = transfer->session;
        transfer->question.question_id = transfer->question_id;
        transfer->completed = completed;
        transfer->context = context;
        if (xTaskCreate(worker, "edith-venue", 8192, transfer, 4, NULL) == pdPASS) return true;
        venue_erase(transfer, sizeof(*transfer));
        free(transfer);
    }
    atomic_flag_clear(&busy);
    return false;
#endif
}
