# EDITH Q&A for 30–50 people

Start with one question. The organiser should be able to see who is ready,
start the round and answer the questions that appear. The wearer should
know when the mic is on, when it stops and whether the question arrived.

## Running a prepared room

Before handing the PC to the organiser, [prepare the venue](STAGE.md).
The event, badge assignments, Wi-Fi profiles and venue service must exist.
Load the speech model for the board and check the selected audio output
for the live mic. Keep the model on the PC. These steps are still separate
from opening the dashboard. The published Preview 1 installer predates
this workflow.

1. Open the current Windows build, paste the event's **Operator token**
   and choose **Connect to venue**. Keep the login off the projector.
   **Advanced** is for an older service requiring an event ID or a port
   other than 8781. The app checks only the configured stage on this PC.
2. Check **Badges**. Compare the ready count with the included badges.
   Open the list to look for a disconnected or incorrectly assigned badge.
   One connected badge is enough to rehearse. An absent participant does
   not block everyone else.
3. Choose **Question board** or **Live mic**, then **Start Q&A**.
   The invitation can be dismissed or ignored. There is no approval step.
4. On the board, press **Ask**, speak from 5–10 cm away and press **Finish**.
   The badge shows **Posted on the board** only after the PC confirms it.
   The card shows the assigned name. Matching questions share a card.
   At 60 seconds the mic stops. The wearer has 10 seconds to send or discard.
5. For live audio, the first request the PC accepts gets the mic. Others
   see their place and can leave. When called, press **Speak** within ten
   seconds or skip. **Finish** releases the mic. The host answers and presses
   **Next**. The live microphone does not wait for transcription.
6. **End Q&A** clears a settled board. If a question is still arriving,
   being processed or has changed since the last displayed update, the
   board stops admitting new requests. Read the last cards, then press
   **End Q&A** again. Keep the dashboard connected throughout. Losing
   the dashboard for six seconds closes the room. An individual disconnect
   discards that badge's pending work.

## What the PC rehearsal measured

On 2 January 2027, a Windows PC with an RTX 3060 12 GB ran the installed
local Faster-Whisper Turbo model, 16 CUDA slots and cooling protection.
These runs used synthetic English speech, three Windows voices and twelve
prompts. Clips were at most 16.6 seconds. No microphone, PA or radio was
used. The model and speech checks were unchanged. Raw badge audio now goes
straight into the local reader and the batcher waits less for more arrivals.
An open dashboard waits for changes in room counts, cards and controls,
checking locally every 25 ms for up to 750 ms per status request.

**One visible card** took 0.828 s from receipt of Finish on the PC to the
named card becoming visible in the React dashboard in Edge. This was one
automated observation with a loaded model. A repeated Finish produced one
card. Another test used a minute of audio with speech at both ends and
recovered both phrases.

The measurements below end at the server's posting acknowledgement. They
exclude speaking, badge transport and screen rendering. Each delay starts
at that person's Finish. Exact matches ignore case and punctuation.

| Simulated finishes | Posted | Median | 95th percentile | Slowest | Exact text |
| --- | ---: | ---: | ---: | ---: | ---: |
| One warm question | 1/1 | 0.375 s | — | 0.375 s | 1/1 |
| 30 in groups of five, two seconds apart | 30/30 | 1.422 s | 1.454 s | 1.454 s | 28/30 |
| 50 at once | 50/50 | 7.156 s | 12.688 s | 13.281 s | 47/50 |
| 50 spread over 30 seconds, ten overlapping voices | 50/50 | 0.547 s | 1.078 s | 1.204 s | 43/50 |
| Same mix, five quiet wearers 15 dB stronger | 50/50 | 0.563 s | 1.078 s | 1.266 s | 46/50 |

Before the changes, the warm question took 0.406 s. The 30-person and
50-person runs had 95th percentiles of 1.843 s and 14.125 s with the
same exact-match counts as the new non-overlapping runs. A separate
repeat with 2.09 s of cooling took up to 15.141 s for the 50-person burst.
Allow for variation between runs and different hardware.

**The main unresolved risk is speech attribution.** In the overlap test
three of five quiet wearers got the neighbour's sentence on their card.
Boosting only the intended speaker in those five input mixes removed all
three substitutions. That change represents a better microphone signal.
Turning up a recording after both voices have mixed does not reproduce it.
The badge cannot verify identity from one microphone. Even the cleaner
mix misheard words such as “mats” and “workshop”.

The packaged app test used a separate disposable event, real assignments
and a fixed transcript to isolate the operator workflow. It exercised the
token field, ready count, board selection, start, grouping, end and disconnect
for both 30 and 50 participants. Sending Finish three times per participant
produced one receipt each and a single shared question with the right count.
Separate local TCP tests exercised authenticated links, repeated live taps,
a dropped speaker and board submissions. No test combined 50 physical
badges, room acoustics and the PA.

## Reproduce privately

Use the locked pilot environment with the trial extra, the compiled
frontend and the local CUDA installation described in [STAGE.md](STAGE.md).
Set EDITH_TEST_STAGE_MODEL to the installed model directory. From the repository root run

```powershell
$env:EDITH_STAGE_DEVICE = "cuda"
$env:EDITH_STAGE_BATCH = "16"
$env:EDITH_STAGE_COOLING = "1"
$env:HF_HUB_OFFLINE = "1"
$env:EDITH_DISPLAY_TEST = "1"
$py = ".\pilot\.venv\Scripts\python.exe"
& $py -B -m pilot.bench.small_room --model $env:EDITH_TEST_STAGE_MODEL
& $py -B -m pilot.bench.small_room --model $env:EDITH_TEST_STAGE_MODEL --overlap
& $py -B -m pilot.bench.small_room --model $env:EDITH_TEST_STAGE_MODEL --closer
& $py -B -m pytest -q -s pilot/tests/test_programme_display.py pilot/tests/test_stage_speech.py
& $py -B -m pytest -q pilot/tests/test_small_room.py pilot/tests/test_network_rehearsal.py
```

For the packaged run, close any running EDITH windows, leave loopback port
8781 free and set EDITH_ROOM_EXE to the full path of the current staged
Windows executable. Run the following command in the same terminal.

```powershell
& $py -B -m pytest -q -s pilot/tests/test_packaged_room.py
```

## Before a public event

Start with one physical badge. Verify the name, Finish-to-screen delay,
live speaker output, mic cutoff and cancel. Then place one quiet speaker and one loud
speaker side by side with different questions. Test the 5–10 cm
prompt at realistic room volume. Treat a neighbour's words appearing under
a wearer's name as a failed rehearsal. Repeat with five badges, then 30
and 50 on the intended Wi-Fi and PA. Include late arrivals, simultaneous
taps, a missing badge, a lost connection and ending the board mid-question.
Keep these tests private until the room passes.
