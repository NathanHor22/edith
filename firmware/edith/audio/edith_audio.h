#ifndef EDITH_AUDIO_H
#define EDITH_AUDIO_H

#include "audio_policy.h"
#include "cues.h"
#include "driver/i2c_master.h"
#include "esp_err.h"

typedef enum {
    EDITH_AUDIO_CONTINUE, EDITH_AUDIO_FINISH, EDITH_AUDIO_CANCEL, EDITH_AUDIO_LIMIT
} edith_audio_action_t;
// pcm_bytes excludes the WAV header. This prefix is append-only, including
// the burst of pre-roll frames published once the channel has been chosen.
typedef edith_audio_action_t (*edith_audio_control_fn)(void *context, size_t pcm_bytes);

// Live PCM frames use the codec directly. End the stream by returning false.
typedef bool (*edith_pcm_sink)(void *context, const int16_t *samples);
esp_err_t edith_audio_stream(i2c_master_bus_handle_t bus, edith_pcm_sink sink, void *context);

/* Call at boot to hold GPIO7 low. Does not configure the codec or I2S. */
esp_err_t edith_audio_hold_amplifier_off(void);

/* Best effort. If started, notify the optional listener after output teardown. */
typedef void (*edith_cue_finished_fn)(cue_t cue, bool completed);
bool edith_audio_cue(i2c_master_bus_handle_t bus, cue_t cue, edith_cue_finished_fn finished);

/* Call from a worker task after an explicit capture request. The caller owns the
 * live shared bus and at least EDITH_AUDIO_WAV_CAPACITY bytes of writable storage.
 * The callback must return promptly. FINISH retains eligible speech. CANCEL
 * discards it, including if cancellation is observed during teardown.
 * ESP_ERR_INVALID_STATE means a capture is already running.
 * ESP_ERR_NOT_FINISHED means the request was cancelled.
 * Only ESP_OK with nonzero wav_bytes yields a usable WAV.
 */
esp_err_t edith_audio_capture(i2c_master_bus_handle_t bus, uint8_t *wav, size_t capacity,
                              edith_audio_control_fn control, void *context,
                              edith_audio_result_t *result);

#endif
