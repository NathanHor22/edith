# EDITH internal rehearsal · 2 January 2027

Compact firmware 0.60.0 and the current Windows source are for private tests.
The GitHub installer predates these changes. No badge was flashed during this run.

## What the badge does

A lift shows the current session, or the next one if the talk has not begun.
**Back** from the first card shows the name. **Next** stops at the last card.
A glance lasts six seconds and a deliberate browse lasts fifteen. The badge
keeps the last complete agenda in RAM through a disconnect. Its battery
percentage is an estimate from voltage. A green underline indicates charging.
The estimate needs calibration on the 1,000 mAh cell.

The organiser chooses **Live mic** or **Question board** before opening the
room. The choice also applies to the speaker's Q&A button. Both modes let
attendees ignore the invitation or choose **Dismiss**. The first valid
request to reach the controller wins the live microphone. Repeated requests
while waiting retain one place. Both modes have a one-minute mic limit.
The [stage guide](STAGE.md) covers the remaining controls.

## Networking without a button

The local venue service needs current assignments, a signed Wi-Fi profile per
badge, an active viewer, a running break and matching networking consent.
Mark a networking slot as a break. Text import recognises Networking and
Mixer. A registration line, an ended break and an open Q&A do not qualify.

1. The desk sends a short-lived alias over each authenticated stage link.
   Leases renew every five seconds and expire after twelve. The service
   changes aliases after two minutes. BLE advertisements contain no names.
2. In each five-second window the badge looks for three readings at least
   150 ms apart. A candidate needs a mean signal of at least -60 dBm and
   a lead of at least 6 dB over the nearest competing signal. Crowded
   windows with more than 24 distinct strong signals are discarded.
3. The desk requires fresh reports from both sides. After three reciprocal
   windows a one-use hint can reveal a previously authorised introduction
   on a badge with a signed shortlist. The wearer can ignore it. A suggestion
   has a fifteen-minute cooldown. These thresholds are initial test settings.
4. After at least thirty seconds and six reciprocal windows the PC can save
   an event-scoped nearby pair. SQLite keeps pseudonymous pairs and first
   and last times, with seven-day expiry. Repeated proximity updates one
   pair. A radio outage drops unconfirmed samples. A new link starts fresh.
5. When personal review is enabled, a current device credential can read its
   own nearby list. Presence never creates a contact, a recording, a promise,
   or an entry in a contact export. Signed meetings still have the separate
   21-approval limit. The optional conversation trial still requires an
   authenticated pair, both choices and both visible indicators. Its private
   JSON and CSV exports group confirmed items by local confirmation date.

The field-specific profile parser uses catalog phrases. A complementary
offer can now qualify a peer even when the provider has no matching request.
The system cannot distinguish all queues, groups and conversations from RSSI.

## Results

| Exercise | Observed result |
| --- | --- |
| ESP32-S3 release compilation with a synthetic enrolment header | 71,972 bytes static RAM and 1,564,553 bytes flash. Host checks included 576 simulated journal power cuts. |
| Six and 500 local TCP clients | Real encrypted loopback sockets handled break observations, repeated joins, loss of the live speaker, reconnection and named submissions. The reader and PA were test doubles. |
| In-memory proximity rehearsal | 500 simulated badges yielded 250 intended pairs. Duplicate, stale, asymmetric, switching and ambiguous inputs had separate negative tests. |
| Agenda and fleet | The built React UI passed mode changes, named cards, speaker overrun, reconnect status and a 500-entry interactive fleet grid. The grid follows check-in order. It shows no physical location. |
| Native Windows sample | The staged Rust/Tauri build and bundled Python service passed remove, restore, agenda, both Q&A modes, End and Exit through Windows UI Automation. |
| Recovery | Local 25, 100 and 500 attendee fixtures passed. In the largest run 375 online, 100 offline and 25 sleeping clients recovered. The completed-file pipeline reconciled 500 uploads after restart. The live stage keeps pending audio in memory only. |
| Local delivery emulator | Replayed test submissions, checked recipient separation and consent-filtered CSV files, then cleared simulated inboxes. No real email was sent. |

### Local transcription run

An RTX 3060 12 GB ran the installed Faster-Whisper turbo model with sixteen
slots and temperature protection enabled. Windows speech synthesis supplied
four English questions, repeated 125 times each. Clips were 3.78 to 4.12
seconds long. All 500 jobs were decoded independently. The test starts the
processing clock when the completed clips are submitted.

| Metric | Result |
| --- | ---: |
| First posted card | 0.84 s |
| Posted by 60 s | 172 / 500 |
| Last post | 201.33 s |
| Time paused for cooling | 75.5 s |
| Failed posts | 0 |
| PA frames emitted in board mode | 0 |

The four cards had the expected wording and 125 distinct assigned names
each. A separate one-minute synthetic clip retained speech at both ends.
The processing target of 500 questions in one minute remains unmet. This
workload gives no estimate of word accuracy across accents or real rooms.

## Repeat the two scale checks

Run from the repository root with the pilot environment. The loopback test
uses only this computer. The GPU test requires the installed model,
CUDA libraries and Windows David voice described in the [stage guide](STAGE.md).

```powershell
$env:EDITH_LOOPBACK_500 = "1"
& .\pilot\.venv\Scripts\python.exe -B -m pytest -q pilot/tests/test_network_rehearsal.py
$env:EDITH_STAGE_DEVICE = "cuda"
$env:EDITH_STAGE_BATCH = "16"
$env:EDITH_STAGE_COOLING = "1"
$env:EDITH_STAGE_BURST_TEST = "1"
& .\pilot\.venv\Scripts\python.exe -B -m pytest -q -s "pilot/tests/test_stage_burst.py::test_mixed_gpu_burst[named-board]"
```

Set EDITH_TEST_STAGE_MODEL to the installed model directory first.
The separate GPU run covered the named board and local speech checks.
The optional legacy mixed-mode GPU burst was not repeated. The voice suite
skipped five checks requiring a staged Agora SDK, CUDA test environment
or ONNX. The dedicated USB fixture was deliberately left out.

## Before use at an event

Rehearse privately with six physical badges after the software review.
Check readability, radio coexistence, missed or false encounters, battery
drain, reassignment, speech overlap and PA feedback. Keep named board tests
on synthetic identities until the [bystander issue](REHEARSAL-2027-01-02.md)
is resolved. Check a real venue network before increasing radio count.
The current stage sends raw mono PCM. Five hundred simultaneous streams
would require 128 Mbit/s of audio payload alone. A local socket test
cannot qualify that network or establish supported attendance.
