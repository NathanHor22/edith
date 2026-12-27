# EDITH B21–22 audio capture

`edith_audio_capture()` is a blocking worker-task call. Invoke it only after a capture request and pass the existing QMI8658 I²C master bus handle. Keep the bus alive through the call. The existing boot code already holds GPIO7 low. `edith_audio_hold_amplifier_off()` is also available for boot paths that need it. The capture call holds GPIO7 low and manages the ADC and RX channel for that request.

Allocate `EDITH_AUDIO_WAV_CAPACITY` (640,044 bytes) in PSRAM for the caller-owned output. The policy workspace uses about 25 KiB of PSRAM, and the I²S read frame uses 1,280 bytes on the worker stack. The control callback returns CONTINUE, FINISH or CANCEL. FINISH still requires enough speech. A capture already in progress returns `ESP_ERR_INVALID_STATE`. A cancelled capture returns `ESP_ERR_NOT_FINISHED`. The callback is polled between I²S reads with a 100 ms read timeout, and around setup and teardown. Codec I²C operations have their own timeouts.

Only use the first `result.wav_bytes` on `ESP_OK`. Request a permit at `POST /v1/sessions/{sid}/permits`. Send those bytes to `PUT /v1/questions/{question}/audio` as `audio/wav` using the session, device, digest and lease headers in the [venue voice service](../../../voice/README.md). The caller owns buffer lifetime, transport and prompts.

| Result | Caller behavior |
| --- | --- |
| `weak` | “I couldn’t hear enough speech. Move closer and try again.” No WAV is available. |
| `clipping` | “The mic overloaded. Speak more softly or move back.” A WAV is available if `wav_bytes` is nonzero. |
| `time_limit` | The capture reached its wall-clock deadline or its 20-second sample budget. |

The policy measures DC-removed RMS in 20 ms frames after a 100 ms startup discard.
It waits up to four seconds for three consecutive above-threshold frames and
keeps up to 400 ms of the recent input, including the onset. It selects one
channel for the clip, preferring a usable clean channel, then higher onset energy.
The default onset and release thresholds are 320 and 240 RMS counts. If both
inputs fall below 55 for three consecutive frames before speech, the thresholds
drop to 160 and 110 for this question only. The mic stays off until the physical
press and visible recording prompt.

After 1.2 seconds below the release threshold, the policy ends the clip. The
WAV keeps the complete interval because it can contain quiet final syllables.
This adds at most 28,160 bytes compared with the old 320 ms tail, within the
same buffer and time limit. PLUS finishes immediately. MINUS discards the
recording. Fewer than 120 ms of voiced frames yields the
weak prompt. The badge's 20-second budget starts when the recording prompt
becomes visible. Startup and the wait for speech count toward it. These
thresholds still need testing with real background speech.

### Quiet endings on the host

The 0.24.3 regression test feeds a loud phrase, a 460 ms gap and 400 ms of
signal below the release threshold. It checks for the first and last quiet
frames in the WAV. A separate host comparison used three synthetic voices,
two different endings and gaps of 180, 460 and 660 ms. Peak 20 ms RMS fell
from 2,100 to 95 counts for the final word. The previous 320 ms tail cut
into or removed all 18 endings. Keeping the entire interval preserved all
18 in this test. This only measures sample retention. Local recognition
still missed some quiet words. Keep the source audio unchanged when
comparing recognizers.

## ESP-IDF 5.5.3 integration

**Compact board calibration, v0.23.1.** With the pinned driver, enabling capture
selects the two microphones again and restores the gain code to zero. On the test
unit both gain registers read zero in their low four bits after enable. The driver
now reapplies 30 dB after enable on every capture and verifies both inputs are
enabled at code 10. A readback failure is a hardware error. It does not present
as a quiet speaker.

The bench log reports only maximum DC-removed frame power per channel, voiced
frame count and clip status. Power is in squared PCM sample units. It contains no
waveform. Both channels returned a signal on the physical board. One question
passed the original speech threshold, reached the laptop over USB, received its
matching receipt and produced a nonempty local transcript. This single test does
not measure accuracy, acoustic isolation or noisy-room performance.

Add to the existing `src/idf_component.yml` dependencies:

```yaml
dependencies:
  espressif/esp_codec_dev: "1.6.2"
```

Append `../audio/edith_audio.c` and `../audio/audio_policy.c` to the existing component's `SRCS`, append `../audio` to `INCLUDE_DIRS`, and add `esp_driver_i2s` to `PRIV_REQUIRES`. The existing component already requires `esp_driver_i2c`, `esp_driver_gpio`, and `esp_timer`. The manifest supplies the codec dependency. Keep `CONFIG_CODEC_ES7210_SUPPORT=y` and `CONFIG_CODEC_I2C_BACKWARD_COMPATIBLE` disabled.

| Signal / setting | Value |
| --- | --- |
| Shared I²C | SDA GPIO42, SCL GPIO41 |
| ES7210 address | 7-bit 0x40, passed as 0x80 to `esp_codec_dev` |
| I²S controller | ESP32-S3 master, ES7210 slave |
| Clocks | MCLK GPIO8, BCLK GPIO9, LRCK GPIO10, no inversions |
| Data | ES7210 ASDOUT to RX GPIO11 |
| Format | Philips standard I²S, 16 kHz, two 16-bit slots, MCLK 256× LRCK |
| ADC inputs | MIC1 and MIC2 |
| Speaker PA | GPIO7 held low |

Waveshare's schematic connects the two microphones to ES7210 MIC1 and MIC2. Its Arduino speech demo uses two-slot standard I²S. Its factory BSP uses four-slot TDM for its broader codec configuration. The pinned registry driver chooses standard mode when two ADC inputs are selected. [Waveshare schematic](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-1.54/ESP32-S3-LCD-1.54-Schematic.pdf) · [Waveshare speech demo](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Arduino) · [Waveshare factory BSP](https://github.com/waveshareteam/ESP32-S3-Touch-LCD-1.54/blob/main/examples/ESP32-S3-LCD-1.54-demo/ESP-IDF-5.5.1/01_factory/components/esp_bsp/bsp_codec.c) · [Espressif registry](https://components.espressif.com/components/espressif/esp_codec_dev/versions/1.6.2/readme) · [Pinned ES7210 driver source](https://github.com/espressif/esp-adf/blob/af7b72fb2b73d4f513d3cede01c13518ab216735/components/esp_codec_dev/device/es7210/es7210.c)

## Host tests

Run `./firmware/edith/audio/test.ps1` with MSVC Build Tools on Windows. It compiles the portable policy and exercises generated PCM for DC rejection, per-channel power, channel selection, weak and clipped signals, VAD tail trimming, WAV fields and the 20-second limit.
