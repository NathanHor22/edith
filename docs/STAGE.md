# EDITH wireless stage pilot

For the 30–50 person pilot, start with the [organiser workflow and private rehearsal results](SMALL-ROOM.md).

Firmware 0.60.0 and pilot/stage.py provide a separate rehearsal path. The
original USB and completed-file paths continue to work. No production
unit was flashed. Use an enrolled, continuously connected badge with a
current assignment. The radio upgrades the existing authenticated Q&A
connection, with separate traffic keys per direction and connection.
A badge cannot use the legacy question relay on that socket at the same time.

Choose **Live mic** or **Question board** at the desk, then start Q&A
there or from the current speaker's badge. The room stores the selection
until restart. Both prompts offer **Ask** and **Dismiss**. Ignoring
the invitation leaves the microphone off.

**Live mic** orders valid requests by receipt at the venue. Network lag
can change that order. Each assignment holds at most one position.
The first wearer gets a grant. Others see their place or **You're next**.
Choose **Leave** to exit. A called wearer has ten seconds to choose
**Speak** or **Skip**. A grant must arrive within 1.2 seconds of the
qualifying tap. A successful display draw is required. **Finish** cuts
the mic, then the speaker can answer and press **Next**. The desk can
mute immediately. Initial silence on the connection, skipped calls and
lost audio have timeouts. A 350 ms gap after audio starts revokes the
turn. The badge stops on loss of control for 1.8 seconds.

**Question board** uses the assigned name. It does not open the PA.
**Finish** submits the clip from PC memory. **Discard** cancels.
Both modes stop capture at 60 seconds. A timed-out board clip has a
ten-second grace period for explicit Send before it is discarded.
A pending job has up to 295 seconds for local inference. The badge can
sleep while it waits. Only a matching receipt confirms publication.
Rewording beyond simple courtesy prefixes and punctuation can make
separate cards. A speaker standing nearby can still be misattributed.
Use synthetic identities only until [noisy-room testing](REHEARSAL-2027-01-02.md)
passes. A dropped connection discards that badge's unfinished work.
If someone is still speaking or waiting for transcription, **End Q&A** on a
current board first stops new requests and lets existing questions finish.
Review the final cards and press **End Q&A** once more to clear them.
With no pending questions, the first press clears the board. Emergency
close and viewer loss still discard unfinished work. Late results cannot repost.

Earlier mixed-mode controller fixtures still use OPEN, ANON and A frames.
Named sessions accept BOARD and B frames. Anonymous clips cannot be
upgraded to named submissions. The current organiser screen uses the
two separate modes. Rebuild the desktop and firmware together.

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
without concatenating recordings. Clips longer than 20 s use the same
model's full decoder instead of the short-clip batch. Choose 1 to run the single reader.
Set EDITH_STAGE_COOLING to 1 to check GPU 0 using nvidia-smi and pause
new work at 78 °C until 68 °C. Set this before running a burst test.
Test with EDITH_TEST_STAGE_MODEL pointing at the local model directory
and run pilot/tests/test_stage_speech.py on Windows. It synthesises two
English phrases in memory with the David system voice. It does not sample
the room or require a speaker.

Use the appropriate local output name or numeric PortAudio device index.
If omitted, the PC default is used. The model is a local Faster-Whisper
directory. Omitting it disables board transcription. Live mic stays available while the model loads.
Do not run the old question relay alongside the new stage.

On the current desktop build, paste the event operator token and select
**Connect to venue**. The app finds the configured stage on port 8781.
Use **Advanced** to enter a different port or a manual event ID. The
[venue viewer](../desktop/venue.py) remains available for older builds. The viewer sends only authenticated control commands.
The PC plays PCM through PortAudio in the Python venue service. A separate
watchdog closes the room after six seconds without an authenticated viewer.
A profile refresh removes excluded or expired devices. A restart requires
a fresh Open. The existing USB shortcut uses the earlier recorded trial.

## Mixed-load rehearsal on 31 December 2026

One RTX 3060 12 GB, local turbo-1 pack, one synthetic live sender and 499
anonymous submissions. The test paced generated PCM in memory at 20 ms per
frame, with a false second live sender on every tick. The board input used
four repeated English phrases, 3.78 to 4.12 seconds including silence.
Every submission was decoded independently. The timer began when all
completed clips were submitted. The output was a test sink.

* The initial eight-slot run expired 310 submissions at the old 58-second
  cutoff. 189 had posted. That result prompted the bounded queue change.
* In the revised 16-slot run, 175 posted within 60 seconds and all 499
  posted by 203.72 seconds. First result at 1.02 seconds. The four card
  counts were 125, 124, 125 and 125. Cooling paused new work for 83 seconds.
  All 900 live frames reaching the test sink came from the authorised sender.
  The 99th percentile input scheduling delay was 39 ms. This is not a
  microphone-to-PA latency measurement.
* In a separate warm eight-slot smoke test, the local reader took 0.44 s
  for a synthetic promise and 0.42 s for a battery question. Eight more
  copies of the question took 2.52 s. These samples do not establish
  noisy-room accuracy, multilingual accuracy or real speech throughput.

The burst checks eventual completion and source isolation. It misses the
one-minute target. Other software checks ran on the PC during the second
burst. The different cutoff and cooling settings prevent a direct speed
comparison. The default remains eight slots. Before deployment repeat
with 500 distinct recordings, realistic lengths and physical radios.

With the pilot environment, Windows David voice and local CUDA libraries
on PATH, rerun from the repository root. Use a dedicated test machine.

```powershell
$env:EDITH_TEST_STAGE_MODEL = "D:\EDITH\models\turbo-1"
$env:EDITH_STAGE_DEVICE = "cuda"
$env:EDITH_STAGE_COOLING = "1"
$env:EDITH_STAGE_BATCH = "16"
$env:EDITH_STAGE_BURST_TEST = "1"
uv run --project pilot --locked --extra trial python -m pytest -q -s pilot/tests/test_stage_burst.py
```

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
