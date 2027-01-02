// EDITH on the Waveshare ESP32-S3-LCD-1.54 (non-touch).
// A long PLUS press or a USB bench command opens a brief BLE discovery window.
// Short power presses toggle the screen. Lifts wake it for a glance.
// Serial 'j' and 't' probe and exercise the microSD test journal (store.c).
#include "card.h"
#include "stage.h"
#include "assignment.h"
#include "update.h"
#include "fleet_wifi.h"
#include "power.h"
#include "rotation.h"
#include "edith_audio.h"
#include "edith_question.h"
#include "radio.h"
#include "store.h"
#include "venue_live.h"
#include "venue_protocol.h"
#include "wake.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/spi_master.h"
#include "esp_app_desc.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

// Waveshare ESP32-S3-LCD-1.54 schematic; LCD pins as used by the B01 bench probe.
#define PIN_BAT_EN   GPIO_NUM_2 // battery latch, active high: held high while running
#define PIN_BUTTON   GPIO_NUM_4 // wake button, active low
#define PIN_MINUS    GPIO_NUM_0 // cancel, active low
#define PIN_POWER    GPIO_NUM_5 // power key, active low: hold 2 s to power down on battery
#define PIN_PA       GPIO_NUM_7 // speaker amplifier, low except during a cue
#define PIN_LCD_CS   GPIO_NUM_21
#define PIN_LCD_SCLK GPIO_NUM_38
#define PIN_LCD_MOSI GPIO_NUM_39
#define PIN_LCD_RST  GPIO_NUM_40
#define PIN_LCD_DC   GPIO_NUM_45
#define PIN_LCD_BL   GPIO_NUM_46 // backlight, active high
#define PIN_I2C_SCL  GPIO_NUM_41
#define PIN_I2C_SDA  GPIO_NUM_42

#define IMU_PERIOD_MS  50    // 20 Hz polling of the 21 Hz low-power output
#define IMU_RETRY_MS   5000u // probe again this often while the sensor is missing
#define DIAG_PERIOD_MS 30000u

static const char *TAG = "edith";
static const char *const reasons[WAKE_REASONS] = {
    "none", "boot", "button", "lift", "serial", "power", "alert"
};

static wake_t wake;
static rotation_t rotation;
static int drawn_angle = -1;
static esp_lcd_panel_handle_t panel;
static SemaphoreHandle_t flushed;
static uint16_t *strip;
static bool lcd_ok, lit, backlight, audio_ok;

static i2c_master_bus_handle_t i2c;
static i2c_master_dev_handle_t imu;
static bool imu_ok;
static uint32_t imu_reads, imu_errors, imu_fails;
static int accel[3];

static uint32_t now_ms(void) {
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static bool on_flushed(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *e, void *ctx) {
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(flushed, &woken);
    return woken == pdTRUE;
}

static esp_err_t lcd_init(void) {
    flushed = xSemaphoreCreateBinary();
    strip = heap_caps_malloc(2 * CARD_W * STRIP_H * sizeof *strip, MALLOC_CAP_DMA);
    if (!flushed || !strip) return ESP_ERR_NO_MEM;
    spi_bus_config_t bus = {
        .sclk_io_num = PIN_LCD_SCLK,
        .mosi_io_num = PIN_LCD_MOSI,
        .miso_io_num = -1,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = CARD_W * STRIP_H * sizeof *strip,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "spi bus");
    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_io_spi_config_t io_config = {
        .cs_gpio_num = PIN_LCD_CS,
        .dc_gpio_num = PIN_LCD_DC,
        .spi_mode = 0,
        .pclk_hz = 40 * 1000 * 1000,
        .trans_queue_depth = 4,
        .on_color_trans_done = on_flushed,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
    };
    ESP_RETURN_ON_ERROR(
        esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &io_config, &io), TAG,
        "panel io");
    esp_lcd_panel_dev_config_t panel_config = {
        .reset_gpio_num = PIN_LCD_RST,
        .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB,
        .bits_per_pixel = 16,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7789(io, &panel_config, &panel), TAG, "st7789");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(panel), TAG, "reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(panel), TAG, "init");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_invert_color(panel, true), TAG, "invert"); // as B01
    return esp_lcd_panel_disp_on_off(panel, true); // backlight is still off
}

static edith_question_view_t view;
static bool discovering, peer_verified;
static meet_view_t meeting;
static const intro_t *introduction;
static const session_t *session_card;
static int battery = -1;
static charge_indicator_t charging;

static bool gauge_tick(uint32_t now) {
    int mv, status;
    power_snapshot(now, &mv, &status);
    charge_indicator_t charge = power_indicator(now);
    int level = charge_percent(charge, card_charge(mv), battery);
    if (level == battery && charge == charging) return false;
    battery = level;
    charging = charge;
    return true;
}
static bool session_started;
static name_card_t name_card;
static unsigned plus_count, minus_count;

static bool timer_visible;
static int timer_seconds;
static bool agenda_connected;
static unsigned stage_value;
static stage_mode_t drawn_stage;
static bool display_required(void) {
    if (timer_visible) return true;
    if (stage.mode != ST_IDLE && stage.mode != ST_READY && stage.mode != ST_WAIT && stage.mode != ST_POST) return true;
    bool live_wait = view.live && view.state == EDITH_QUESTION_ARMED;
    return meeting.state != MEET_IDLE || (view.state != EDITH_QUESTION_IDLE && !live_wait);
}

// Let an empty desk badge show charging without covering a name or an action.
static battery_view_t draw_rows(int y) {
    if (timer_visible) {
        card_timer(strip, y, STRIP_H, podium.mode, timer_seconds, stage.mode != ST_IDLE);
        return BATTERY_CORNER;
    }
    if (stage.mode != ST_IDLE) {
        card_stage(strip, y, STRIP_H, stage.mode, stage_value, stage.live_only, stage.board_only);
        return BATTERY_CORNER;
    }
    if (meeting.state != MEET_IDLE && view.state == EDITH_QUESTION_IDLE) {
        card_meeting(strip, y, STRIP_H, meeting);
        return BATTERY_CORNER;
    }
    card_discovery_t state = peer_verified ? CARD_VERIFIED : discovering ? CARD_DISCOVERY : CARD_IDLE;
    if (session_card && name_card.visible && state == CARD_IDLE && view.state == EDITH_QUESTION_IDLE) {
        card_agenda(strip, y, STRIP_H, session_card, session_started);
        return BATTERY_CORNER;
    }
    if (introduction && name_card.visible && state == CARD_IDLE && view.state == EDITH_QUESTION_IDLE) {
        card_introduction(strip, y, STRIP_H, introduction);
        return BATTERY_CORNER;
    }
    card_compact(strip, y, STRIP_H, view, state, &name_card);
    if (state != CARD_IDLE || view.state != EDITH_QUESTION_IDLE) return BATTERY_CORNER;
    return name_card.visible || view.backed ? BATTERY_HOME : BATTERY_DESK;
}

static bool lcd_draw(void) {
    drawn_angle = -1;
    view.ready = audio_ok && name_card.visible && assignment_voice() != NULL;
    view.agenda = agenda_available(now_ms());
    uint16_t *wire = strip + CARD_W * STRIP_H;
    for (int y = 0; y < CARD_H; y += STRIP_H) {
        battery_view_t screen = draw_rows(y);
        card_battery(strip, y, STRIP_H, battery, charging, screen);
        panel_rect_t a = rotation_pack(rotation.angle, y, strip, wire);
        if (esp_lcd_panel_draw_bitmap(panel, a.x, a.y, a.x + a.width, a.y + a.height, wire) != ESP_OK) {
            ESP_LOGE(TAG, "display transfer failed");
            return false; // nothing queued, so the buffer is free
        }
        if (xSemaphoreTake(flushed, pdMS_TO_TICKS(200)) != pdTRUE) {
            // DMA may still be reading the strip: never touch it again.
            ESP_LOGE(TAG, "display transfer timed out: display disabled");
            lcd_ok = false;
            return false;
        }
    }
    drawn_angle = (int)rotation.angle;
    return true;
}

static bool set_backlight(bool on) {
    if (gpio_set_level(PIN_LCD_BL, on) != ESP_OK) return false;
    backlight = on;
    return true;
}

// A turn redraws a lit card without waking a sleeping panel or extending its timeout.
// The backlight comes on only after a complete draw.
static bool display(bool on) {
    lit = on;
    if (on)
        ESP_LOGI(TAG, "display on (%s)", reasons[wake.reason]);
    else
        ESP_LOGI(TAG, "display off");
    if (!lcd_ok) return false;
    if (on) {
        if (esp_lcd_panel_disp_sleep(panel, false) != ESP_OK) {
            ESP_LOGE(TAG, "panel wake failed: backlight left off");
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(10)); // ST7789 needs 5 ms after sleep out
        if (!lcd_draw()) {
            ESP_LOGE(TAG, "card draw failed: backlight left off");
            return false;
        }
        return set_backlight(true);
    } else {
        set_backlight(false);
        if (esp_lcd_panel_disp_sleep(panel, true) != ESP_OK) ESP_LOGW(TAG, "panel sleep failed");
    }
    return true;
}

static bool redraw_card(void) {
    if (!set_backlight(false)) return false;
    wake_request(&wake, now_ms(), WAKE_SERIAL);
    return display(true);
}

static void sound_result(cue_t cue, bool completed) {
    if (cue == CUE_BENCH) puts(completed ? "I BEEP OK" : "I BEEP ERR");
    else printf("I SOUND %d %s\n", (int)cue, completed ? "OK" : "ERR");
    fflush(stdout);
}

static void name_command(const char *line, uint32_t now) {
    static const char *const replies[] = {
        "I ERR", "I OK BEGIN", "I OK ROW", "I OK SHOW", "I OK CLEAR"
    };
    if (!strncmp(line, "A HEALTH ", 9) && view.state == EDITH_QUESTION_IDLE &&
        edith_question_view().state == EDITH_QUESTION_IDLE && !edith_question_checking()) {
        assignment_health(line + 9, now);
    } else if (radio_active() || discovering || view.state != EDITH_QUESTION_IDLE ||
        edith_question_view().state != EDITH_QUESTION_IDLE || edith_question_checking()) {
        puts(line[0] == 'A' ? "A BUSY" : "I BUSY");
    } else if (line[0] == 'A') {
        assignment_command(line, &name_card, redraw_card);
    } else if (!strcmp(line, "I STATUS")) {
        puts(name_card.visible ? "I ACTIVE" : name_card.lifetime_ms ? "I LOADING" :
             assignment_has_records() ? "I CHECK" : "I EMPTY");
    } else if (!strcmp(line, "I DRAIN") || !strncmp(line, "I CURVE ", 8)) {
        if (update_locked() || !assignment_empty(&name_card)) puts("I BUSY");
        else if (!strcmp(line, "I DRAIN")) {
            if (!power_arm()) puts("I BUSY");
        } else {
            unsigned id;
            if (strlen(line) != 16 || strspn(line+8, "0123456789ABCDEF") != 8 ||
                sscanf(line+8, "%x", &id) != 1 || !id ||
                !store_drain((drain_row_t){.id = id, .kind = 'R'})) puts("I ERR");
        }
    } else if (!strcmp(line, "I BEEP") || !strncmp(line, "I SOUND ", 8)) {
        // Replay just the cue. Never simulate a button, a recording or a meeting.
        cue_t cue = CUE_NONE;
        if (!strcmp(line, "I BEEP")) cue = CUE_BENCH;
        else if (strlen(line) == 9 && line[8] >= '1' && line[8] <= '4') cue = (cue_t)(line[8] - '0');
        if (cue == CUE_NONE) puts("I ERR");
        else if (update_locked() || assignment_has_records() || !assignment_empty(&name_card) ||
                 !edith_audio_cue(i2c, cue, sound_result)) puts("I BUSY");
        else if (cue == CUE_BENCH) wake_request(&wake, now, WAKE_SERIAL);
    } else if (!assignment_allows(line)) {
        puts("I ERR");
    } else {
        name_result_t result = name_receive(&name_card, line, now);
        if (result == NAME_SHOW || result == NAME_CLEAR) {
            // Never acknowledge a handoff with the previous person's pixels still lit.
            if (!redraw_card()) {
                name_clear(&name_card);
                result = NAME_ERROR;
            }
        }
        puts(replies[result]);
    }
    fflush(stdout);
}

// USB A, I, Q and V commands are framed. An ID containing 't', 'b' or 'w' can never
// dispatch a storage write, start discovery, or simulate a button press.
static void usb_input(int c, uint32_t now) {
    static char line[288];
    static size_t used;
    static uint32_t last_byte;
    if (c == EOF) {
        // Forget a partial credential frame after an unplug. Ignore any tail
        // until a newline so it cannot become a standalone bench command.
        if (used && used < sizeof line && now - last_byte >= 3000) {
            venue_erase(line, sizeof line);
            used = sizeof line;
        }
        return;
    }
    if (used || c == 'A' || c == 'I' || c == 'Q' || c == 'V') {
        last_byte = now;
        if (c == '\r' || c == '\n') {
            if (used < sizeof line && (line[0] == 'I' || line[0] == 'A' || !radio_active())) {
                line[used] = 0;
                if (line[0] == 'I' || line[0] == 'A') name_command(line, now);
                else if (!update_locked() && !edith_question_view().wireless) {
                    fleet_pause();
                    if (line[0] == 'V') venue_live_usb_line(line, used, stdout);
                    else edith_question_usb_line(line);
                }
            }
            venue_erase(line, sizeof line);
            used = 0;
        } else if (used < sizeof line) {
            if (c < 32 || c > 126 || used == sizeof line - 1) {
                venue_erase(line, sizeof line);
                used = sizeof line;
            } else line[used++] = (char)c;
        }
        return;
    }
    if (c == 'k') {
        ESP_LOGI(TAG, "keys plus %u minus %u down %d %d state %d", plus_count, minus_count,
                 gpio_get_level(PIN_BUTTON) == 0, gpio_get_level(PIN_MINUS) == 0,
                 (int)edith_question_view().state);
    }
    if (c == 'o') {
        // Report only motion and display state. Never force a wake or read the mic.
        printf("O %d %d %d %d %d %d %d %u\n", imu_ok, accel[0], accel[1], accel[2],
               (int)rotation.angle, drawn_angle, backlight,
               (unsigned)wake.count[WAKE_LIFT]);
        fflush(stdout);
    }
    if (c == 'p') power_report();
    if (c == 'i') power_interval();
    if (c == 'w') wake_request(&wake, now, WAKE_SERIAL);
    if (update_locked()) return;
    if (c == 'b' && edith_question_view().state == EDITH_QUESTION_IDLE && !edith_question_checking()) radio_find(now, false);
    if ((c == 'j' || c == 't') && !store_request(c)) ESP_LOGW(TAG, "storage busy");
}

static esp_err_t imu_write(uint8_t reg, uint8_t value) {
    uint8_t b[2] = {reg, value};
    return i2c_master_transmit(imu, b, sizeof b, 50);
}

static esp_err_t imu_read(uint8_t reg, uint8_t *b, size_t n) {
    return i2c_master_transmit_receive(imu, &reg, 1, b, n, 50);
}

// Finds the QMI8658 at 0x6B or 0x6A, checks WHO_AM_I and starts the accelerometer only.
static bool imu_start(void) {
    static const uint8_t addrs[] = {0x6b, 0x6a};
    if (!i2c) return false;
    if (imu) i2c_master_bus_rm_device(imu);
    imu = NULL;
    for (int i = 0; i < 2; i++) {
        if (i2c_master_probe(i2c, addrs[i], 50) != ESP_OK) continue;
        i2c_device_config_t dev = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = addrs[i],
            .scl_speed_hz = 100000,
        };
        if (i2c_master_bus_add_device(i2c, &dev, &imu) != ESP_OK) continue;
        uint8_t id = 0, rev = 0;
        if (imu_read(0x00, &id, 1) == ESP_OK && id == 0x05 && imu_read(0x01, &rev, 1) == ESP_OK &&
            imu_write(0x60, 0xb0) == ESP_OK) { // soft reset
            vTaskDelay(pdMS_TO_TICKS(50));
            // CTRL1 auto-increment; CTRL2 0x2D: +-8 g (4096 counts/g), low-power 21 Hz (ODR 1101,
            // QMI8658C sheet p27, needs the gyro off); CTRL7 accelerometer on, gyro off.
            uint8_t ctrl2 = 0;
            if (imu_write(0x02, 0x40) == ESP_OK && imu_write(0x08, 0x00) == ESP_OK &&
                imu_write(0x03, 0x2d) == ESP_OK && imu_write(0x08, 0x01) == ESP_OK &&
                imu_read(0x03, &ctrl2, 1) == ESP_OK && ctrl2 == 0x2d) {
                ESP_LOGI(TAG, "imu QMI8658 at 0x%02x, revision 0x%02x, accelerometer 21 Hz",
                         addrs[i], rev);
                imu_fails = 0;
                return true;
            }
            ESP_LOGW(TAG, "imu at 0x%02x: setup failed, CTRL2 reads 0x%02x", addrs[i], ctrl2);
        }
        ESP_LOGW(TAG, "imu at 0x%02x: id 0x%02x, not usable", addrs[i], id);
        i2c_master_bus_rm_device(imu);
        imu = NULL;
    }
    ESP_LOGW(TAG, "imu not found: button and serial wake only");
    return false;
}

static void imu_poll(uint32_t now) {
    uint8_t b[6];
    if (imu_read(0x35, b, sizeof b) != ESP_OK) {
        rotation_interrupted(&rotation);
        imu_errors++;
        if (++imu_fails >= 10) {
            imu_ok = false;
            ESP_LOGW(TAG, "imu lost after %u read errors in a row", (unsigned)imu_fails);
        }
        return;
    }
    imu_fails = 0;
    imu_reads++;
    for (int i = 0; i < 3; i++)
        accel[i] = (int16_t)(b[2 * i] | b[2 * i + 1] << 8) * 1000 / 4096;
    rotation_sample(&rotation, now, accel[0], accel[1], accel[2]);
    wake_accel(&wake, now, accel[0], accel[1], accel[2]);
}

// Releasing the latch cuts battery power. On USB power the badge keeps running.
static void power_off(void) {
    ESP_LOGW(TAG, "power key held: powering down");
    wake_sleep(&wake);
    if (lit) display(false);
    gpio_set_level(PIN_BAT_EN, 0);
    vTaskDelay(pdMS_TO_TICKS(1000));
    gpio_set_level(PIN_BAT_EN, 1);
    ESP_LOGW(TAG, "still powered, probably by USB: battery latch held again");
}

void app_main(void) {
    gpio_set_level(PIN_BAT_EN, 1); // set before enabling the output, so it never glitches low
    gpio_set_level(PIN_PA, 0);
    gpio_set_level(PIN_LCD_BL, 0);
    gpio_config_t out = {
        .pin_bit_mask = BIT64(PIN_BAT_EN) | BIT64(PIN_PA) | BIT64(PIN_LCD_BL),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&out);
    gpio_config_t in = {
        .pin_bit_mask = BIT64(PIN_BUTTON) | BIT64(PIN_POWER) | BIT64(PIN_MINUS),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&in);

    const esp_app_desc_t *app = esp_app_get_description();
    ESP_LOGI(TAG, "EDITH %s (%s %s, IDF %s), reset reason %d", app->version, app->date,
             app->time, app->idf_ver, (int)esp_reset_reason());
    ESP_LOGI(TAG, "Bluetooth on demand only. Microphone off");

    assignment_init();
    power_init();
    lcd_ok = lcd_init() == ESP_OK;
    if (!lcd_ok) ESP_LOGE(TAG, "display init failed");
    i2c_master_bus_config_t bus = {
        .i2c_port = -1,
        .sda_io_num = PIN_I2C_SDA,
        .scl_io_num = PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    if (i2c_new_master_bus(&bus, &i2c) != ESP_OK) {
        i2c = NULL;
        ESP_LOGE(TAG, "i2c init failed");
    }
    imu_ok = imu_start();
    store_start(); // no mount at boot
    bool venue_ok = venue_live_init();
    if (!venue_ok) ESP_LOGW(TAG, "Wi-Fi handoff unavailable");
    size_t psram = heap_caps_get_total_size(MALLOC_CAP_SPIRAM);
    ESP_LOGI(TAG, "PSRAM %u bytes", (unsigned)psram);
    audio_ok = psram >= 640044 && lcd_ok && edith_question_init(i2c, stdout) == ESP_OK;
    if (!audio_ok)
        ESP_LOGW(TAG, "Q&A unavailable, identity and discovery remain enabled");
    update_init(audio_ok && venue_ok && imu_ok && power_scaling());
#ifdef EDITH_ENROLLED
    if (audio_ok && !update_locked()) fleet_resume_pending();
#endif
    // Driverless USB Serial/JTAG reads never wait: in the default blocking mode, read() fetches one
    // byte from the FIFO or returns at once. O_NONBLOCK would skip that fetch and read nothing.
    fcntl(STDIN_FILENO, F_SETFL, 0);

    uint32_t now = now_ms(), last_imu = now, last_retry = now, last_diag = now;
    button_t button, minus_button;
    power_key_t power = {0};
    taps_t taps = {0};
    button_init(&button, now, gpio_get_level(PIN_BUTTON) == 0);
    button_init(&minus_button, now, gpio_get_level(PIN_MINUS) == 0);
    button_init(&power.key, now, gpio_get_level(PIN_POWER) == 0); // still held from power-on
    wake_init(&wake, now);
    if (esp_reset_reason() == ESP_RST_POWERON && !update_locked())
        edith_audio_cue(i2c, CUE_START, NULL);
    bool meeting_shown = false, released = false;
    for (;;) {
        now = now_ms();
        assignment_tick(&name_card);
        if (name_expire(&name_card, now) && lit && !discovering && view.state == EDITH_QUESTION_IDLE) {
            set_backlight(false);
            display(true);
        }
        bool plus = gpio_get_level(PIN_BUTTON) == 0;
        bool minus = gpio_get_level(PIN_MINUS) == 0;
        if (!update_locked()) edith_question_buttons(plus, minus);
        static bool agenda_press;
        bool was_down = button.down;
        int action = button_feed(&button, now, plus);
        if (action == BUTTON_PRESS) {
            ++plus_count;
            wake_request(&wake, now, WAKE_BUTTON);
        }
        int minus_action = button_feed(&minus_button, now, minus);
        if (minus_action == BUTTON_PRESS) {
            ++minus_count;
            if (stage.mode != ST_IDLE) wake_request(&wake, now, WAKE_BUTTON);
        }
        if (timer_visible && !stage.event[0]) {
            const char *cmd = podium_button(&podium, !plus && !minus && !button.down && !minus_button.down,
                action == BUTTON_PRESS && !minus, minus_action == BUTTON_PRESS && !plus, stage.mode != ST_IDLE);
            if (cmd) snprintf(stage.event, sizeof stage.event, "%s %u", cmd, (unsigned)podium.version);
        } else if (stage.mode != ST_IDLE && !timer_visible) {
            stage_step(&stage, (uint64_t)esp_timer_get_time()/1000,
                !plus && !minus && !button.down && !minus_button.down,
                action == BUTTON_PRESS && !minus, minus_action == BUTTON_PRESS && !plus);
        }
        bool identity = !timer_visible && view.state == EDITH_QUESTION_IDLE && stage.mode == ST_IDLE;
        bool prompt_ready = view.wireless &&
            (view.state == EDITH_QUESTION_ARMED || view.state == EDITH_QUESTION_WEAK ||
             view.state == EDITH_QUESTION_CANCELLED || view.state == EDITH_QUESTION_ERROR);
        bool available = (identity || prompt_ready) && name_card.visible && lcd_ok &&
            !minus && !minus_button.down && !power.key.down && !update_locked() && (!radio_active() || radio_background()) &&
            !discovering && !introduction && meeting.state == MEET_IDLE && !edith_question_checking();
        if (!available || !identity) agenda_press = false;
        else if (action == BUTTON_PRESS) agenda_press = true;
        int tap = button_taps(&taps, &button, action, now, available, view.generation, name_card.started_ms);
        if (tap == TAP_SINGLE && prompt_ready) edith_question_single_tap(view.generation);
        if (action == BUTTON_LONG && !session_card && !timer_visible && stage.mode == ST_IDLE && !update_locked() && view.state == EDITH_QUESTION_IDLE &&
            !edith_question_checking()) radio_find(now, memory.ready);
        uint32_t previous_power_wakes = wake.count[WAKE_POWER];
        if (wake_power_key(&wake, &power, now, gpio_get_level(PIN_POWER) == 0,
                           backlight, display_required())) power_off();
        unsigned char c;
        usb_input(EOF, now);
        for (int n = 0; n < 96 && read(STDIN_FILENO, &c, 1) == 1; n++) { // bounded per loop pass
            usb_input(c, now);
        }
        // A held discovery key or a press before the prompt was drawn cannot consent.
        if (meeting_shown && !plus && !minus && !button.down && !minus_button.down) released = true;
        bool accept = stage.mode == ST_IDLE && !timer_visible && released && action == BUTTON_PRESS && !minus;
        bool decline = stage.mode == ST_IDLE && !timer_visible && released && minus_action == BUTTON_PRESS;
        radio_tick(now, accept, decline);
        bool charged_now = power_tick(now, lit);
        bool battery_changed = gauge_tick(now);
        uint32_t previous_lifts = wake.count[WAKE_LIFT];
        turn_t previous_angle = rotation.angle;
        if (now - last_imu >= IMU_PERIOD_MS) {
            last_imu = now;
            if (imu_ok) {
                imu_poll(now);
            } else if (now - last_retry >= IMU_RETRY_MS) {
                last_retry = now;
                imu_ok = imu_start();
            }
        }
        wake_update(&wake, now);
        edith_question_view_t next = edith_question_view();
        bool show_intro = !timer_visible && stage.mode == ST_IDLE && next.state == EDITH_QUESTION_IDLE && !edith_question_checking() &&
                          (!radio_active() || radio_background()) && !update_locked();
        bool lifted = previous_lifts != wake.count[WAKE_LIFT];
        bool next_press = agenda_press && was_down && !button.down && !button.long_sent;
        bool browsing = !lifted && show_intro && session_card != NULL && name_card.visible && lit;
        bool browse_intro = !browsing && show_intro && minus_action == BUTTON_PRESS && !plus;
        if (assignment_suggest(&name_card, now, show_intro && !browsing && !browse_intro &&
                !lifted && !next_press && radio_background()))
            wake_request(&wake, now, WAKE_ALERT);
        const intro_t *new_intro = assignment_introduction(&name_card, now, browse_intro,
                                                            !show_intro || (!browse_intro && !wake.on));
        if (browse_intro && new_intro) wake_request(&wake, now, WAKE_BUTTON);
        bool alert;
        const session_t *next_card = agenda_view(now, show_intro && name_card.visible && !new_intro,
                                                 lifted || (!browsing && next_press), &alert);
        if (!browsing && next_card && next_press) agenda_scroll(now, 0);
        if (browsing && next_card && (next_press || (minus_action == BUTTON_PRESS && !plus))) {
            next_card = agenda_scroll(now, next_press ? 1 : -1);
            alert = true;
        }
        if (alert && !lifted) {
            wake_request(&wake, now, WAKE_ALERT);
            if (browsing || next_press) wake.until = now + 15000;
        }
        uint32_t elapsed = now - name_card.started_ms;
        uint32_t remaining = lcd_ok && name_card.visible && elapsed < name_card.lifetime_ms ?
                             name_card.lifetime_ms - elapsed : 0;
        meet_view_t current_meeting = radio_meeting();
        bool linked = current_meeting.state == MEET_LINKED;
        bool saved = current_meeting.state == MEET_SAVED;
        bool near = (linked || saved) && current_meeting.durable && memory.ready &&
                    stage.mode == ST_IDLE && !timer_visible && remaining && radio_near(now);
        if (!radio_active()) memory.paired = false;
        else if (!memory.ready) memory.paired = true; // never resume on reconnect
        memory_step(&memory, (uint64_t)esp_timer_get_time()/1000, near && linked, near && saved,
                    decline, assignment_partner(), assignment_encounter());
        radio_hold(now, memory.key != 0);
        fleet_tick(now, (radio_active() && !radio_coexist()) || (next.state != EDITH_QUESTION_IDLE && !next.wireless) ||
                   edith_question_checking(), remaining);
        // A wireless offer can change the view. Draw it before accepting a press.
        next = edith_question_view();
        if (update_locked()) update_tick(lcd_ok && imu_ok && !name_card.visible &&
                                         !assignment_has_records() && !radio_active() &&
                                         next.state == EDITH_QUESTION_IDLE);
        bool verified = radio_verified();
        meet_view_t prompt = radio_meeting();
        prompt.memory = memory.key != 0;
        bool transition = meeting.state != prompt.state || meeting.memory != prompt.memory;
        if (transition) {
            meeting_shown = released = false;
            ESP_LOGI(TAG, "meeting state %d", (int)prompt.state);
        }
        bool started = next_card && agenda_started(next_card, now);
        bool notice = podium_alert(&podium, now);
        bool on_stage = podium_active(&podium, now, stage.mode != ST_IDLE) && !stage_mic(&stage) && !memory.key;
        int seconds = on_stage ? podium_seconds(&podium, now) : 0;
        bool redraw_timer = timer_visible != on_stage || timer_seconds != seconds ||
                            notice || agenda_connected != agenda_online();
        if (on_stage && (notice || !timer_visible)) wake_request(&wake, now, WAKE_ALERT);
        timer_visible = on_stage;
        timer_seconds = seconds;
        agenda_connected = agenda_online();
        uint64_t stamp = (uint64_t)esp_timer_get_time()/1000;
        unsigned value = (stage.mode == ST_WAIT || stage.mode == ST_POST) ? stage.place :
            stage.until > stamp ? (unsigned)((stage.until - stamp + 999) / 1000) : 0;
        bool stage_changed = drawn_stage != stage.mode;
        bool next_in_line = stage.mode == ST_WAIT && value == 1 && stage_value != 1;
        if ((stage_changed || next_in_line) && stage.mode != ST_IDLE) {
            wake_request(&wake, now, WAKE_ALERT);
            if (stage.mode == ST_READY && drawn_stage == ST_IDLE && audio_ok)
                edith_audio_cue(i2c, CUE_QUESTION, NULL);
        }
        bool changed = (battery_changed && lit) || redraw_timer || stage_changed || value != stage_value || previous_angle != rotation.angle ||
            next_card != session_card || started != session_started || alert ||
            next.generation != view.generation || next.backed != view.backed ||
            discovering != (radio_active() && !radio_background()) ||
            verified != peer_verified || transition || meeting.seconds != prompt.seconds ||
            introduction != new_intro ||
            (next.state == EDITH_QUESTION_RECORDING && next.seconds_left != view.seconds_left);
        drawn_stage = stage.mode;
        stage_value = value;
        if (next.generation != view.generation)
            ESP_LOGI(TAG, "question state %d", (int)next.state);
        if (next.live && next.state == EDITH_QUESTION_ARMED && !view.live)
            wake_request(&wake, now, WAKE_ALERT);
        cue_t cue = cue_transition(view, next, meeting.state, prompt.state);
        if (charged_now && cue == CUE_NONE && !update_locked() && !on_stage &&
            stage.mode == ST_IDLE && prompt.state == MEET_IDLE && !memory.key &&
            !new_intro && !next_card && !radio_active() &&
            next.state == EDITH_QUESTION_IDLE && !edith_question_checking()) {
            wake_request(&wake, now, WAKE_ALERT);
            if (audio_ok) cue = CUE_CHARGED;
        }
        if (cue != CUE_NONE && !update_locked()) edith_audio_cue(i2c, cue, NULL);
        view = next;
        if (verified && !peer_verified) wake_request(&wake, now, WAKE_ALERT);
        peer_verified = verified;
        meeting = prompt;
        discovering = radio_active() && !radio_background();
        introduction = new_intro;
        session_card = next_card;
        session_started = started;
        bool should_light = wake.on || display_required();
        bool drew = false;
        // A fresh power press also retries a failed wake with the backlight still off.
        bool retry = !backlight && lcd_ok && wake.count[WAKE_POWER] != previous_power_wakes;
        if (should_light != lit || retry) drew = display(should_light) && should_light;
        else if (lit && changed && lcd_ok) {
            drew = lcd_draw() && set_backlight(true);
        }
        if (meeting.state != MEET_IDLE && (changed || !meeting_shown)) {
            meeting_shown = drew && view.state == EDITH_QUESTION_IDLE && !timer_visible && stage.mode == ST_IDLE;
            if (!meeting_shown) released = false;
            else if (transition) ESP_LOGI(TAG, "meeting prompt drawn %d", (int)meeting.state);
        }
        podium.shown = timer_visible && lcd_ok && backlight && lit && (!changed || drew);
        if (!podium.shown) podium.released = false;
        bool visible = audio_ok && lcd_ok && backlight && lit && (!changed || drew);
        if (memory.key)
            memory_drawn(&memory, stamp, visible && meeting_shown && !timer_visible && stage.mode == ST_IDLE);
        stage_drawn(i2c, visible);
        if (view.wireless)
            edith_question_prompt(view.generation, lit && backlight && lcd_ok && (!changed || drew));
        if (view.state == EDITH_QUESTION_SHOW_RECORDING && drew)
            edith_question_visible(view.generation);
        if (now - last_diag >= DIAG_PERIOD_MS) {
            last_diag = now;
            ESP_LOGI(TAG,
                     "diag up %us display %s wakes button %u lift %u serial %u imu %s reads %u "
                     "errors %u accel %d %d %d mg heap %u",
                     (unsigned)(esp_timer_get_time() / 1000000), lit ? "on" : "off",
                     (unsigned)wake.count[WAKE_BUTTON], (unsigned)wake.count[WAKE_LIFT],
                     (unsigned)wake.count[WAKE_SERIAL], imu_ok ? "ok" : "missing",
                     (unsigned)imu_reads, (unsigned)imu_errors, accel[0], accel[1], accel[2],
                     (unsigned)esp_get_free_heap_size());
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
