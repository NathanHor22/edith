# Edith Q&A bench capture

For dashboard control on enrolled firmware 0.42.0+, follow
[wireless Q&A](../../../pilot/README.md#wireless-qa). The procedures below
cover the separate USB bench and USB-provisioned HTTPS paths.

One badge can hold one question at a time. A trusted USB operator arms a 60-second window. The wearer presses the physical **+** key after arming. The recording prompt must be visible before the capture worker can start. A physical **−** press discards a recording or waiting clip. Capture and USB export close at 60 seconds. An already started Wi-Fi transfer retains its buffer until the network task finishes.

## Opt-in live pilot

For one badge, start a six-minute or longer [venue session](../../../voice/bench/LATENCY.md).
Follow the [trusted USB provisioning procedure](../venue_link/README.md)
with the additional flags `--ttl 360 --live` and allow at least 350 seconds
of server time remaining. The tool sends `Q LIVE <session>` after the venue
configuration commits. The dashboard and badge have separate clocks.
Use a fresh window if setup takes too long. This is a one-badge pilot.

- The badge checks that the exact session is provisioned with at least
  350 seconds left. It opens for five minutes and sleeps the display between
  looks. The mic stays off until a fresh **+** press and the recording screen.
- Press **+** again to send, or stop speaking. A usable capture also submits
  on the existing 1.2-second silence detector or the 20-second limit.
  **−** cancels during recording. Weak audio stays local for a retry.
  A recording that starts just before the cutoff can use its full 20 seconds.
- The badge immediately attempts the configured venue upload. A failure
  leaves **Unsent** while time remains. Press **+** to retry with the same ID
  or **−** to discard. A sent clip cannot be recalled. **Saved** confirms
  venue receipt only and clears after three seconds.
- Standard USB `Q ARM` retains its original 60-second timer and operator
  transfer commands. Live mode disables USB audio export. No firmware
  path enables an outside transcription provider.

## Firmware integration

The [compact build](../src/CMakeLists.txt) includes this controller, the audio driver and the [venue link](../venue_link/). Keep PSRAM enabled. Initialize with the shared master bus and native USB Serial/JTAG output.

```c
edith_question_init(i2c, stdout);
```

Feed raw GPIO levels with `edith_question_buttons(plus_down, minus_down)` before draining USB input on every main loop iteration. The controller debounces and tracks the time of the raw edge, so a press already under way when USB arms cannot trigger capture. Call it even while Q&A is idle. Send complete newline-delimited commands to `edith_question_usb_line`, excluding the newline. Allocate at least 200 bytes for the receive line and drop the entire overlong line. Keep the normal card and key handling outside Q&A.

Use `edith_question_view()` to drive the LCD overlay. Keep the display lit during non-idle Q&A. After drawing all recording rows for `SHOW_RECORDING` on the lit panel and confirming the transfer completed, call `edith_question_visible(view.generation)`. A stale generation cannot enable capture. Do not signal visibility from USB, before the panel updates, or on failed draw. A display update failure leaves the microphone outside the capture path.

| View | Compact display on 0.26.0 |
| --- | --- |
| `IDLE` | Identity or Bluetooth discovery |
| `ARMED` | Q&A Open · Mic at 5-10 cm · + Ask a question |
| `SHOW_RECORDING`, `RECORDING` | RECORDING · remaining seconds · − Cancel · + Finish |
| `WEAK` | Too quiet · Come closer · + Retry |
| `WAITING` | Ready · Wait for venue · − Discard |
| `SENDING` | Sending · Wi-Fi · Please wait |
| `SAVED` | Saved · Venue confirmed · Thank you |
| `CANCELLED` | Discarded · Ask again · + Retry |
| `ERROR` | Try again · Capture failed · + Retry |

The worker uses the existing audio driver and allocates the complete PCM WAV buffer in PSRAM. Existing audio policy bounds the clip at 20 sample-seconds. The countdown starts when the display confirms the recording prompt and can end sooner if the 60-second window is closing. A capture in progress at arm expiry is canceled. The worker wipes its PSRAM buffer before freeing it on discard, weak capture, durable acknowledgement, or expiry. The bridge uses USB console I/O and RAM only. It does not create waveform files or forward badge output to network logs. The wired USB operator is the trust boundary for export and for reporting that the venue returned a receipt. Treat all exported bytes as private.

## USB protocol

Commands are case-sensitive and use ASCII. A session ID is supplied by the local voice service. There is no USB recording command. The only output carrying audio is a response to an explicit export request.

| Command | Result |
| --- | --- |
| `Q ARM <session>` | `Q ARMED <session>` begins a fresh 60-second window. From 0.24.2 the badge advertises `Q PAGES <session>` first. An active window cannot be extended by rearming. |
| `Q READ <session> <offset>` | Fetch up to 6,144 bytes of the waiting clip at an aligned offset. Each block has a `Q BLOCK` header, offset-tagged `Q DATA` lines and a `Q DONE` marker with the offset and CRC-32. |
| `Q PROBE probe <offset>` | While idle, send a block of deterministic test data with a `Q TEST` header. The probe cannot start capture, submit audio or issue a receipt. |
| `Q EXPORT <session>` | `Q EXPORTING <session>`, `Q BEGIN <session> <question> <started-ms> <size> <sha256>`, offset-tagged `Q DATA <offset> <base64>` lines, and `Q END <question>`. The frame stream can end with `Q ABORT <question>`. |
| `Q ACK <session> <question> <sha256>` | `Q SAVED <session>` after matching the exported question and wiping PSRAM. |
| `Q WIFI <session>` | Requires matching [USB provisioning](../venue_link/README.md) and a waiting clip with no USB export. `Q SENDING` means the transfer started. Only a matching durable receipt confirms delivery. |
| `Q DISARM <session>` | Closes the test immediately and discards the clip unless a Wi-Fi transfer is already underway. |

For `Q ARM`, Wi-Fi is a separate operator-selected route. It never starts from pressing **+** alone. Choose the route before export. During a transfer, additional requests to send, disarm or export are refused. A send already received by the venue cannot be recalled. On failure, the clip can be retried within the same window. Expired clips are wiped once the transfer relinquishes the buffer. The device omits the optional start claim, so it must obtain its first permit while the venue session is open.

## One-badge voice check

First check the USB link without a recording on version 0.24.2 or later.
This uses the same transfer path as a real question. The host verifies all
640,044 bytes of a generated 20-second WAV. The device must be idle.

```powershell
uv --directory voice run --locked --with pyserial python ../firmware/edith/question/check_voice.py --port COMx --probe-usb
```

For a newly armed session the host requests one block at a time. A failed
block gets at most two retries. Each block must describe the same clip.
The final SHA-256 and WAV header must pass before submission. No receipt
is sent for a partial clip. The original streaming command remains available
for older builds. The entire USB handoff must finish before the 60-second
badge window expires. The full-length probe took about 10.5 seconds on one
compact badge. For a 20-second test, start speaking in the first 20 seconds
of the window to leave room for transfer and retries.

For a supervised bench trial, use a local Faster-Whisper model directory and a
private terminal. This command opens an isolated temporary venue, with no
account or running server required. Replace COMx and the model path.

```powershell
uv --directory voice run --locked --extra local --with pyserial python ../firmware/edith/question/check_voice.py --port COMx --model C:\models\tiny.en --consent-test-recording --show-transcript
```

After the model warms up, tap MINUS once. At Q&A Open, press PLUS once.
Speak when RECORDING appears and pause to finish. From compact firmware
0.24.1 onward, a second PLUS press also finishes capture. Holding the first press does not
stop it. MINUS during capture cancels the check. A weak signal permits a
retry during the same window. The tool
automatically transfers one ready clip, verifies the receipt and matches the
moderation result to the same question. It closes the test window and removes
the temporary database on normal exit.

From 0.24.3 the bench reports the reason for ending capture when it receives
the badge diagnostic. The reason is a pause, a second PLUS press, the time
limit or no speech onset. The diagnostic frame count excludes codec setup
and settling. From 0.51.0 an early onset can preserve up to five extra
startup frames in the clip. The final low-level interval may include speech. Neither value
establishes what the speaker said.

Omit `--show-transcript` to print only status, time and word count. With that
flag, the words remain visible in terminal history. Keep transcripts and test
audio out of the repo. Optionally add `--compare-model C:\models\small.en` to
check two local recognizers against the identical recording. The comparison
never edits the first transcript or creates another submission.

For a separately consented fallback, use the [Agora trial](../../../voice/AGORA.md).
The local commands above never publish a clip to Agora, even with provider
credentials configured. The USB probe cannot be combined with online speech.

## Operator

Start the [local voice service](../../../voice/README.md). Use a test event and provision a test badge token in the voice store. Set `EDITH_VOICE_STAFF_TOKEN` and `EDITH_VOICE_DEVICE_TOKEN` in the operator environment. Use a native USB Serial/JTAG port, and close any other serial monitor. This path requires a venue service on the same computer. The operator must obtain the wearer's consent before opening a recording session.

```powershell
uv --directory voice run --with pyserial python ../firmware/edith/question/bench.py --port COM12 --device badge-test --event bench --wait-for-minus --consent-test-recording
```

With `--wait-for-minus`, the laptop waits up to five minutes for a new MINUS press and release on an idle badge before opening the 60-second session. This requires compact firmware 0.23.0 or later. Omit the flag to open immediately. Once Q&A Open appears, the wearer presses **+** and speaks after RECORDING appears. MINUS then cancels.

At **QUESTION READY**, the operator presses Enter to request USB export. The script verifies framing, WAV format and SHA-256, requests a voice permit, posts the clip, then acknowledges only a matching durable receipt. If the CLI fails after arming, replace `--event` and `--wait-for-minus` with `--resume-session SESSION_ID` during the same window. The same clip ID is used on retry. Native USB Serial/JTAG is required for ceiling-size transfers within the short window.

## Host tests

```powershell
& ./firmware/edith/question/test.ps1
uv --directory voice run pytest -q ../firmware/edith/question/test_bench.py
```

The first test exercises portable C with MSVC. The second uses a fake serial source and the actual FastAPI/SQLite venue code in-process with synthetic WAV data. It checks that USB arming needs simulated physical input, corruption and invalid venue receipts do not clear the badge, and a stored receipt can be recovered safely. These tests do not open a serial port or measure physical recording and USB behavior.
