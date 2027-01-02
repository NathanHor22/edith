// microSD over SDMMC 4-bit and FATFS. Never format a card on mount failure.
#include "store.h"
#include "journal.h"
#include "driver/sdmmc_host.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "sdmmc_cmd.h"
#include <errno.h>
#include <string.h>
#include <stdio.h>
#include <sys/stat.h>

// Waveshare ESP32-S3-LCD-1.54 docs and demo: SD_MMC.setPins(16, 15, 17, 18, 13, 14).
#define PIN_SD_CLK GPIO_NUM_16
#define PIN_SD_CMD GPIO_NUM_15
#define PIN_SD_D0  GPIO_NUM_17
#define PIN_SD_D1  GPIO_NUM_18
#define PIN_SD_D2  GPIO_NUM_13
#define PIN_SD_D3  GPIO_NUM_14

#define MOUNT "/sd"
#define STORE MOUNT "/EDITH003"

static const char *TAG = "store";
static QueueHandle_t commands;
static SemaphoreHandle_t card_lock;
static journal_t journal;
static j_files_t files;

// Fixed IDs, so a second 't' finds the receipt already stored. Synthetic text only.
static void synthetic(j_record_t *r) {
    memset(r, 0, sizeof *r);
    r->type = J_RECEIPT;
    memcpy(r->op, "B03-TEST-OP-0001", J_ID_LEN);
    memcpy(r->event, "B03-TEST-EVENT01", J_ID_LEN);
    memcpy(r->assignment, "B03-TEST-ASSIGN1", J_ID_LEN);
    memcpy(r->subject, "B03-TEST-SUBJECT", J_ID_LEN);
    static const char evidence[] = "synthetic receipt for boot verification";
    r->len = sizeof evidence - 1;
    memcpy(r->payload, evidence, r->len);
}

static j_result_t replay(const char *cmd) {
    int64_t t0 = esp_timer_get_time();
    j_result_t r = journal_open(&journal, &files.io, J_DEFAULT_LIMIT);
    unsigned ms = (unsigned)((esp_timer_get_time() - t0) / 1000);
    const char *health = r == J_DAMAGED ? "DAMAGED, read-only"
                         : r != J_OK    ? "UNREADABLE"
                         : journal.torn ? "ok, torn tail ignored"
                                        : "ok";
    ESP_LOGI(TAG, "%s: EDITH003 %s, generation %u, %u records, %u pending, replay %u ms", cmd,
             health, (unsigned)journal.gen, journal.count, journal_pending(&journal), ms);
    return r;
}

static void test_receipt(void) {
    j_record_t want, got;
    synthetic(&want);
    j_result_t r = journal_append(&journal, &want);
    ESP_LOGI(TAG, "t: append %s, %u bytes written, %u syncs", journal_result_name(r),
             (unsigned)journal.bytes_written, (unsigned)journal.syncs);
    if (r != J_OK && r != J_DUPLICATE) return;
    if (replay("t") != J_OK) return;
    int i = journal_find(&journal, want.op);
    bool same = i >= 0 && journal_read(&journal, (unsigned)i, &got) == J_OK &&
                got.type == want.type && got.len == want.len &&
                !memcmp(got.op, want.op, J_ID_LEN) &&
                !memcmp(got.event, want.event, J_ID_LEN) &&
                !memcmp(got.assignment, want.assignment, J_ID_LEN) &&
                !memcmp(got.subject, want.subject, J_ID_LEN) &&
                !memcmp(got.payload, want.payload, want.len);
    if (same)
        ESP_LOGI(TAG, "t: synthetic receipt replayed from the card and verified");
    else
        ESP_LOGE(TAG, "t: synthetic receipt MISSING or different after replay");
}

static bool mounted(char cmd, bool (*action)(void *), void *context) {
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
    slot.width = 4;
    slot.clk = PIN_SD_CLK, slot.cmd = PIN_SD_CMD;
    slot.d0 = PIN_SD_D0, slot.d1 = PIN_SD_D1, slot.d2 = PIN_SD_D2, slot.d3 = PIN_SD_D3;
    slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;
    const esp_vfs_fat_mount_config_t mount = {
        .format_if_mount_failed = false, // never: a card that does not mount is left as it is
        .max_files = 2,
    };
    sdmmc_card_t *card = NULL;
    esp_err_t err = esp_vfs_fat_sdmmc_mount(MOUNT, &host, &slot, &mount, &card);
    if (err == ESP_FAIL) {
        ESP_LOGW(TAG, "%c: card DAMAGED or not FAT: no filesystem mounted, card left untouched",
                 cmd);
        return false;
    }
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "%c: NO CARD or no response (%s)", cmd, esp_err_to_name(err));
        return false;
    }
    ESP_LOGI(TAG, "%c: card %s, %u MB", cmd, card->cid.name,
             (unsigned)((uint64_t)card->csd.capacity * card->csd.sector_size >> 20));

    bool ok = action(context);
    if (esp_vfs_fat_sdcard_unmount(MOUNT, card) != ESP_OK) {
        ESP_LOGW(TAG, "unmount failed");
        return false;
    }
    return ok;
}

bool store_card(char cmd, bool (*action)(void *), void *context) {
    if (!card_lock || !xSemaphoreTake(card_lock, pdMS_TO_TICKS(1000))) return false;
    bool ok = mounted(cmd, action, context);
    xSemaphoreGive(card_lock);
    return ok;
}

static bool diagnostic(void *arg) {
    char cmd = *(char *)arg;
    struct stat st;
    errno = 0;
    bool exists = stat(STORE, &st) == 0;
    if (!exists && errno != ENOENT) {
        ESP_LOGW(TAG, "%c: card read error (errno %d): nothing written", cmd, errno);
    } else if (exists && !S_ISDIR(st.st_mode)) {
        ESP_LOGW(TAG, "%c: EDITH003 on the card is not a folder: left untouched", cmd);
    } else if (!exists && cmd == 'j') {
        ESP_LOGI(TAG, "j: no EDITH003 test store on the card ('t' creates it)");
    } else if (!exists && mkdir(STORE, 0775) != 0) {
        ESP_LOGW(TAG, "t: could not create EDITH003 (errno %d)", errno);
    } else {
        journal_files(&files, STORE);
        if (replay(cmd == 't' ? "t" : "j") == J_OK && cmd == 't')
            test_receipt();
        else if (cmd == 't')
            ESP_LOGW(TAG, "t: store not writable: nothing written");
    }
    return true;
}

static bool drain_io(void *context) {
    return drain_file(MOUNT, context);
}

static void store_task(void *arg) {
    drain_row_t row;
    uint32_t recording = 0;
    (void)arg;
    for (;;) {
        if (xQueueReceive(commands, &row, portMAX_DELAY) != pdTRUE) continue;
        if (!row.id) {
            store_card(row.kind, diagnostic, &row.kind);
            continue;
        }
        // Never append to a file if exclusive creation failed, including
        // across a reboot, card failure or a run ID collision.
        if (row.kind != 'R' && row.kind != 'A' && recording != row.id) continue;
        bool ok = store_card('d', drain_io, &row);
        if (row.kind == 'A') recording = ok ? row.id : 0;
        else if (row.kind != 'R' && row.kind != 'S') recording = 0;
        if (row.kind == 'A' || row.kind == 'R') {
            printf("D %08X %s\n", (unsigned)row.id,
                   !ok ? "ERROR" : row.kind == 'A' ? "ARMED" : "END");
            fflush(stdout);
        } else if (!ok) ESP_LOGW(TAG, "battery checkpoint missed");
    }
}

void store_start(void) {
    card_lock = xSemaphoreCreateMutex();
    commands = xQueueCreate(1, sizeof(drain_row_t));
    if (!card_lock || !commands || xTaskCreate(store_task, "store", 6144, NULL, 1, NULL) != pdPASS) {
        commands = NULL;
        ESP_LOGE(TAG, "store task not started: j and t unavailable");
    }
}

bool store_request(char command) {
    return store_drain((drain_row_t){.kind = command});
}

bool store_drain(drain_row_t row) {
    return commands && xQueueSend(commands, &row, 0) == pdTRUE;
}
