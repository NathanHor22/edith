#ifndef EDITH_AUDIO_H
#define EDITH_AUDIO_H

#include "audio_policy.h"
#include "driver/i2c_master.h"
#include "esp_err.h"

typedef bool (*edith_audio_cancel_fn)(void *context);

/* Call at boot to hold GPIO7 low. Does not configure the codec or I2S. */
esp_err_t edith_audio_hold_amplifier_off(void);

/* Call from a worker task after an explicit capture request. The caller owns the
 * live shared bus and at least EDITH_AUDIO_WAV_CAPACITY bytes of writable storage.
 * The optional callback must return promptly and may read a task-safe cancel flag.
 * ESP_ERR_INVALID_STATE means a capture is already running.
 * ESP_ERR_NOT_FINISHED means the request was cancelled.
 * Only ESP_OK with nonzero wav_bytes yields a usable WAV.
 */
esp_err_t edith_audio_capture(i2c_master_bus_handle_t bus, uint8_t *wav, size_t capacity,
                              edith_audio_cancel_fn cancel, void *context,
                              edith_audio_result_t *result);

#endif
