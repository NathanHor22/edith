# Edith Q&A bench capture

This module is a local, supervised USB bench path. One badge can hold one question at a time. A USB arm command opens a 60-second window. The wearer presses the physical **+** key after arming. The badge shows a recording indication and the 5–10 cm microphone prompt before the capture worker can start. A physical **−** press discards the question. The entire window, including capture and export, closes at 60 seconds.

## Firmware integration

Compile `edith_question.c` and `question_policy.c`, add this directory to the include path, and link the existing `audio/` sources plus IDF `esp_driver_i2c`, `esp_timer` and `mbedtls`. Keep PSRAM enabled. Initialize with the existing shared master bus and the native USB Serial/JTAG output:

```c
edith_question_init(i2c, stdout);
```

Feed raw GPIO levels with `edith_question_buttons(plus_down, minus_down)` before draining USB input on every main loop iteration. The controller debounces and tracks the time of the raw edge, so a press already under way when USB arms cannot trigger capture. Call it even while Q&A is idle. Send complete newline-delimited commands to `edith_question_usb_line`, excluding the newline. Allocate at least 200 bytes for the receive line and drop the entire overlong line. Keep the normal card and key handling outside Q&A.

Use `edith_question_view()` to drive the LCD overlay. Keep the display lit during non-idle Q&A. After drawing all recording rows for `SHOW_RECORDING` on the lit panel and confirming the transfer completed, call `edith_question_visible(view.generation)`. A stale generation cannot enable capture. Do not signal visibility from USB, before the panel updates, or on failed draw. A display update failure leaves the microphone outside the capture path.

| View | Suggested display rows, up to 16 ASCII characters each |
| --- | --- |
| `IDLE` | Normal identity card |
| `ARMED` | `Q&A BENCH` / `+ TO ASK` / `CLOSE MIC 5-10CM` |
| `SHOW_RECORDING`, `RECORDING` | `RECORDING` / `CLOSE MIC 5-10CM` / `20S LEFT - STOP` with the current countdown |
| `WEAK` | `VOICE TOO QUIET` / `CLOSE MIC 5-10CM` / `+ TO RETRY` |
| `WAITING` | `QUESTION READY` / `WAIT FOR VENUE` / `- TO DISCARD` |
| `SAVED` | `QUESTION SAVED` / `VENUE CONFIRMED` |
| `CANCELLED` | `DISCARDED` / `+ TO RETRY` |
| `ERROR` | `CAPTURE FAILED` / `+ TO RETRY` |

The worker uses the existing audio driver and allocates the complete PCM WAV buffer in PSRAM. Existing audio policy bounds the clip at 20 sample-seconds. The countdown starts when the display confirms the recording prompt and can end sooner if the 60-second window is closing. A capture in progress at arm expiry is canceled. The worker wipes its PSRAM buffer before freeing it on discard, weak capture, durable acknowledgement, or expiry. The bridge uses USB console I/O and RAM only. It does not create waveform files or forward badge output to network logs. The wired USB operator is the trust boundary for export and for reporting that the venue returned a receipt. Treat all exported bytes as private.

## USB protocol

Commands are case-sensitive and use ASCII. A session ID is supplied by the local voice service. There is no USB recording command. The only output carrying audio is a response to an explicit export request.

| Command | Result |
| --- | --- |
| `Q ARM <session>` | `Q ARMED <session>` begins a fresh 60-second window. An active one cannot be extended by rearming. |
| `Q EXPORT <session>` | `Q EXPORTING <session>`, `Q BEGIN <session> <question> <started-ms> <size> <sha256>`, offset-tagged `Q DATA <offset> <base64>` lines, and `Q END <question>`. The frame stream can end with `Q ABORT <question>`. |
| `Q ACK <session> <question> <sha256>` | `Q SAVED <session>` after matching the exported question and wiping PSRAM. |
| `Q DISARM <session>` | `Q DISARMED <session>` closes the test immediately and discards the clip. |

## Operator

Start the [local voice service](../../../voice/README.md). Use a test event and provision a test badge token in the voice store. Set `EDITH_VOICE_STAFF_TOKEN` and `EDITH_VOICE_DEVICE_TOKEN` in the operator environment. Use a native USB Serial/JTAG port, and close any other serial monitor. This path requires a venue service on the same computer. The operator must obtain the wearer's consent before opening a recording session.

```powershell
uv --directory voice run --with pyserial python ../firmware/edith/question/bench.py --port COM12 --device badge-test --event bench --consent-test-recording
```

The script opens and arms a session. The wearer then uses **+**. When the badge shows **QUESTION READY**, the operator presses Enter to request USB export. The script verifies framing, WAV format and SHA-256, requests a voice permit, posts the clip, then acknowledges only a matching durable receipt. If the CLI fails after arming, reuse the printed session ID with `--resume-session` in place of `--event` while the arm window remains open. The same clip ID is used on retry. Native USB Serial/JTAG is required for ceiling-size transfers within the short window.

## Host tests

```powershell
& ./firmware/edith/question/test.ps1
uv --directory voice run pytest -q ../firmware/edith/question/test_bench.py
```

The first test exercises portable C with MSVC. The second uses a fake serial source and the actual FastAPI/SQLite venue code in-process with synthetic WAV data. It checks that USB arming needs simulated physical input, corruption and invalid venue receipts do not clear the badge, and a stored receipt can be recovered safely. These tests do not open a serial port or measure physical recording and USB behavior.
