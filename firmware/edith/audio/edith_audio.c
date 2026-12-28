#include "edith_audio.h"

#include <stdatomic.h>
#include <stdlib.h>
#include "driver/gpio.h"
#include "driver/i2s_std.h"
#include "esp_codec_dev_defaults.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"

#define PIN_PA GPIO_NUM_7
#define PIN_MCLK GPIO_NUM_8
#define PIN_BCLK GPIO_NUM_9
#define PIN_WS GPIO_NUM_10
#define PIN_ADC_DATA GPIO_NUM_11

enum {
    ADC_ADDRESS = 0x40,
    MIC1_GAIN_REG = 0x43,
    MIC2_GAIN_REG = 0x44,
    MIC_GAIN_30_DB = 10, // ES7210 gain code in bits 0..3, bit 4 enables the input
    MCLK_RATIO = 256,
    READ_TIMEOUT_MS = 100,
};

static atomic_flag capture_busy = ATOMIC_FLAG_INIT;

esp_err_t edith_audio_hold_amplifier_off(void)
{
    esp_err_t err = gpio_set_level(PIN_PA, 0);
    return err == ESP_OK ? gpio_set_direction(PIN_PA, GPIO_MODE_OUTPUT) : err;
}

static esp_err_t init_rx(i2s_chan_handle_t *rx)
{
    i2s_chan_config_t channel = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_AUTO, I2S_ROLE_MASTER);
    channel.dma_frame_num = EDITH_AUDIO_FRAME;
    esp_err_t err = i2s_new_channel(&channel, NULL, rx);
    if (err != ESP_OK) {
        return err;
    }
    const i2s_std_config_t config = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(EDITH_AUDIO_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = PIN_MCLK,
            .bclk = PIN_BCLK,
            .ws = PIN_WS,
            .dout = I2S_GPIO_UNUSED,
            .din = PIN_ADC_DATA,
        },
    };
    return i2s_channel_init_std_mode(*rx, &config);
}

static esp_err_t init_adc(i2c_master_bus_handle_t bus, const audio_codec_ctrl_if_t **ctrl,
                          const audio_codec_if_t **adc)
{
    audio_codec_i2c_cfg_t control = {
        .addr = ADC_ADDRESS << 1,  /* esp_codec_dev takes the shifted write address. */
        .bus_handle = bus,
    };
    *ctrl = audio_codec_new_i2c_ctrl(&control);
    if (!*ctrl) {
        return ESP_FAIL;
    }
    es7210_codec_cfg_t config = {
        .ctrl_if = *ctrl,
        .master_mode = false,
        .mic_selected = ES7210_SEL_MIC1 | ES7210_SEL_MIC2,
        .mclk_div = MCLK_RATIO,
    };
    *adc = es7210_codec_new(&config);
    if (!*adc) {
        return ESP_FAIL;
    }
    esp_codec_dev_sample_info_t format = {
        .sample_rate = EDITH_AUDIO_RATE,
        .channel = 2,
        .bits_per_sample = 16,
    };
    if ((*adc)->set_fs(*adc, &format) != ESP_CODEC_DEV_OK ||
        (*adc)->enable(*adc, true) != ESP_CODEC_DEV_OK) {
        return ESP_FAIL;
    }
    // esp_codec_dev 1.6.2 selects the microphones again at enable time.
    // This overwrites the 30 dB gain applied at open. Set it last, every time.
    int before[2] = {0}, after[2] = {0};
    if ((*adc)->get_reg(*adc, MIC1_GAIN_REG, &before[0]) != ESP_CODEC_DEV_OK ||
        (*adc)->get_reg(*adc, MIC2_GAIN_REG, &before[1]) != ESP_CODEC_DEV_OK ||
        (*adc)->set_mic_gain(*adc, 30.0f) != ESP_CODEC_DEV_OK ||
        (*adc)->get_reg(*adc, MIC1_GAIN_REG, &after[0]) != ESP_CODEC_DEV_OK ||
        (*adc)->get_reg(*adc, MIC2_GAIN_REG, &after[1]) != ESP_CODEC_DEV_OK)
        return ESP_FAIL;
    ESP_LOGI("question", "mic gain codes %d/%d -> %d/%d",
             before[0] & 15, before[1] & 15, after[0] & 15, after[1] & 15);
    if ((after[0] & 31) != (16 | MIC_GAIN_30_DB) || (after[1] & 31) != (16 | MIC_GAIN_30_DB))
        return ESP_ERR_INVALID_RESPONSE;
    return ESP_OK;
}

static void erase_buffer(void *data, size_t size)
{
    volatile uint8_t *p = data;
    while (size--) *p++ = 0;
}

static esp_err_t read_clip(i2s_chan_handle_t rx, edith_audio_policy_t *policy,
                           edith_audio_control_fn control, void *context, bool *deadline_hit,
                           uint64_t *first_frame_ms)
{
    int16_t stereo[EDITH_AUDIO_FRAME * 2];
    int64_t deadline = esp_timer_get_time() + 20000000;
    esp_err_t status = ESP_OK;
    const char *stop = NULL;
    while (!policy->done) {
        size_t published = policy->written * EDITH_AUDIO_FRAME * 2;
        edith_audio_action_t action = control ? control(context, published) : EDITH_AUDIO_CONTINUE;
        if (action == EDITH_AUDIO_CANCEL) {
            status = ESP_ERR_NOT_FINISHED;
            break;
        }
        if (action == EDITH_AUDIO_LIMIT || esp_timer_get_time() >= deadline) {
            *deadline_hit = true;
            stop = "limit";
            break;
        }
        if (action == EDITH_AUDIO_FINISH) {
            stop = "plus";
            break;
        }
        size_t bytes = 0;
        esp_err_t err = i2s_channel_read(rx, stereo, sizeof(stereo), &bytes, READ_TIMEOUT_MS);
        if (err != ESP_OK) {
            status = err;
            break;
        }
        if (bytes != sizeof(stereo)) {
            status = ESP_ERR_INVALID_SIZE;
            break;
        }
        if (policy->startup < EDITH_AUDIO_SETTLE_FRAMES) {
            if (!policy->startup) *first_frame_ms = (uint64_t)esp_timer_get_time() / 1000;
            edith_audio_policy_settle(policy, stereo);
        } else {
            edith_audio_policy_push(policy, stereo);
        }
    }
    erase_buffer(stereo, sizeof stereo);
    if (status == ESP_OK) {
        if (!stop) {
            if (policy->startup + policy->elapsed >= EDITH_AUDIO_MAX_FRAMES) stop = "limit";
            else stop = policy->active ? "pause" : "quiet";
        }
        ESP_LOGI("question", "stop %s frames %u below %u", stop, policy->elapsed, policy->silence);
    }
    return status;
}

esp_err_t edith_audio_capture(i2c_master_bus_handle_t bus, uint8_t *wav, size_t capacity,
                              edith_audio_control_fn control, void *context,
                              edith_audio_result_t *result)
{
    if (!result) {
        return ESP_ERR_INVALID_ARG;
    }
    *result = (edith_audio_result_t){0};
    if (!bus || !wav || capacity < EDITH_AUDIO_WAV_CAPACITY) {
        return ESP_ERR_INVALID_ARG;
    }
    if (atomic_flag_test_and_set(&capture_busy)) {
        return ESP_ERR_INVALID_STATE;
    }
    edith_audio_policy_t *policy = NULL;
    i2s_chan_handle_t rx = NULL;
    const audio_codec_ctrl_if_t *ctrl = NULL;
    const audio_codec_if_t *adc = NULL;
    bool running = false;
    bool deadline_hit = false;
    uint64_t first_frame_ms = 0;
    esp_err_t err = ESP_ERR_NOT_FINISHED;
    if (control && control(context, 0) == EDITH_AUDIO_CANCEL) {
        goto cleanup;
    }
    err = edith_audio_hold_amplifier_off();
    if (err != ESP_OK) {
        goto cleanup;
    }
    policy = heap_caps_malloc(sizeof(*policy), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!policy) {
        err = ESP_ERR_NO_MEM;
        goto cleanup;
    }
    edith_audio_policy_init(policy, wav);
    err = init_rx(&rx);
    if (err != ESP_OK) {
        goto cleanup;
    }
    err = init_adc(bus, &ctrl, &adc);
    if (err != ESP_OK) {
        goto cleanup;
    }
    if (control && control(context, 0) == EDITH_AUDIO_CANCEL) {
        err = ESP_ERR_NOT_FINISHED;
        goto cleanup;
    }
    err = i2s_channel_enable(rx);
    if (err != ESP_OK) {
        goto cleanup;
    }
    running = true;
    err = read_clip(rx, policy, control, context, &deadline_hit, &first_frame_ms);

cleanup:
    if (adc) {
        int close_err = adc->close(adc);
        audio_codec_delete_codec_if(adc);
        if (err == ESP_OK && close_err != ESP_CODEC_DEV_OK) {
            err = ESP_FAIL;
        }
    }
    if (running) {
        esp_err_t disable_err = i2s_channel_disable(rx);
        if (err == ESP_OK) {
            err = disable_err;
        }
    }
    if (rx) {
        esp_err_t delete_err = i2s_del_channel(rx);
        if (err == ESP_OK) {
            err = delete_err;
        }
    }
    if (ctrl) {
        int delete_err = audio_codec_delete_ctrl_if(ctrl);
        if (err == ESP_OK && delete_err != ESP_CODEC_DEV_OK) {
            err = ESP_FAIL;
        }
    }
    if (err == ESP_OK && control &&
        control(context, policy->written * EDITH_AUDIO_FRAME * 2) == EDITH_AUDIO_CANCEL) {
        err = ESP_ERR_NOT_FINISHED;
    }
    if (err == ESP_OK) {
        *result = edith_audio_policy_finish(policy);
        result->first_frame_ms = first_frame_ms;
        result->time_limit |= deadline_hit;
        ESP_LOGI("question", "mic %u power %u/%u voiced %u of %u clipped %d",
                 policy->active ? policy->channel + 1 : 0,
                 (unsigned)policy->max_power[0], (unsigned)policy->max_power[1],
                 policy->voiced, policy->elapsed, result->clipping);
    }
    if (policy) erase_buffer(policy, sizeof *policy);
    free(policy);
    atomic_flag_clear(&capture_busy);
    return err;
}
