# Edith Q&A for a room of 500

**Design target.** One room, 500 attendee badges, a separate host and a staff backup.
Each attendee can have one outstanding request at a time. Size one burst for all 500
pressing together, then test repeat bursts. The [two choices](LIVE-QA.md) stay on the
badge. The host opens Q&A, answers, then presses Next. No approval queue for the host.

## What happens when everyone presses

| Situation | What people experience | What the venue computer does |
| --- | --- | --- |
| 500 choose live | One sees **LIVE** in a free room. The other 499 see their places and can switch to the screen. | Order requests once, grant one mic and send each badge its own result. The queue holds IDs only. |
| 500 choose the screen | Everyone can record up to 20 seconds straight away. Each sees **Sending**, **Received**, then the wording to check. | Collect finished clips in small groups. Start processing the first as the rest arrive. Show eligible questions progressively. |
| One is live and 499 choose the screen | The room keeps hearing one voice. Screen recordings never play over the PA. | Give audio and Mute priority. Reduce background transfers if live packets start arriving late. |
| 20 ask the same thing | One question appears with, for example, “Aisha, Daniel, Mei and 17 others”. | Count distinct participants once, keep one actual question and notify all 20 when the host moves on. |

Even 500 uninterrupted 30-second mic turns would take 4 h 10 min before answers.
Use the remaining session time and observed time per answer to warn people early
with **Long wait · − Send to screen**. Never switch someone automatically. Keep
the current question still while the host answers. At Next alternate between a
live turn and the most requested eligible screen question, using the other side
when one is empty. Break ties by arrival. Keep **In the list**, **On screen** and
**Answered** distinct. Close with **Session ended** for anything left unanswered.

## Evidence and limits

**Phase 10.** [Faster local encoding and selective rechecks](../voice/bench/PHASE10.md)
retained the Phase 9 short-burst wording score. The final trial delivered
369 of 500 drafts in one minute and the last at 85.445 seconds. The
venue worker stays unchanged.

**Phase 9.** [Preserving bilingual questions](../voice/bench/PHASE9.md)
kept 470 of 500 marked phrases on repeated short recordings. Two runs
took 96.279 and 101.028 seconds. On 48 fresh scripts it matched the
original reader, missing six names and two numbers. No venue change.

**Phase 8.** [Confidence routing](../voice/bench/PHASE8.md) delivered all
500 short drafts in 54.702 seconds in an isolated test. It made 366 edits
compared with 307 for the original pair. Requiring agreement between
fast readers reduced this to 324 edits but took 94.708 seconds. Neither
policy qualifies for the venue yet.

**Phase 7.** [Batched Scicom v8 with the earlier pair for short speech](../voice/bench/PHASE7.md)
delivered all 500 private drafts in 54.390 to 56.362 seconds in three
tests with 400 long and 100 short recordings. The short questions kept
90 of 100 marked phrases in each run. With 500 short recordings, every
question used the slower pair. Only 175 met the deadline. These
are repeated fixtures on one PC. Keep the venue configuration unchanged.

**Phase 6.** [Splitting work across the CPU and GPU](../voice/bench/PHASE6.md)
finished in 56.545 seconds on a separate workload of 500 submissions
repeating 24 joined human recordings. The edit rate fell from 56.71%
with GPU recognition alone to 41.18% with the split. Keep the experiment
out of the live worker. This workload does not reproduce a noisy hall.

**Earlier transcription trial.** [Pretrained language detection with Small](../voice/bench/GUIDED.md)
delivered 500 completed private drafts in 58.570, 56.032 and 57.109 seconds.
All three tests used the same RTX 3060 and repeated 12 synthetic recordings.
The last two scored all 500 drafts against the scripts. Roughly 50 edits
per 100 reference units remain. Keep the existing venue reader and test
speaker diversity, room noise and critical wording before deployment.

**Accuracy follow-up.** [Distillation and selective second passes](../voice/bench/DISTILL.md)
reduced edits from 201 to 36 on 48 new short synthetic questions. The
existing paired reader made 30 edits. In a separate 500-client burst,
417 long clips needed the second pass and only 99 drafts reached the
speaker within a minute. The last took 245.206 seconds. Keep this
experiment out of the venue worker.

**One-minute update, 30 December 2026.** A [smaller-model experiment](../voice/bench/MINUTE.md)
reached all 500 private drafts in 59.371 and 59.429 seconds on the existing
PC. It retained 12 of 32 key phrases against 22 with the paired models.
Keep the fast settings in the benchmark. The time includes local uploads
and the private display. Physical Wi-Fi and automatic posting remain untested.

| Check | Result | What it establishes |
| --- | --- | --- |
| [Full-length intake regression](../voice/tests/test_voice.py), rerun 2026-12-29 | 500 × 20 s Opus, 25,873,500 bytes, peak 25 active, 475 initially deferred, 13.75 s to ingest | Local in-process API, generated tones, simulated permit expiry, restart and replay. The test uses a substitute transcriber. |
| [Batch 050](../voice/bench/LATENCY.md#processor-load-and-energy) | 11.669 s for all receipts, first completed draft at 2.253 s, 153 by 60 s, 250 by 95.480 s, 500 by 187.024 s | Separate loopback run with repeated synthetic speech, Malaysian Whisper and Scicom on the RTX 3060 PC. Thermal slowdown occurred. These were private drafts. |
| [Rolling submissions](../voice/bench/LATENCY.md#measured-from-individual-finish-times) | 500 over five minutes, 8.38 s to the private moderator view at p95 | Different test with WAV, timed from each finish. A useful normal-load check alongside the burst. |
| [Batch 047](FIELD.md) | 2.173 s from mic shutdown to a private draft | One physical badge on 0.46.0. Repeat on 0.52.0 in its case. |

No measurement above covers 500 radios, live amplification or automatic public
posting. The earlier [English-only run](../voice/bench/README.md) used different
weights. Use the full multilingual workload for sizing.

### How much capacity to reserve

- The synthetic burst contains 10,000 seconds of audio. At 51,747 bytes per clip
  it is 25.87 MB. At 10 Mbit/s of **delivered audio payload**, transfer alone
  takes at least 20.7 s. A 30 s intake target needs at least 6.90 Mbit/s.
  Measure end to end with receipts, retries, control and live audio running.
  Prevent a silent fallback to 500 uncompressed WAV files (about 320 MB).
- The measured PC averaged 500 / 187.024 ≈ **2.67 completed drafts/s** during that
  burst. For 500 drafts in a minute the minimum average is **8.33/s**. If the
  goal is a decision for every question in 60 s, reserve 5 s for preview and
  5 s for startup and final delivery. That leaves 50 s, or **10 questions/s**
  through transcription, screening and grouping. Aim for 12/s in a sustained
  worker test to leave room for variability. Treat these as targets.
- Keep the RTX 3060 and benchmark [scheduling and recognition](#transcription-on-one-gpu)
  separately. Recheck names, prices, negatives and missed words. A faster
  first guess is unsuitable for public posting. Adding worker threads to the
  same saturated GPU has already shown little gain.
- Upload and processing overlap. Measure time to the first useful question
  separately from the last decision. Grouping 500 requests into ten topics
  still needs 500 transcripts. If the AI falls behind, keep acknowledging
  saved audio and running live turns. Never send a backlog to a cloud service
  unless the event has explicitly enabled that path.

## Build on the local pilot

### 1. Keep all badges reachable before Open

Use the agenda to end discovery and stagger Wi-Fi joins before the talk.
Keep the display asleep when idle and the radio reachable during Q&A. Check
the ready count before Open and record any missing badges separately.
The [current bridge](../pilot/questions.py) connects afresh for each radio
command, waits 3.5 s between idle checks and usually polls every second in
an open window. The existing WebSocket connects the bridge to the local API.
This can miss a two-second opening target even on a quiet network.

Prototype one persistent authenticated control connection per badge to the
wired room service. Push a versioned Open and a session deadline. Acknowledge
and retry only missing devices. Reconnecting badges get current state without
chiming twice. Stagger five-second heartbeats (about 100/s for 500) and
reconnects. Mark missing devices disconnected after 15 s. Coalesce position
updates and send each badge only its own changes. Never send 500 copies of the
whole queue on each join. Keep Kube32 observing health independently.
Run the room with Kube32 stopped as a failure test. Monitor the oldest upload,
the oldest unprocessed question, late audio frames and connected badges by
access point on the staff screen. The host only needs the two question counts.
Defer updates, note sync and handbook generation during Q&A.

Use managed, wired access points and a dedicated badge network with at least
600 usable address leases, room for the host and no captive portal. Wire the
server, projector computer and audio output. [ESP32-S3 uses 2.4 GHz](https://www.espressif.com/en/products/socs/esp32-s3).
Start with 20 MHz channels and plan placement, power and reuse with the venue
using a [high-density survey](https://www.cisco.com/c/en/us/td/docs/wireless/controller/technotes/8-7/b_wireless_high_client_density_design_guide.html).
A separate network name still shares airtime. Verify per-radio association
limits, DHCP, channel use, retries and delay at occupied seats with guest Wi-Fi
active and one access point offline. Choose the AP count from those results.

### 2. Give the room one live voice

Use one room controller to order joins and commit a single current turn.
Deduplicate by session, participant and operation ID. Return the same place on
retry. A host retry of Next must advance the same turn only once. A speaker
finishing moves the room into **Answering**. Only Next frees it for another
question. If the room is idle, the controller starts the first eligible item
automatically. A delayed live request cannot interrupt a screen answer.
An unattended invitation expires after 10 s and follows the one
requeue rule in the [flow](LIVE-QA.md).

Show local feedback within 100 ms. Respect the [360 ms private-note gesture](../firmware/edith/README.md#batch-077--one-button-reminders)
before committing a single + to live. Bind the grant to the session, badge
and turn. Accept immediate start only for a fresh, unambiguous tap in a free
room. Require another tap after a wait, reconnect or stale response.

Give live audio its own authenticated media path and playback process. Test
20 ms frames of 16 kHz mono PCM first (256 kbit/s payload, 50 packets/s).
Compare streaming Opus if needed. Bound the playback buffer and drop late
frames. Never queue live audio behind a file transfer, browser redraw or AI
job. Mute cuts the PC output and clears buffered audio before acknowledging.
Reject old turns, expire on stream loss and restart muted. Keep a wired mic
available. The existing completed-file upload path cannot provide live sound.

### 3. Collect screen recordings without interrupting the room

Keep the [existing permit and receipt service](../voice/README.md). Each badge
stores one pending Opus clip, encrypted on microSD where available. Only say
**Saved on badge** after a verified write. Warn if the only copy is in memory.
Send a small ready message first. Schedule the oldest waiting clips fairly
across coverage areas. Start a test with 8 simultaneous transfers, increase
toward the existing global limit of 25 while live delay is stable, and halve
new admissions if late frames or missed control acknowledgements rise. Let
in-flight transfers finish. Test fixed limits of 8, 16 and 25 for comparison.
Release slots on commit or expiry. Retry with jitter and the same ID.

Keep FastAPI and the local SQLite WAL journal as the authority. Acknowledge
only after audio, receipt and queued work commit together. Match the assignment,
session, question ID and digest on retry. A lost reply returns the original
receipt. If the disk fills, stop issuing permits and keep pending copies.
Recover a crashed process from the journal. A lost disk can still lose a local
commit. If the event requires surviving total PC loss, replicate to a wired
standby before acknowledging, keep one writer, and test failover under load.

Separate the end of live turns from the last allowed recording start and
the last upload. At live close offer queued people **60 s** to start a screen
question. Announce the final recording deadline to badges. After that deadline
trial **120 s** of upload grace, including the last 20 s of recording. Today's
[dashboard](../voice/edith_voice/web/live.js) sets 45 s, leaving only 25 s for
a last-second full clip. The [API](../voice/edith_voice/api.py) supports up to
120 s. The current API blocks a new session in that room during grace.
Allow the old session to finish receiving its own clips if the host needs to
reopen sooner. Route by session ID and keep just one live turn for the room.
Test both deadlines on the bridge and firmware, including recovery.
Keep processing accepted clips after upload closes. Never move an expired clip
to another session. Tell the wearer explicitly if it could not be submitted.

### 4. Let the AI work while the host answers

1. Preload the multilingual models. Keep the existing five logical queues and
   run inference outside the API and audio processes. Start with one warmed
   batch worker. For extra machines, add an authenticated claim/result API
   with expiring jobs and reject stale results. Keep SQLite on the host.
2. Screen completed text for empty, unclear or abusive content. Give the badge
   a five-second preview starting when it displays the text. Honor Remove
   before publication. If screening fails or preview cannot be delivered,
   hold privately and report the reason. The host does no manual review.
3. Within this session, look up exact repeats first. Compute a multilingual
   embedding once per new wording and compare with cached representatives.
   Verify likely matches for intent, subject, numbers, conditions and negation.
   Keep uncertain matches separate. A single ordered grouping step prevents
   simultaneous identical questions creating several groups. Count each
   participant once per group and show only names approved at check-in.
4. Publish text and counts progressively. At Next record the answered group or
   live turn. Link late transcripts only to a confidently matched answered
   question. A muted or skipped turn never counts as answered. Keep live audio
   off the screen-recording path and out of private notes. A failed grouping
   model can fall back to exact repeats if the safety check still works.

## Transcription on one GPU

**Keep the host supplied with questions while the rest are being transcribed.**
The first completed draft, the first eligible screen question and the time
to finish the entire batch are three separate measurements.

| Stage | Design |
| --- | --- |
| Order at the door | Give each screen request a sequence number when the server sees it. Use that order for upload permits among finished clips. A badge still recording or reconnecting cannot block others. Live turns have their own queue. |
| Keep ownership | Use the existing unique session, badge and question key for retries. A hash map can track outstanding requests in memory. The journal is authoritative after a restart. |
| Select work | The [worker](../voice/edith_voice/worker.py) already claims the oldest eligible **receipt** across five hash shards. To respect earlier requests, order ready jobs by the saved request sequence, with a stable tie break. A stack would put the latest request first. A linked list alone would still need durable claims and recovery. |
| Feed the GPU | Use one warm model. The [batcher](../voice/edith_voice/batching.py) starts with up to two clips after 500 ms idle, then collects work for up to 60 ms per batch. A limit of 24 allows smaller batches. The 30 worker slots in this trial share the GPU. Five shards do not provide five GPU engines. |
| Overlap CPU work | While Whisper runs, prepare the next recordings and run the [second reader](../voice/edith_voice/rojak.py) on the CPU. Each recording has separate features, language detection, results and a claim token. |
| Release results | Complete each job independently. A slow first clip should never stall the whole screen. Use the earliest ready eligible question while the room is idle. Keep the question fixed during an answer. Exact wording lookup and cached semantic matches reduce repeated grouping work after transcription. |

The sequence at the door is a proposed change. The [current intake](../voice/edith_voice/api.py)
sets the receipt time when audio is stored. That means a person speaking
for 20 seconds may be processed after someone who started later and finished
in five seconds. Never wait for a disconnected badge to restore strict order.

### Local experiments on 30 December 2026

**Cost of the queue.** Three new temporary SQLite journals each started with
500 synthetic 51,747-byte payloads across all five shards. The current pool
of 30 workers claimed each once and wrote a matching placeholder result.
The runs took 8.014, 8.124 and 8.175 s. No audio decoding, model, preview,
network or browser ran. This isolates journal and scheduling work. It cannot
be subtracted directly from the 187.024 s result because processing overlaps.

**Test conditions for both speech trials.** Use the existing [Malaysian Whisper
and Scicom pair](../voice/bench/ASR.md) on the RTX 3060 PC, 30 job slots,
24 maximum GPU batch size, three CPU readers, shared audio preparation and
one thread each for OpenMP and OpenBLAS. Warm up with four clips. Submit
the pre-encoded Opus inputs directly to the reader pool, timing from submission
to the return of each final draft. Exclude upload, SQLite, model loading,
preview writes, filtering and screen updates. Each long set uses repeated
synthetic speech from the original 12 examples, about 18 seconds of source
speech per clip. Two runs per setting are exploratory. Do not extrapolate
these results into a 500-person deadline.

**First question alone.** Compare the normal idle start against immediately
sending the first input by itself, with no batching wait. In the solo trial
release the other 23 jobs when the GPU decoder starts that first batch.
Restore the 60 ms window for the following batches. Keep beam 5. Run in the
order normal, solo, solo, normal. The oldest input can finish second when
both are in the same batch, so track its own completion explicitly.

| Start | Oldest input in the two trials | Mean for oldest input | Mean for all 24 |
| --- | --- | --- | --- |
| Up to two (current) | 1.239 and 1.092 s | 1.17 s | 8.74 s |
| First alone | 1.160 and 1.297 s | 1.23 s | 8.78 s |

All 24 primary draft texts matched across the four runs. The solo variant
won once and lost once. Keep the current small first batch and overlap the
rest. To test the actual queue order in a future rehearsal, log the request
sequence, time ready, receipt, batch number and result time by anonymous ID.

**Cost of decoding.** With Faster-Whisper 1.2.1 and CTranslate2 4.9.5, change
only the [beam size](https://opennmt.net/CTranslate2/performance.html) for
batched generation. Beam 1 considers a single path, beam 5 keeps more
alternatives. Keep both local readers and normal confidence checks.

| Beam | Two runs of 36 long clips | Mean time | Mean first completed draft | Edits across 391 reference units | Required phrases retained |
| --- | --- | --- | --- | --- | --- |
| 5 (current) | 13.556 and 13.963 s | 13.76 s | 1.18 s | 56 | 22/32 |
| 1 (experiment) | 12.174 and 11.589 s | 11.88 s | 1.22 s | 58 | 22/32 |

Timing order was 5, 1, 1, 5. Beam 1 cut total time by about 14% in this small
test. It made two extra edits on the 12 held-out examples. The [20 phrase
checks](../voice/bench/phrase-checks.tsv) and [12 mixed clips](../voice/bench/rojak-references.txt)
had the same aggregate edits. Keep beam 5 as the default. Test beam 1 privately
with a second pass for uncertain clips, language switches and amounts. Measure
how many retries it triggers and how many errors the trigger misses.

**What to test next.** Keep the same 500 badges and compare simultaneous
finishes against submissions spread over five minutes with a closing rush.
If the event permits, accept screen questions quietly during the talk and
reserve the chime for live Q&A. Five hundred submissions in 300 s average
1.67/s. The [earlier rolling trial](../voice/bench/LATENCY.md#measured-from-individual-finish-times)
measured 8.38 s p95 to a private draft using WAV. Repeat with Opus and the
current worker, including the separate 500-at-once test. Opening earlier is
optional and does not change the agreed two-choice flow by default.

## Rehearsal and release

Pair these checks with [Q1–Q5](LIVE-QA.md#build-order). Use synthetic identities
and generated audio for load. Use consenting speakers for intelligibility.

| Trial | What to prove |
| --- | --- |
| One real badge first | Measure mouth-to-PA delay and feedback at useful room volume, including front-row seats. Repeat with 499 simulated screen requests and the actual GPU busy. Verify Mute and discarded late frames. Simulated traffic cannot prove airtime. |
| Software with 500 clients | Repeat all-live, all-screen and mixed bursts. Race a switch with a live call, double Next, lose acknowledgements and restart mid-transfer. Test a closing rush, multiple rounds over a full talk and a hot GPU. |
| Grouping and privacy | Try 500 unique questions, 500 versions of one question and labelled English, Malay and Mandarin pairs with differing amounts or intent. Check group counts, opted-out names, removal, private double-taps and late results. |
| 25, then 100 physical badges | Include adjacent talkers at 5–10 cm from their own mics, live PA spill, audience phones, screen bursts and an AP outage. Measure wrong voices, dropped words, power and reconnects. Adjust the transfer cap. |
| 500 physical badges in the hall | Repeat from occupied seats with the host, staff backup and Kube32 running. Test internet loss, late joins, radio outages and recovery. Verify each receipt against the original badge and each final disposition. |

**Proposed pass criteria, measured across repeated runs**

- In a healthy room, at least 475 of 500 badges light within 2 s of Open and
  all 500 within 5 s. Count missing badges. Require p95 local press feedback
  within 100 ms and confirmed queue position or grant within 2 s.
- Exactly one live source at most, zero private audio on the PA, no sustained
  feedback and p95 mouth-to-PA delay below 200 ms under load. Treat audible
  distraction reported by speakers as a failure even below that ceiling.
- All 500 valid full clips have one durable receipt each within 30 s of
  simultaneous finishes on a healthy network. In fault tests reconcile every
  attempt, with no lost acknowledgements that cause duplicate work, no lost
  acknowledged clips and no silent drops.
- First eligible screen question available within 10 s of finish in a burst of
  clear questions, including preview. Track p50, p95 and last decision. A
  one-minute decision for all 500 is a separate stretch target. Count real
  completions, rejections and unresolved items separately. Never count a
  private preview as a public result or meet the time target by dropping work.
- Fail a release for an unintended mic opening, incorrect attribution, private
  disclosure or a false merge on the labelled acceptance set. Record missed
  duplicates too. If the PA trial fails, use the wired mic and continue the
  screen trial independently.

### Repeat the existing software checks

From the repository root with the prepared Windows environments, run the
following commands in a fresh PowerShell session.

```powershell
$env:EDITH_VOICE_FULL_BURST = '1'
& .\voice\.venv\Scripts\python.exe -m pytest -qs 'voice/tests/test_voice.py::test_500_badges_offline_restart_and_progressive_moderation[limit-20s-opus]'
& .\pilot\.venv\Scripts\python.exe -B -m integration.scale 500
& .\pilot\.venv\Scripts\python.exe -B -m pytest -q pilot/tests/test_questions.py pilot/tests/test_interrupted_upload.py pilot/tests/test_wireless.py
```

The [room rehearsal](../integration/README.md#synthetic-room) recovered all
500 simulated badges after a partial outage and reconciled 500 distinct WAV
uploads after a service restart. The 39 focused tests passed. These runs
exercise the current pilot. The live path, host controls, automatic posting,
mixed-load test and physical room trials are still to build or run.
