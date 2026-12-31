# EDITH wireless stage pilot

Firmware 0.56.0 and pilot/stage.py add a separate rehearsal path. The
original USB and completed-file paths continue to work. No production
unit was flashed. Use an enrolled, continuously connected badge with a
current assignment. The radio upgrades the existing authenticated Q&A
connection, with separate traffic keys per direction and connection.
A badge cannot use the legacy question relay on that socket at the same time.

A deliberate + after a visible prompt joins the line. The first valid request
received by the PC in a free room wins. The badge must receive a grant within
1.2 s. A called waiter has 10 s to tap again. Only a matching grant and a
successful screen draw permit the live microphone. End on either key or at
20 s. Mute clears queued playback. Next advances after the answer.
Loss of audio for 350 ms after startup revokes the grant. Loss of control
for 1.8 s shuts down the badge stream. Restart closed.

Minus offers a separate, short, board-only recording. Plus confirms and
sends, minus discards. This prototype provides audience anonymity only.
The local transport authenticates the device and temporarily associates it
with the job. The cards contain text and counts only. No recording, name,
or transcript is written by this path. People can identify themselves in
their own words. Close clears the cards. Do not promise operator anonymity.
The pilot groups matching wording and has no abuse classifier.

## Start the venue service

Use the existing venue pilot setup, event ID and enrolled Wi-Fi profiles.
Install the locked pilot dependencies with the trial extra. In the shell
running the venue service set the following before launching the pilot.

```powershell
$env:EDITH_STAGE_EVENT = "your-event"
$env:EDITH_STAGE_PROFILES = "D:\EDITH\profiles"
$env:EDITH_STAGE_MODEL = "D:\EDITH\models\turbo-1"
$env:EDITH_STAGE_DEVICE = "cpu"
$env:EDITH_STAGE_OUTPUT = "Headphones"
uv run --project pilot --locked --extra trial python -m pilot.launcher --data-dir D:\EDITH\pilot
```

For a local CUDA installation, put the directory containing cublas64_12.dll
and cublasLt64_12.dll on the process PATH before launching on Windows. Set
EDITH_STAGE_DEVICE to cuda. EDITH_STAGE_BATCH defaults to eight on CUDA
and one on CPU. Independent questions enter the existing batched reader
without concatenating recordings. Choose 1 to run the single reader.
Test with EDITH_TEST_STAGE_MODEL pointing at the local model directory
and run pilot/tests/test_stage_speech.py on Windows. It synthesises two
English phrases in memory with the David system voice. It does not sample
the room or require a speaker.

Use the appropriate local output name or numeric PortAudio device index.
If omitted, the PC default is used. The model is a local Faster-Whisper
directory. Omitting it disables board transcription. Firmware 0.58.0 hides Anon
in live-only mode. Reopen Q&A after the model loads for a mixed rehearsal.
Do not run the old question relay alongside the new stage.

Open the [venue viewer](../desktop/venue.py) with the release executable
and matching event. The viewer sends only authenticated control commands.
The PC plays PCM through PortAudio in the Python venue service. A separate
watchdog closes the room after six seconds without an authenticated viewer.
A profile refresh removes excluded or expired devices. A restart requires
a fresh Open. The existing USB shortcut uses the earlier recorded trial.

## Verification

Run the firmware host tests and pilot/tests/test_stage.py. The 500-client
checks drive the controller in memory. The mixed test injects ten generated
frames per anonymous job with a fake reader. An encrypted loopback test
uses an emulated peer. None measures wireless capacity, room feedback or
word accuracy. The first codec channel and 16 kHz mono PCM need physical
validation. At 256 kbit/s per active stream, 500 simultaneous anonymous
recordings would require 128 Mbit/s before overhead. Do not deploy this
transport for a 500-seat mixed burst without compression and network trials.

Start with one badge, a wired headphone output at low gain and the local
model disabled for the PA check. Verify stop, late packets, network loss
and mute before trying amplification. Measure actual mouth-to-output
delay and the first syllable. Test a second badge, then scale up in steps.
