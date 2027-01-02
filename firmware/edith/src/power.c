#include "power.h"
#include "store.h"
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_timer.h"
#include "esp_random.h"

// Waveshare ESP32-S3-LCD-1.54. GPIO1 senses VBAT through R27/R32 (200k/100k).
// ETA6098 STAT on GPIO3 sinks current while charging and otherwise floats.
#define CHG_STAT GPIO_NUM_3
static adc_oneshot_unit_handle_t adc;
static adc_cali_handle_t calibration;
static bool ready;
static int mv = -1, low, reads, last_low, last_reads;
static uint32_t boot, sample_at, polled_at, edge_at, link_at;
static bool link, scaled, previous_lit;
static uint32_t total_view_ms;
static int status = -1;
static charge_t charge;
// USB host absence is only a runtime proxy in a supervised unplugged test.
// Keep the last interval in RAM for readout after the laptop is reattached.
static uint32_t offline_ms, view_ms, last_tick, off_views;
static int first_mv = -1, final_mv = -1;
static int off_start_mv = -1, off_end_mv = -1;

void power_init(void) {
    // FreeRTOS requests full speed when running tasks. Keep the 80 MHz
    // peripheral clock and USB, IMU and key sampling alive during idle.
    const esp_pm_config_t clocks = {
        .max_freq_mhz = CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ,
        .min_freq_mhz = 80, .light_sleep_enable = false,
    };
    scaled = esp_pm_configure(&clocks) == ESP_OK;
    if (!scaled) ESP_LOGW("power", "idle frequency scaling unavailable");
    boot = esp_random();
    gpio_config_t input = {
        .pin_bit_mask = BIT64(CHG_STAT), .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    adc_oneshot_unit_init_cfg_t unit = {.unit_id = ADC_UNIT_1};
    adc_oneshot_chan_cfg_t channel = {.atten = ADC_ATTEN_DB_6, .bitwidth = ADC_BITWIDTH_DEFAULT};
    adc_cali_curve_fitting_config_t curve = {
        .unit_id = ADC_UNIT_1, .chan = ADC_CHANNEL_0,
        .atten = channel.atten, .bitwidth = channel.bitwidth,
    };
    ready = gpio_config(&input) == ESP_OK &&
            adc_oneshot_new_unit(&unit, &adc) == ESP_OK &&
            adc_oneshot_config_channel(adc, ADC_CHANNEL_0, &channel) == ESP_OK &&
            adc_cali_create_scheme_curve_fitting(&curve, &calibration) == ESP_OK;
    if (!ready) ESP_LOGW("power", "battery telemetry unavailable");
}

static int voltage(void) {
    int samples[9], raw, pin_mv;
    for (int i = 0; i < 9; ++i) {
        if (adc_oneshot_read(adc, ADC_CHANNEL_0, &raw) != ESP_OK) return -1;
        int j = i;
        while (j && raw < samples[j - 1]) {
            samples[j] = samples[j - 1];
            --j;
        }
        samples[j] = raw;
    }
    if (samples[4] <= 0 || samples[4] >= 4095 ||
        adc_cali_raw_to_voltage(calibration, samples[4], &pin_mv) != ESP_OK) return -1;
    return 3 * pin_mv;
}

static drain_t run;

bool power_arm(void) {
    if (!link || !ready || run.id) return false;
    uint32_t id = esp_random();
    if (!id || !store_drain((drain_row_t){.id = id, .kind = 'A'})) return false;
    run = (drain_t){.id = id, .last_mv = -1, .last_status = -1};
    return true;
}

static void checkpoint(uint32_t elapsed, bool reconnected) {
    drain_row_t row;
    int valid_mv = mv >= 2500 && mv <= 4400 ? mv : -1;
    if (drain_step(&run, &row, elapsed, view_ms, valid_mv, status, reconnected) &&
        !store_drain(row)) ESP_LOGW("power", "battery queue busy");
}

bool power_tick(uint32_t now, bool lit) {
    uint32_t elapsed = now - last_tick;
    if (previous_lit) {
        total_view_ms += elapsed;
        if (!link && polled_at) view_ms += elapsed;
    }
    previous_lit = lit;
    last_tick = now;
    if (now - polled_at < 50) return false;
    polled_at = now;
    bool connected = usb_serial_jtag_is_connected();
    if (connected != link) {
        if (connected) checkpoint(now - link_at, true);
        if (!connected) {
            first_mv = final_mv = -1;
            view_ms = 0;
        } else if (now - link_at >= 10000) {
            offline_ms = now - link_at;
            off_views = view_ms;
            off_start_mv = first_mv;
            off_end_mv = final_mv;
        }
        charge = (charge_t){0};
        link = connected;
        link_at = now;
    }
    if (!ready) return false;
    low += !gpio_get_level(CHG_STAT);
    ++reads;
    if (now - sample_at < 1000) return false;
    sample_at = now;
    mv = voltage();
    if (!link && now - link_at >= 5000 && mv >= 2500 && mv <= 4400) {
        if (first_mv < 0) first_mv = mv;
        final_mv = mv;
    }
    last_low = low;
    last_reads = reads;
    // A mixed interval is indeterminate. High alone does not prove a full cell.
    int next = reads < 10 ? -1 : low == reads ? 1 : low == 0 ? 0 : -1;
    if (next != status) {
        status = next;
        edge_at = now;
    }
    reads = low = 0;
    if (!link) checkpoint(now - link_at, false);
    return charge_sample(&charge, now, link, mv, status);
}

charge_indicator_t power_indicator(uint32_t now) {
    return now - sample_at < 2500 ? charge.indicator : CHARGE_NONE;
}

uint32_t power_view_ms(void) {
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    return total_view_ms + (previous_lit ? now - last_tick : 0);
}
bool power_scaling(void) { return scaled; }
uint32_t power_host_absent_ms(uint32_t now) {
    return link || !polled_at ? 0 : now - link_at;
}

void power_snapshot(uint32_t now, int *millivolts, int *charging) {
    bool fresh = ready && sample_at && now - sample_at < 2500;
    *millivolts = fresh && mv >= 2500 && mv <= 4400 ? mv : -1;
    *charging = fresh ? status : -1;
}

void power_interval(void) {
    ESP_LOGI("power", "last host absence ms %u lit %u first mv %d last mv %d",
             (unsigned)offline_ms, (unsigned)off_views, off_start_mv, off_end_mv);
}

// Explicit query only. Do not interleave unsolicited lines with audio transfers.
void power_report(void) {
    ESP_LOGI("power", "run %08x ms %u mv %d low %d/%d state %d since %u host %d since %u indicator %d",
             (unsigned)boot, (unsigned)sample_at, mv, last_low, last_reads, status,
             (unsigned)edge_at, link, (unsigned)link_at, (int)charge.indicator);
}
