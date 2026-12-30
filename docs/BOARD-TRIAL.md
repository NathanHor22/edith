# Persephone · Two-board trial

**Decision to make.** Can the smaller badge last a conference day and let attendees recognise a match and submit a question as easily as the touchscreen? Start with A as the compact candidate and keep B as the readability reference. Both use the same backend and encounter rules. These are design profiles and a test protocol. Neither badge has been flashed with Persephone.

## Evidence from 27 December 2026

| | A · Compact | B · Touch |
| --- | --- | --- |
| Board | Waveshare ESP32-S3-LCD-1.54, non-touch | LCDWiki ES3C28P |
| Observed unit | COM13, Quipus 0.15.23 | COM9, Quipus 0.9.6 |
| Boot reports | 240 MHz ESP32-S3, 16 MB flash configuration, 8 MB PSRAM | 240 MHz ESP32-S3, 16 MB flash, 8 MB PSRAM |
| Display | ST7789, 240 × 240 | ILI9341, 240 × 320, FT6336G touch |
| Voice | ES7210 enables MIC1 and MIC2 at 16 kHz. Installed firmware uses MIC1 for mono. | ES8311 opened at 16 kHz, single onboard mic |
| microSD | Slot present. Mount timed out on boot. | Slot present. Mount timed out on boot. |

The current Waveshare is a different product from the older ZHENGCHEN Quipus Original. COM13 reported charging and an active wake detector. A later health line showing no archive error does not prove an SD write. Validate both cards with a write, restart and readback on test media before testing offline recovery. No cause for either timeout has been established.

## Two input profiles, one set of actions

| Context | A · Compact | B · Touch |
| --- | --- | --- |
| Session | Middle click wakes identity for 8 s. | Tap wakes identity for 8 s. |
| Q&A opens | Display a mic and “Press middle to ask”. Short click starts even after the display dims. | Show “Tap to ask”. Tap the labelled mic area to start. If the screen has slept, wake to the prompt first. |
| Recording | Middle click finishes. Side key cancels. | Tap Done to finish or Cancel to discard. |
| Nearby match | Emphasise symbol, number and first name. A side click reveals role and icebreaker. | Same symbol, number and name with role and icebreaker visible together. |
| Separating | Auto-save. Middle click on the visible Undo prompt removes the meeting. | Auto-save. Tap Undo to remove the meeting. |

Use the existing button for A. No gesture recognition is required. Keep power management on its own long-press path. Resolve the action from the state when the press began. Never reinterpret a pending Undo as a recording start. On both profiles show the recording indicator, finish at 20 seconds, save only usable speech and keep networking audio off. Record a likely encounter after 45 seconds of unambiguous mutual proximity and 15 seconds apart. Offer Undo for 30 seconds. Reserve contact exchange for mutually approved fields.

### Common power policy

- Keep printed name and company legible with the display off. Wake for an introduction, Q&A or explicit user input. Measure legibility at the same viewing distance and room lighting.
- Disable wake-word listening and leave the microphone path and speaker amplifier idle outside their actual use. Measure wake-to-first-audio latency so power savings do not cut off the first word.
- Use Wi-Fi modem sleep between the staggered five-second heartbeats. Keep the local command link available during sessions. Verify the 15-second disconnect rule and Q&A delivery under load. Pause discovery during Q&A. During breaks, advertise and scan on the same schedule for both designs.
- Compare A with the motion sensor idle first. Later try motion-triggered display wake, never motion-triggered recording. Count unintended wakes from lanyard movement.

## Paired test

1. **Control the variables.** Use equal verified usable battery capacity, comparable battery condition, identical test content, radio coverage, firmware features, storage policy, SD workload and perceived readability. Record board revisions, build, brightness, radio settings, battery capacity, elapsed time and ambient conditions. Log whole-device discharge from a battery-side power analyser. Exclude USB charging. For each phase use integrated mAh divided by elapsed hours, including idle intervals and radio bursts.
2. **Separate screen load from the rest.** Repeat the same connected-idle workload with backlight off and with the identity visible for each device. Compare each board's change in draw. This comparison cannot isolate touch alone because the boards also differ in backlight, audio and power circuitry. A touch-enabled and non-touch pair of the same Waveshare model would give a tighter control if needed.
3. **Replay this proposed day.** Each row includes the time spent asleep within that phase. Keep phase lengths and interaction counts the same. Enter the measured means in [the local calculator](http://127.0.0.1:8783/battery) after starting [the frontend](../frontend/README.md).

| Phase | Time | Workload |
| --- | ---: | --- |
| Session | 8 h | Screen off, connected heartbeat, 4 spontaneous Q&A alert checks with no recording |
| Networking | 3 h | BLE discovery, 12 matched introductions, 2 ambiguous groups, 2 undos and a Wi-Fi outage followed by sync |
| Identity | 30 min | Total screen-on time outside the other phases, same readable name card |
| Q&A | 30 min | Six five-minute cycles, each with one 20-second recording, local save, upload and receipt. Include one interrupted upload and retry. |

4. **Check user experience.** Have the same wearers try both in alternating order. At 1 m ask them to recognise a match code within 3 seconds. Check unaided recording, cancellation, Undo, accidental activations and all-day wear comfort. Record successes and attempts. Compare spoken questions at 5–10 cm in the same noise. Test A using MIC1 alone first, then dual-channel processing with a mono output. Score retained question meaning, neighbouring speech, first-word loss, energy and latency. Capture only consented Q&A trials.
5. **Validate the winner.** Perform at least three paired full-day runs, rotating batteries and order where compatible. Compare the worst remaining reserve, unintended recordings, lost questions, meet/undo accuracy and recognition success. Use the projected results to screen candidates and the measured full-day runs to decide.

**Proposed release gates.** Finish every 12-hour run with at least 20% measured usable charge left. Require zero unintended recordings, zero lost accepted submissions and at least 95% successful match-code reads and unaided submissions across the trials. Confirm Wi-Fi reconnection and offline encounter recovery. If both pass, prefer the more comfortable design unless its question accuracy or usability is worse. If only B passes readability, test the larger display with a shorter timeout. If neither reaches the battery target, profile base current and radio duty before increasing battery size.

The first iteration uses a nominal 1,000 mAh pack. With a 20% reserve the budget is 800 mAh for the day, or 66.67 mA averaged over all 12 hours. Every 10 mA saved throughout the day frees 120 mAh. A 100 mA reduction lasting 30 minutes frees 50 mAh. See the [worked estimate](../firmware/edith/power/README.md#first-iteration--1000-mah). Actual currents remain unmeasured.

## References

- [Waveshare non-touch board](https://www.waveshare.com/esp32-s3-lcd-1.54.htm) and [variant documentation](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54)
- [LCDWiki ES3C28P](https://www.lcdwiki.com/2.8inch_ESP32-S3_Display)
- [Espressif low-power modes](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/low-power-mode/index.html)
