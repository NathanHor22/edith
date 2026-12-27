#include "card.h"
#include "touch.h"

#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// LCDWiki ES3C28P schematic. LCD reset shares the ESP32-S3 reset line.
#define LCD_CS GPIO_NUM_10
#define LCD_MOSI GPIO_NUM_11
#define LCD_SCK GPIO_NUM_12
#define LCD_DC GPIO_NUM_46
#define LCD_BL GPIO_NUM_45
#define CTP_SCL GPIO_NUM_15
#define CTP_SDA GPIO_NUM_16
#define CTP_RST GPIO_NUM_18
#define AMP_EN GPIO_NUM_1 // Active low on the ES3C28P.

enum { STRIP_ROWS = 16, POLL_MS = 10 };
_Static_assert(CARD_W == TOUCH_W, "card width must match panel");
_Static_assert(TOUCH_H % STRIP_ROWS == 0, "strip must divide panel height");

static const char *TAG = "edith-touch";
static spi_device_handle_t lcd;
static i2c_master_dev_handle_t ctp;
static uint16_t *pixels;

static uint32_t now_ms(void) {
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static esp_err_t lcd_transfer(bool data, const void *bytes, size_t size) {
    gpio_set_level(LCD_DC, data);
    spi_transaction_t transaction = {
        .length = size * 8,
        .tx_buffer = bytes,
    };
    return spi_device_polling_transmit(lcd, &transaction);
}

static esp_err_t lcd_command(uint8_t command, const uint8_t *data, size_t size) {
    esp_err_t err = lcd_transfer(false, &command, sizeof(command));
    if (err == ESP_OK && size > 0) err = lcd_transfer(true, data, size);
    return err;
}

static esp_err_t lcd_init(void) {
    const spi_bus_config_t bus = {
        .sclk_io_num = LCD_SCK,
        .mosi_io_num = LCD_MOSI,
        .miso_io_num = -1,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .data4_io_num = -1,
        .data5_io_num = -1,
        .data6_io_num = -1,
        .data7_io_num = -1,
        .max_transfer_sz = TOUCH_W * STRIP_ROWS * sizeof(*pixels),
    };
    const spi_device_interface_config_t device = {
        .mode = 0,
        .clock_speed_hz = 20 * 1000 * 1000,
        .spics_io_num = LCD_CS,
        .queue_size = 1,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "SPI bus");
    ESP_RETURN_ON_ERROR(spi_bus_add_device(SPI2_HOST, &device, &lcd), TAG, "LCD device");
    pixels = heap_caps_malloc(TOUCH_W * STRIP_ROWS * sizeof(*pixels), MALLOC_CAP_DMA);
    if (!pixels) return ESP_ERR_NO_MEM;

    ESP_RETURN_ON_ERROR(lcd_command(0x01, NULL, 0), TAG, "LCD software reset");
    vTaskDelay(pdMS_TO_TICKS(150));

    // Board-specific ILI9341V register values from LCDWiki's ES3C28P panel setup.
    const struct {
        uint8_t command, size;
        uint8_t data[15];
    } init[] = {
        {0xcf, 3, {0x00, 0xc1, 0x30}},
        {0xed, 4, {0x64, 0x03, 0x12, 0x81}},
        {0xe8, 3, {0x85, 0x00, 0x78}},
        {0xcb, 5, {0x39, 0x2c, 0x00, 0x34, 0x02}},
        {0xf7, 1, {0x20}},
        {0xea, 2, {0x00, 0x00}},
        {0xc0, 1, {0x13}},
        {0xc1, 1, {0x13}},
        {0xc5, 2, {0x22, 0x35}},
        {0xc7, 1, {0xbd}},
        {0x21, 0, {0}},        // Inversion on
        {0x36, 1, {0x08}},     // Portrait, BGR
        {0xb6, 2, {0x0a, 0xa2}},
        {0x3a, 1, {0x55}},     // RGB565
        {0xf6, 2, {0x01, 0x30}},
        {0xb1, 2, {0x00, 0x1b}},
        {0xf2, 1, {0x00}},
        {0x26, 1, {0x01}},
        {0xe0, 15, {0x0f, 0x35, 0x31, 0x0b, 0x0e, 0x06, 0x49, 0xa7,
                    0x33, 0x07, 0x0f, 0x03, 0x0c, 0x0a, 0x00}},
        {0xe1, 15, {0x00, 0x0a, 0x0f, 0x04, 0x11, 0x08, 0x36, 0x58,
                    0x4d, 0x07, 0x10, 0x0c, 0x32, 0x34, 0x0f}},
    };
    for (size_t i = 0; i < sizeof(init) / sizeof(init[0]); i++) {
        ESP_RETURN_ON_ERROR(lcd_command(init[i].command, init[i].data, init[i].size),
                            TAG, "LCD register 0x%02x", (unsigned)init[i].command);
    }
    return ESP_OK;
}

static esp_err_t lcd_draw(void) {
    const uint8_t columns[] = {0, 0, 0, TOUCH_W - 1};
    ESP_RETURN_ON_ERROR(lcd_command(0x2a, columns, sizeof(columns)), TAG, "LCD columns");
    for (int top = 0; top < TOUCH_H; top += STRIP_ROWS) {
        const int bottom = top + STRIP_ROWS - 1;
        const uint8_t rows[] = {top >> 8, top & 0xff, bottom >> 8, bottom & 0xff};
        card_render(pixels, top - (TOUCH_H - CARD_H) / 2, STRIP_ROWS);
        for (size_t i = 0; i < TOUCH_W * STRIP_ROWS; i++) {
            pixels[i] = (uint16_t)(pixels[i] << 8 | pixels[i] >> 8);
        }
        ESP_RETURN_ON_ERROR(lcd_command(0x2b, rows, sizeof(rows)), TAG, "LCD rows");
        ESP_RETURN_ON_ERROR(lcd_command(0x2c, (const uint8_t *)pixels,
                                       TOUCH_W * STRIP_ROWS * sizeof(*pixels)), TAG, "LCD pixels");
    }
    return ESP_OK;
}

static esp_err_t show_card(void) {
    ESP_RETURN_ON_ERROR(lcd_command(0x11, NULL, 0), TAG, "LCD sleep out");
    vTaskDelay(pdMS_TO_TICKS(120));
    ESP_RETURN_ON_ERROR(lcd_draw(), TAG, "LCD draw");
    ESP_RETURN_ON_ERROR(lcd_command(0x29, NULL, 0), TAG, "LCD display on");
    return gpio_set_level(LCD_BL, 1);
}

static esp_err_t sleep_panel(void) {
    gpio_set_level(LCD_BL, 0);
    const esp_err_t display_err = lcd_command(0x28, NULL, 0);
    const esp_err_t sleep_err = lcd_command(0x10, NULL, 0);
    return sleep_err == ESP_OK ? display_err : sleep_err;
}

static esp_err_t touch_init(void) {
    const i2c_master_bus_config_t bus_config = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = CTP_SDA,
        .scl_io_num = CTP_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
    };
    const i2c_device_config_t touch_config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = 0x38,
        .scl_speed_hz = 100000,
    };
    vTaskDelay(pdMS_TO_TICKS(10)); // CTP_RST is already low.
    gpio_set_level(CTP_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(300));

    i2c_master_bus_handle_t bus;
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&bus_config, &bus), TAG, "I2C bus");
    ESP_RETURN_ON_ERROR(i2c_master_probe(bus, touch_config.device_address, 50), TAG, "FT6336G probe");
    return i2c_master_bus_add_device(bus, &touch_config, &ctp);
}

static touch_sample_t read_touch(touch_point_t *point) {
    const uint8_t reg = 0x02; // TD_STATUS followed by point one.
    uint8_t report[5];
    if (i2c_master_transmit_receive(ctp, &reg, 1, report, sizeof(report), 5) != ESP_OK) {
        return TOUCH_INVALID;
    }
    return touch_decode(report, point);
}

void app_main(void) {
    const gpio_config_t outputs = {
        .pin_bit_mask = (1ULL << LCD_DC) | (1ULL << LCD_BL) | (1ULL << AMP_EN) | (1ULL << CTP_RST),
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_ERROR_CHECK(gpio_set_level(AMP_EN, 1));
    ESP_ERROR_CHECK(gpio_config(&outputs));
    gpio_set_level(LCD_BL, 0);
    gpio_set_level(CTP_RST, 0);

    if (lcd_init() != ESP_OK) {
        ESP_LOGE(TAG, "LCD initialization failed");
        return;
    }

    const bool touch_ready = touch_init() == ESP_OK;
    if (!touch_ready) ESP_LOGE(TAG, "Touch unavailable. Check board model and reboot.");

    touch_filter_t touch = {0};
    view_t view = {0};
    if (show_card() == ESP_OK) {
        view_shown(&view, now_ms());
        ESP_LOGI(TAG, "Card visible (boot)");
    } else {
        ESP_ERROR_CHECK_WITHOUT_ABORT(sleep_panel());
    }

    for (;;) {
        if (touch_ready) {
            touch_point_t point;
            const touch_sample_t sample = read_touch(&point);
            if (touch_new_press(&touch, sample, now_ms())) {
                if (view.visible || show_card() == ESP_OK) {
                    view_shown(&view, now_ms());
                    ESP_LOGI(TAG, "Card visible (touch %u, %u)", (unsigned)point.x, (unsigned)point.y);
                } else {
                    ESP_ERROR_CHECK_WITHOUT_ABORT(sleep_panel());
                }
            }
        }
        if (view_expired(&view, now_ms())) {
            ESP_ERROR_CHECK_WITHOUT_ABORT(sleep_panel());
            ESP_LOGI(TAG, "Panel asleep");
        }
        if (!touch_ready && !view.visible) return;
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}
