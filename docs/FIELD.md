# Edith pilot checklist

**Promotion decision** — keep this build on the bench. Use synthetic event identities,
temporary credentials and a private test inbox. Advance one stage at a time.
The [architecture](EDITH.md) lists the target behaviour for each stage.

## Evidence to date

| Area | What passed | Still to prove |
| --- | --- | --- |
| Compact board | One Waveshare ESP32-S3-LCD-1.54 booted from the second slot. Original image recovery, readback, panel sleep and USB wake passed. Both physical keys registered. The IMU reported zero errors in the 30-second smoke test. The app found 8 MiB of PSRAM. | Battery-only runtime, enclosure ergonomics and repeatable recovery on other boards |
| Touch comparison | Separate ES3C28P target compiled. Host tests exercised touch debounce and panel timeout. | Display, touch, sleep current and wake latency on the actual board |
| Storage | Two enrolled devices recovered encrypted approvals from internal flash on reboot. One recovered an encrypted question from microSD after restart. The separate host journal survived 576 simulated interruptions over 64 write boundaries. | Power loss during NVS commit, flash rollback, hardware key protection and repeatable card operation on both units |
| Discovery | The laptop read rotating aliases. Two physical compact badges authenticated and stopped discovery in both directions. | Repeat with a third bystander, then two pairs. Measure range and power. |
| Meetings | Two physical badges with simulated button inputs exercised undo, durable BLE confirmation, reboot and signed USB sync against FastAPI. | Wearers comparing codes and pressing keys, unsupervised peer choice, revocation after restart and a policy for the 21-encounter limit |
| Check-in and contact email | Four synthetic guests, two agreed contacts, one cancelled pair, returns, replay, two consent-filtered CSVs and two messages in isolated Miniflare inboxes | Provisioning contact exchange keys, live provider configuration and retention enforcement |
| Matching | Offline ranking ran with 500 synthetic attendees. OpenAI and ticketing adapters used fixtures. | Human usefulness, event-specific strategy review, opt-in provider checks and delivery to each badge |
| Q&A | On 0.46.0 a physical Opus question reached the private speaker view in 2.173 s over venue Wi-Fi with local transcription. Both private views agreed and the projector stayed clear. Earlier checks recovered an encrypted clip across restart. | Repeated physical timing, noisy-room accuracy, transcript fidelity, simultaneous submissions and the separate badge HTTPS path |
| Fleet | Two badges passed signed Wi-Fi updates, restart and offline Bluetooth. The first rejected a bad signature and recovered automatically from a failed trial. Earlier checks covered seven sleep cycles per badge, independent rejoin, Lease expiry and controller restart. | Physical AP outage, address changes, full-day load, battery-side current and loss of power during an update |
| Scale | [Batch 028](../voice/bench/README.md) kept 500 simulated badges online through a closing burst. All 500 Opus uploads received receipts in 20.31 s with a peak of 25 in flight. Local GPU Whisper produced 500 reviewable results in 54.73 s. A separate restart test verified five shards and Upstash replay. Fleet outages were simulated at 25, 100 and 500 devices. | Venue Wi-Fi, noisy-room accuracy, real device retries, power use and Kube32 at scale |

## Batches 080–084 · One-badge software checks

The 0.52.0 firmware built with rollback enabled and synthetic enrollment.
Host checks exercised the capture wake signal, blocked wake-only presses,
the two-press timing matrix, agenda replacement and delayed reminders.
The [power audit](../firmware/edith/README.md#batch-080--idle-work-and-power)
describes a reduction in idle checks. Actual current and task timing need
the physical hardware.

The pilot checks a near spelling against the roster and independent context.
Tests covered conflicting names, new collisions, opt-outs, a 500-person
directory, grouped business reminders, Malaysian midnight, scoped test mail,
changed permissions and damaged inbox entries. The daily handbook is a
private local test message. See the [synthetic example](handbook-example.txt).

The [recovery drill](../integration/RECOVERY.md) interrupts sync, terminates
the disposable collector and restores venue, voice and note databases to
a separate directory. It also checks duplicate prevention, damaged snapshots
and wrong keys. Hardware outages and a live laptop handoff remain unverified.

During `integration.scale 500`, 375 simulated badges stayed online, 100
were offline and 25 were sleeping. All recovered the active session. The
restarted service reconciled 500 uploads across five queues. Private lists
matched the expected 800 contact entries and 100 cancellations. This checks
ownership and replay with fixture transcripts. It does not measure radio
capacity or the time to transcribe a live room.

## Batch 079 · A day on one badge

Run `uv --project pilot run --locked pytest -q pilot/tests/test_conference_day.py`.
The clock advances from 08:00 to 20:00 MYT. The pilot issues one synthetic
assignment, loads the agenda, accepts a moderated question, syncs two
offline reminders after the break and verifies return. It checks both the
projector and the closed assignment. Radio, buttons, card, speech recognition
and wipe proof use fixtures. The APIs, worker, notebook and databases run
locally. The twelve hours are virtual and give no battery measurement.

## Batch 078 · Preflight for the printed case

The 0.51.0 compact build passed with rollback enabled and a synthetic
identity. The question host test simulated 2,304 two-press patterns with
wireless Q&A visible. It sampled every 10 ms, varying the width of both
presses from 10 to 360 ms and their gap from 10 to 360 ms. Before the fix
1,014 patterns selected a room question. After the fix 660 selected a
private note, 1,644 were ignored and zero selected a question. Every
ignored pattern allowed a subsequent isolated question. This is a test
matrix, not a field error rate. A contact entirely between samples is
invisible to the firmware.

Audio host tests covered onset around the ring boundary, startup saturation,
silence and the maximum buffer length. Four synthetic notes passed through
the C audio policy, Opus, encrypted loopback sync and local Whisper. Each
kept five startup frames. For each note, the first two and last two words
matched a direct Opus-to-Whisper pass on the same input. Three guest links
were correct and one ambiguous name stayed unlinked. No questions or
contact exports were created.

**Physical check still open.** Compare one bare badge and the same badge
in the case with the same test card and a synthetic assignment. Starting
from sleep, repeat the same short phrase immediately after each double-tap.
Record missed starts, extra presses, lost words at either end and the
`note startup ms` diagnostics. Try one clean single tap and a double-tap
with wireless Q&A open using harmless test words. Verify both destinations
privately. Stop if a note reaches the room queue. The timings exclude
mechanical button travel and the debounce interval.

## Batches 073–077 · One-badge rehearsal

Compact 0.50.0 built with a synthetic unit identity. Host tests covered
single and double presses, debounce, long holds, a sleeping display, a
prompt change, clock rollover, cancellation and stopping without a second
wait. Tests also covered interrupted agenda loading, eight saved notes,
restarts, a missing card, a different wearer and an invalid receipt.
The firmware [screen preview](edith-077.png) uses a synthetic guest.

Four synthetic speech clips went through the badge Opus encoder, simulated
encrypted queue sync, local Faster-Whisper and an imported test roster.
Three matched the intended guest. The shared first name stayed unlinked.
The test produced zero questions and zero contact exports. Text fixtures
also exercised Malaysian names, mixed-language phrases, Chinese script
and verbatim follow-up hints. These checks do not measure room accuracy.

**Next physical trial** — use a test card, a synthetic assignment and the
printed case. Start with the display asleep. Double-tap **+**, say a short
reminder, tap **+** and verify **Saved / On badge**. Repeat at wireless
**Q&A Open** and verify the room queue stays empty. Test **−** cancellation.
Restart, reissue the same assignment and sync both saved notes. Check the
first and last words, the private links and the public screen. Time the
second press to the first captured syllable before relying on eyes-free use.

## Batch 072 · Private notes

The compact 0.47.0 firmware compiled with rollback enabled and a synthetic
unit identity. The host exercised the visible prompt, new physical press,
cancel, empty-transcript retry, RAM-only transfer and acknowledgement.
Normal room commands could neither retrieve nor acknowledge a private clip.

In a one-badge simulation, four synthetic English voice notes passed through
the host build of the badge Opus encoder, an encrypted loopback radio,
local Malaysian Faster-Whisper and an imported test roster with two Daniels.
The full name and company examples selected the intended person three times.
The first name alone stayed unlinked. The private preview held all four
transcripts, with zero questions and zero exported contacts. Clearing the
assignment removed the notes from the preview.

This is an initial functional check. Test the [private note trial](../pilot/README.md#private-notes)
on one enrolled badge before relying on the controls, radio timing or speech
recognition. Repeat with local names, mixed speech and room noise. Check
for wrong-person links as well as missed names. No badge was flashed for
this software test.

## Software rehearsals

**Decision after Batch 071** — keep the 25-person physical trial pending.
The software checks below used temporary identities, local databases, generated
audio and test inboxes. No badge was flashed or worn for these batches.

* **052–055 · Questions.** In the [staggered trial](../voice/bench/LATENCY.md#private-arrivals-during-the-talk),
  24 questions from 100 simulated online clients reached private drafts with
  a 1.522 s median wait. The closing group had eight questions. The
  [mixed-language test](../voice/bench/ASR.md) retained 8 of 12 new
  required phrases. The [overlap test](../voice/bench/acoustics.md)
  lost a target phrase with three competing clips. Keep the current models
  and gain. Suggestions for grouping questions stay private until a
  moderator acts. Repeat with consenting speakers and venue noise.
* **056–058 · Power and storage.** Host tests covered expired permits,
  interrupted uploads and replay. [Battery and board tools](../fleet/)
  can score paired trials. The 12-hour target, reserve, physical card
  recovery after power loss and choice of board still need measurements.
* **059–062 · Introductions.** The [meeting test](../firmware/edith/meeting/)
  used three simulated identities, both sync orders and a cancellation.
  The simulated bump only suggests a partner. Two approvals are required.
  Live BLE still needs a desk-issued pairing ticket. The compact badge
  can display an [authorised shortlist](../matches/) offline until restart.
  Recheck bystanders and storage limits on physical devices.
* **063–066 · Registration and delivery.** Sample CSV and Luma events
  reconciled after cancellations and restarts. A four-person rehearsal
  produced two private inbox previews, checked field permissions and
  retired the export. Review consent again before a live send and
  [retire obsolete handoffs](../cloud/README.md#retry-and-retention).
* **067–068 · Recovery.** A simulated radio outage and controller restart
  required fresh Kube32 reports. A [paused journal snapshot](../integration/RECOVERY.md)
  recovered accepted work and rebuilt notifications with a local Redis
  substitute. Test actual access points, update rollback and a separate
  standby machine before relying on this procedure.
* **069–071 · Room checks.** The [room rehearsal](../integration/README.md#synthetic-room)
  passed with 25, 100 and 500 synthetic guests. The largest run recovered
  500 distinct uploads after restart, verified all 500 returns, respected
  100 cancellations and checked 800 approved contact entries across
  500 private lists. No draft appeared on the projector. Each upload used
  generated audio with a known fixture transcript. This run provides no
  speech latency, coverage or battery evidence for a 500-person event.

Start with one badge on battery, then two wearers and a bystander. Rehearse
the [physical rollout](ROADMAP.md#physical-rollout) in order. Keep each
event private until every receipt, withdrawal and recipient reconciles.

## One badge first

The [live dashboard test](../voice/bench/README.md#live-dashboard-rehearsal)
uses synthetic badges, a local GPU and two browser pages. Repeat with a human
moderator and the venue projector before relying on its latency in a room.

The first pilot uses one compact unit, one test identity and one laptop. Work down
this list before starting a two-badge trial. The targets are proposed acceptance
criteria. Keep raw speech, transcripts and device identifiers private.

**Batch 027.** The new microphone selection policy rejected two steady-noise
samples previously accepted by the old policy. On eight generated mixes of
one speech clip with differing noise levels it retained the final phrase's
time interval. These are sample retention checks. They do not measure
transcription accuracy or isolate a competing speaker. A 15.34 s on-badge
trial selected input 2 with no clipping or USB retries. Both engines returned
text. They differed on the opening, which has no verified reference.
The [battery monitor](../firmware/edith/power/README.md) observed a rising
terminal voltage with the charging indication active. The initial connection
time is unknown. Battery runtime and powered-off retention remain open.

| Check | What to demonstrate | Current evidence |
| --- | --- | --- |
| Speech and controls | Ask ten different questions at normal and soft volume. Include names, numbers, acronyms and a brief pause. Compare the actual words and meaning. Reject silence, finish with PLUS, cancel with MINUS, and check the microphone stays off outside a question. | On 0.24.2 both local models got the numbers but missed a final acronym confirmed by the wearer. The 0.24.3 policy retained the end of all 18 simulated quiet endings. The wearer confirmed the ending of one 0.24.3 local transcript. The ten-question trial remains open. |
| Online speech | Run the [one-badge Agora trial](../voice/AGORA.md) with synthetic audio first. Confirm a complete final transcript, agent shutdown, offline recovery and a single moderation record before a live comparison. | Live Agora STT transcribed a 2.835 s synthetic question exactly, including its final acronym. The run took 8.5 s including startup, replay and shutdown. No agents remained active. The 20 s replay and outage tests ran offline. One wearer trial had no settled Agora caption and used the local fallback. A quiet 11.875 s synthetic clip returned zero updates before the replay level change and three final sentences with it. On 0.26.0 the same 16.02 s wearer clip reached both engines without a USB retry. Agora returned a final transcript in 19.39 s and local Whisper took 5.50 s. The transcripts differed on the opening and one phrase. A wider accuracy trial remains open. |
| Reliable handoff | Complete a 20-second clip with one lost block. Confirm a single matching receipt, no submission for corrupt audio and no duplicate after a lost reply. | The physical USB probe verified 640,044 bytes, including a separate run with one dropped chunk and just one block retry. End-to-end acknowledgement and corruption cases also have host coverage. |
| Storage and restart | On an expendable card, restart after **On card** and recover the correct clip and submission ID. | One physical badge recovered an Opus question in both 045 and 046. The second passed a synthetic journal restart on a replacement card. Its encrypted voice recovery still needs a physical test. |
| Venue independence | With one provisioned badge, open Q&A from a laptop on venue Wi-Fi, turn Wi-Fi off mid-upload, show offline status, reconnect and reconcile exactly once. Repeat with internet disconnected. | Dashboard control and a generated WAV passed on the local Wi-Fi bridge. Test a live retry on hardware. The separate USB-provisioned HTTPS path still needs physical TLS checks. |
| Daily wear | Test lift, pocket motion, keys, display timeout, loud rooms, low battery and safe shutdown. Measure battery-side draw across a representative 12-hour schedule with 20% reserve. | USB-powered display sleep and motion logs passed. Battery runtime is unmeasured. |
| Assignment and return | Provision one sample identity, verify the display, reconcile, wipe, reboot and reassign without carrying over any data. | Batch 036 recovered two synthetic approvals and verified both returns. Use synthetic data until the hardware credential is protected. |

**Batch 051.** The [optional cooling trial](../voice/bench/LATENCY.md#cooling-trial)
paused twice and resumed with 24 of 24 simulated questions accounted for.
The card ran cooler but used more measured energy. Leave the option off
by default. The [batch roadmap](ROADMAP.md) lists the next trials.

**Batch 050.** In the [processor load trial](../voice/bench/LATENCY.md#processor-load-and-energy),
one queue reader reduced idle database checks from 720 to 81 over five
seconds with 30 worker slots. With 500 simultaneous simulated submissions,
the private speaker screen showed 153 completed drafts within a minute.
All 500 appeared by 187.02 seconds. The graphics card slowed down under
sustained heat. Check cooling and whole-system power during a rehearsal
before planning repeated bursts.

**Batch 049.** In the [local transcription trial](../voice/bench/LATENCY.md#early-private-drafts)
the speaker saw the first provisional question after 1.99 seconds in a
500-client burst. Within a minute 160 were visible, including 149 completed
drafts. All 500 were ready for review after 226.89 seconds. All 500 clients
were online at the final check and the projector stayed clear. The trials
used generated audio on one laptop. Before enabling previews at an event,
check how speakers handle corrections and repeat the timing over venue Wi-Fi.

**Batch 048.** Two compact badges concurrently transferred one generated
640,044-byte test WAV each over USB with no retried blocks. Their checks
overlapped for 4.20 seconds. In a [two-badge voice trial](../pilot/README.md#two-badges-over-usb),
two successive questions in the same window produced separate confirmed
receipts. Both private views agreed with the journal and the projector
stayed clear. The first pair showed zero measured capture overlap.
A subsequent USB test confirmed that both badges could capture the same
person speaking at the same time. Independent competing voices remain untested.

In the [simulated private bursts](../voice/bench/LATENCY.md#concurrent-private-questions),
all 25 and all 100 long questions appeared on the speaker screen within
a minute. At 500 simultaneous questions, only 99 appeared in that time.
All 500 receipts were present by 14.54 seconds and all private drafts by
261.55 seconds. The final presence check passed after fixing a heartbeat
timing race. Wi-Fi capacity, competing speakers and sustained live use
remain open. The previous English-only throughput result uses a different
reader and workload.

**Batch 047.** One enrolled 0.46.0 badge completed the
[wireless timing rehearsal](../pilot/README.md#time-one-wireless-question).
An idle 640,044-byte microphone-off transfer verified in 2.91 seconds
before the prompt opened. A single spoken question then produced a
48,855-byte Opus clip, one receipt and one private draft on the first
attempt. Malaysian Whisper ran on an RTX 3060 alongside the local CPU
transducer. The speaker and moderator views matched the stored wording.
No text appeared on the projector.

| Observed milestone | Elapsed from the post-mic USB message |
| --- | ---: |
| Bridge saw the clip | 590 ms |
| Transfer finished at the bridge | 855 ms |
| Server receipt timestamp | 899 ms |
| Badge acknowledged the receipt | 1,060 ms |
| Speaker draft visible | **2,173 ms** |
| Moderator draft visible | **2,205 ms** |

Device preparation took 433 ms within the first interval. The worker
started 33 ms after the receipt timestamp, decoded for 1,195 ms and
the speaker view updated about 47 ms later. The acknowledgement and
transcription overlapped. Durations are rounded independently.

Separately, 12 sequential synthetic questions lasting 16.6–19.9 seconds
were encoded by the host build of the badge codec before the timer started.
The median simulated finish to speaker draft was 1.825 seconds, with a
maximum of 2.450 seconds. All 12 reached both private views within five
seconds. One used Whisper alone because the secondary reader had no
usable output. In an additional repeated-sentence check the secondary
reader's repetition filter triggered. The test now retains the available
draft and reports the missing reader just as the live worker does.

The physical start is a laptop observation of a USB diagnostic. Serial
delivery and host scheduling add uncertainty. The endpoints are visible
DOM text in local headless browsers. The pilot kept audio in memory.
This measures neither transcription accuracy nor time from a person's
last word to panel scanout. Repeat on multiple badges with durable
storage and contention before treating five seconds as a venue target.

**Batch 046.** Both compact badges accepted signed 0.46.0 images in
their inactive slots under USB supervision. The second lost its
confirmation reply. An independent signed boot inspection verified the
expected digest in a valid slot. The desk now requests this proof on
timeout. Host tests cover a missing reply, a lost grant and a mismatched
proof. Both badges passed check-in, stale grant rejection, return and
reassignment. Both finished empty with Wi-Fi off.

The same generated 20-second input produced 51,714 bytes in every run.
The first badge took 30.640 seconds to encode the complete buffer on
0.45.0 and 22.501 seconds on 0.46.0. The paced USB test supplied one
frame every 20 ms. Encoding left **2.521 seconds** after input on the
first badge and **2.528 seconds** on the second. The host encoder matched
the previous build byte for byte on 23 generated inputs. Battery impact
of the higher active clock remains unmeasured.

Two local wireless speech trials produced the following timings in
milliseconds after microphone teardown. These exclude upload,
transcription, moderation and display.

| Clip | Final encoding | Cleanup and hash | Card | Commit | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 207 | 38 | 242 | 56 | 543 |
| Second | 66 | 40 | 274 | 5 | 385 |

The first transfer had one matching receipt without evidence of a restart.
For the second, the desk verified the backup, withheld the fetch, then
reset the badge over USB. The first two polls timed out. The original
question reappeared with authenticated metadata after 8.828 seconds.
At **10.390 seconds** the badge confirmed one receipt for the original
49,239-byte Opus payload with the same session, question ID and digest.
Uptime confirmed a restart. The test used a 240-second question window
and 120 seconds of grace. It did not measure a battery power cut.

The bridge subsequently shortened its second timeout retry. Host tests
bound the staggered retry delays. Repeat on hardware with normal grace,
known good Wi-Fi and multiple restarts before claiming a sub-10-second
result. Keep DHCP reservations in place.

The second badge still timed out after its original card was reseated.
A replacement mounted, stored a synthetic receipt in the separate
`EDITH003` journal, replayed it across a confirmed USB restart and
reported a duplicate on the second append. The original failure remains
unisolated. No card was formatted.

**Batch 045.** One enrolled compact badge passed signed installation,
Kube32 trial boot and a 640,044-byte microphone-off transfer in 2.34 seconds.
The desk deliberately withheld the first audio fetch. After USB disconnect
and a confirmed restart, the badge rejoined its original address without a
new check-in or Wi-Fi command. The venue received **one** 41,814-byte Opus
question with the original session, ID and SHA-256. Verified return cleared
the assignment and radio. A separate USB test passed reassignment, a lost
return reply and revocation. The second badge's card initialization timed out
and it remained on its previous firmware.

Timing needs work. The bridge first saw the queued clip about 22 seconds
after preparation began. It recognized the recovered question roughly
77 seconds after boot, estimated from the badge uptime, and confirmed the
upload about a second later. Wi-Fi signal was weak during this run.
This was a supervised 240-second session with 120 seconds of upload grace.
Repeat under normal grace and log association, address acquisition, first
authenticated poll and SD read separately before drawing latency conclusions.

An encrypted loopback trial connected the compiled badge
question handlers, simulated NVS and a temporary card directory to the
pilot. After a simulated reset during a question, the bridge fetched the
original synthetic WAV during grace, confirmed the matching digest and
left one question at the venue. A second boot found no pending work.
Separate tests covered legacy references, a failed write while consuming
the profile, expired links, one-use credentials, the 90-second radio cap
and an interrupted recovery followed by desk return.

**Batch 044.** The Windows host ran the firmware's recovery code with mbedTLS,
temporary files and simulated flash. Test payloads of 46, 50,128 and 640,044
bytes survived two reopens with identical contents. The tests covered missing
media, a filename collision, short writes, failed sync, interrupted publication,
uncertain flash commits, changed keys and owners, modified ciphertext,
truncation, appended bytes and retirement with the card absent.

The local pilot and simulated badge recovered during grace without allocating
a permit for the card read. A separate lost-confirmation test reconciled after
expiry with one stored question and no repeat download. Another room,
unavailable session or mismatched receipt could not authorize an upload.
Physical FATFS, reset during a write, card removal, and battery cost still
need supervised tests. Use the [desk procedure](../pilot/README.md#recovering-a-question)
with a synthetic check-in. Confirm the ID and digest, repeat with no card,
then verify cancellation, signed return and reassignment.

**Batch 043.** We built the stock and two enrolled 0.43.0 images. The
[fixed-point encoder](../firmware/edith/audio/README.md#wireless-compression)
ran on Windows with synthetic PCM. The decoder returned the original sample
duration across packet boundaries, page boundaries and the 20-second limit.
On two generated speech samples, local Whisper returned the same text from
WAV and Ogg Opus. Two simulated encrypted radio links recovered from a partial
transfer and a lost acknowledgement during upload grace. Each original reached
private review once. Repeating approval produced one dashboard item.

The loopback burst used 500 pre-encoded 20-second questions, a 25-slot bridge
and a local voice server. Receipts took 20.41 seconds from simultaneous clip
announcements. Five lost acknowledgements required no second audio fetch.
After reopening SQLite we found 500 distinct digests across all five shards,
zero remaining permits and 25,857,000 audio bytes, down from 320,022,000 for
WAV. The time excludes recording, encoding, Wi-Fi airtime and transcription.

No new firmware was installed in this batch. Next, on one updated badge run
`Q OPUS probe` while idle, then check actual upload size and time with a
consented question. Compare the beginning and end against the spoken words.
Test discard while preparing, memory pressure, radio loss and battery draw.
No measurement here establishes 500-radio capacity or recovery after reboot.

**Batch 042.** An enrolled, USB-powered compact badge accepted signed
0.42.0, passed the Kube32 readiness gate and booted the new slot again.
The moderator opened [wireless Q&A](../pilot/README.md#wireless-qa) in a
browser. The badge entered the open state and the fleet view showed an
active voice link. No question appeared in the silent trial. A generated
20-second WAV (640,044 bytes) transferred from the badge in 2.61 seconds
on one attempt and matched the expected digest. USB supplied power, check-in,
Wi-Fi setup, a diagnostic read and return.

In the first speech trial the test listener stopped during recording.
We extended the bench listener through upload grace. The laptop lost the
test network in the next window and the badge returned to idle. Neither
attempt produced a receipt. A separate simulated radio sent 4.59 seconds
of synthetic speech over loopback. With the local GPU model already warm,
the transcript reached private review in 0.70 seconds. This excludes badge
capture and venue airtime. Automated tests cover a lost acknowledgement,
reconnection during grace, mismatched receipts and revoked assignments.
Both signed builds passed verification. The second badge stayed on 0.40.2
when the test network became unavailable before installation. Both badges
passed the USB return and reassignment tests and reported health to Kube32.
Physical speech delivery, simultaneous wireless prompts and a 500-radio
workload still need validation.

**Batch 041.** The [venue monitor](../pilot/README.md#venue-monitor) showed
two USB-powered 0.40.2 badges with synthetic assignments and real Kube32
Node and Lease updates. The dashboard matched voltage, charger, storage and
firmware, and counted zero voice links. With both still connected, the
operator stopped polling one badge. Only that badge went overdue and lost its
live readings. Fresh reports restored both. Both returns cleared the list.

A separate 500-assignment rehearsal used simulated Wi-Fi health and
voice state. The browser checks covered filters, pagination, phone width,
loss and recovery of the local service, and operator token rotation.
The API tests exercised real local voice control heartbeats, sleep,
credential expiry and event isolation. This batch used simulated voice links.

**Batch 040.** Both 16 MiB flash backups were checked before migration. On the
first badge, the 0.40.0 baseline and rollback bootloader passed USB readback.
A modified release signature inside a valid encrypted envelope left both slots
and the OTA selectors unchanged. A signed, private 0.40.1 test build reset
before acceptance. The bootloader marked it aborted. The 0.40.0 digest still
matched after an independent restart. The first badge then accepted 0.40.2
over Wi-Fi and passed a hard restart before the second badge was migrated.

Both units passed the 30-second Kube32 readiness check, flash readback and
[USB verification](../pilot/UPDATES.md) of 0.40.2 in slot 0 with 0.40.0
preserved in slot 1. Both passed synthetic issue, return and reassignment,
mutual Bluetooth authentication with the controller stopped, and a fresh
controller health check. The laptop rejoined its original network. These
were sequential, USB-powered trials. Power interruption during flash writes,
the 90-second timeout on hardware and large deployments remain untested.

**Batch 039.** A 24-hour simulation exercised 4,800 scheduled wake cycles
in the firmware timing policy across the 32-bit millisecond boundary.
A separate 16-hour synthetic trace exercised the private activity summary.
Neither run measured physical runtime. The test badges remained on USB.

The first two-badge trial exposed a silent connection after the first
successful rest. Both badges had local addresses, but reports were about
63 seconds apart. The 30-second Kube32 Leases expired. Version 0.39.1
keeps the receiver awake for a short window after a scheduled rejoin
and bounds recovery attempts before returning to modem sleep. The desk
allows two quick retries after a missed wake. An unavailable badge
cannot renew a Lease.

Both 0.39.1 applications passed flash readback and two serial wake cycles
each. Both panels returned to sleep in six seconds. Forced disconnects in
active mode recovered in 4.27 and 4.38 seconds including poll delay.

We then ran the [wireless activity trial](../firmware/edith/power/README.md#wireless-activity-trial)
for 132 seconds with 15-second rest and 30-second Leases. Each badge
delivered eight verified reports spanning about 124 seconds and seven
station restarts. The longest gap was 17.84 seconds. Both Nodes were
Ready at each 20-second check. Neither badge lit the panel or entered
fault backoff during the monitored interval. The Wi-Fi station ran for
15.3% and 15.2% of the respective spans, including joins and teardown.
These ratios describe station time under a quiet workload. Battery
current, battery savings and all-day reliability remain unmeasured.

**Batch 038.** Both enrolled 0.38.0 applications passed flash readback,
check-in and return. A [wireless session](../pilot/README.md#wireless-health)
on a shared 2.4 GHz network delivered encrypted health to the real host
control plane with both serial handles closed. Both badges ignored a wrong
key and a replay while answering fresh requests. The laptop and badges
had to be on the same reachable network. Receiving a DHCP address alone
did not prove connectivity.

We forced a station disconnect over USB on each badge in turn. The
next verified Kube32 report arrived in 6.0 and 5.9 seconds respectively,
including polling delays. The other badge answered during each outage.
One 15-second radio rest produced a 30-second Lease. That Node remained
Ready and reported again after 19.9 seconds. These are single bench
observations. They do not predict recovery time at a crowded venue.

With an absent access point, both badges alternated between retries
and sleep, authenticated each other over Bluetooth and stopped the
station at session expiry. The bench used USB power throughout. It
did not measure current, battery life or 500 physical devices.

**Batch 037.** Both compact boards passed firmware readback and reported
health over USB to the [local bridge](../pilot/README.md#kube32-health-monitor).
We built Kube32 host revision `98ce5b5` on Windows with Cygwin, OpenSSL,
loopback-only sockets, no embedded workloads and mDNS announcements disabled.
The controller rejected anonymous reads and cross-worker access. With one
heartbeat paused, that worker went Unknown after 15.5 seconds and the other
remained Ready. A separate test held one USB port open and verified automatic
recovery when released. With Kube32 stopped both badges authenticated over
BLE, then returned empty. Restarting the controller recovered the same two
Node UIDs. This tests a USB bridge and host control plane only.

The enrolled build grew by 468 flash bytes from 0.36.0 with the same static
RAM count. Reported free internal heap stayed flat for each badge during
the short polling trial. USB power prevents measuring the extra battery
drain here. The enrollment and return regression passed on both boards.

**Batch 036.** Two enrolled boards ran the [saved meeting trial](../pilot/README.md#saved-meetings)
with synthetic assignments and simulated switches. Undo left both queues empty.
With roles reversed, both screens reported **Saved** after the countdown.
Restarting both boards before sync preserved the approvals and cleared the names.
An initial USB timeout required reconnecting one badge. After adding one retry
to identification, the full trial passed without intervention. The desk
reissued one original assignment and the badge refused an empty-inventory
wipe. One signed receipt created a pending encounter. The second completed it.
Replaying both receipts left exactly one saved encounter. Both badges returned
empty. We restored and verified both regular 0.36.0 images. Each passed a fresh
check-in, lost reply, reassignment and verified return. The restart trial used
USB power after commit and had no SD card dependency.
Interrupting power during flash writes and filling all 21 slots remain untested
on hardware.

**Batch 035.** Two enrolled compact badges with synthetic assignments ran the
[meeting trial](../pilot/README.md#meeting-confirmation-and-undo) against a
local desk. A temporary bench build fed simulated button presses into the
normal debounce logic. Both devices used their own Bluetooth radios and
displays. Both reported **Undone** when either side cancelled, **Skipped**
when one declined and **Confirmed** after an uninterrupted 30-second undo
window. We restored the regular 0.35.0 images and verified both by readback.
Without any input both badges skipped the meeting after 30 seconds, stopped
Bluetooth and returned to an empty state. Two wearers still need to compare
the codes and press the physical keys. This trial stores no meeting history
and exports no contact details.

**Batch 034.** Both 0.34.0 firmware variants built. Portable C tests covered both
roles, incomplete exchanges, incorrect proofs, replay, timeout and minimum link
security. A separate host simulation fed discovery and security events into the
radio callbacks. The pilot test used two simulated USB endpoints against FastAPI.
The desk rejected a one-sided confirmation. Two physical badges subsequently
authenticated in 8.92 and 8.06 seconds with reversed roles on 0.34.0. The same
two trials on 0.35.0 took 4.03 and 3.64 seconds. Timings run from the USB start
command to the second peer verification report. Both radios stopped cleanly in
each run. These are individual bench observations. Range, power and coexistence
still need testing.

**Batch 033.** One enrolled 0.33.1 badge accepted two synthetic check-ins in the same
event. The first took 1.91 s from the desk issue command through verified readback.
The badge refused changed pixels, a stale grant and an unsigned clear. A lost wipe
reply left the venue slot occupied. A fresh attempt invalidated the old proof and
allowed the next guest to check in. A stale return could not clear that guest. The
venue accepted a verified return after revocation. A separate reboot of the assigned
badge and restart of the venue left the screen empty and the slot occupied. The same
unit completed a new return and check-in after recovery. The observer resumed after
both tests. This measures application behaviour on one development board. It gives
no assurance against physical flash extraction.

**Batch 032.** The laptop verified two signed assignments in separate test databases.
The same compact badge acknowledged drawing a Latin name and a Chinese name in 1.75 s
each, measured from the initial status check to active confirmation. It refused direct
replacement and accepted the next name after clearing. The second card stayed active
through a sleep interval and USB wake, then expired. A truncated transfer was rejected.
The final status was empty. Host renders verified the two layouts. Physical legibility
and a full return within a single event still need checking.

## Single-badge procedures

1. **One badge.** Verify physical PLUS and MINUS using USB `k` while idle. Follow the
   [voice bench protocol](../firmware/edith/question/README.md). Test quiet speech, normal
   speech, silence, cancel, an interrupted transfer and a second receipt request. Log
   duration, channel power, clipping flags, retry count and moderation outcome. No voice
   samples, transcripts or USB frame dumps belong in the repository.
2. **Real storage.** Use an expendable FAT test card. Probe with `j` first. Only after
   confirming the test location is unused, write the synthetic record with `t`. Reboot,
   verify one pending record with `j`, and confirm the next `t` reports a duplicate.
   Repeat with interrupted writes on disposable media. Stop on any lost committed record.

## After the one-badge checks pass

1. **Two, then four badges.** Bind signed temporary assignments and authenticate the
   exchange before passing identities to the meeting bridge. Pair two people outside the
   shortlist. Test mismatched codes, nearby bystanders, dropped acknowledgements,
   revocation, returns and replay. Only then try simultaneous dinks. Target at least
   95 of 100 intended matches within two seconds and zero wrong peers. Ambiguity must
   require manual confirmation. A single tap must never share contact details.
2. **Voice in a room.** Place the pilot behind a venue TLS endpoint with a matching
   hostname and pinned CA. Verify connection failure on a wrong CA, refusal of a
   revoked assignment, lease expiry, retry and teardown. Use four consenting speakers
   with different questions. Compare reference meaning, wrong speaker and elapsed
   time. Any cloud audio experiment needs separate consent and retention rules.
3. **Power and rollout.** Compare both boards on battery with the same light and task
   schedule. Integrate measured battery-side current using [fleet](../fleet/README.md).
   The first 1,000 mAh pack with 20% reserve allows 800 mAh. Verify 12 hours first. Require
   a successful rollback on a maintenance unit before updating any cohort.
4. **Venue trial.** Run 25, then 100, then 500 physical badges. For every run, track
   simultaneous associations, permit wait, upload and transcription latency, p95 and
   worst-case queue age, receipt counts, missed connections and battery reserve.
   Test internet loss separately from venue Wi-Fi loss. Reconcile returns and
   cancellations before finalising. Any wrong recipient, unaccounted receipt or
   failed wipe stops promotion.

## Data boundaries

The physical badge still displays a sample identity. The contact exchange test uses
an in-memory authenticated link. The badge holds one pending voice clip. A verified
wireless checkpoint can persist across reboot on 0.44.0.
The health bridge cannot restore a disconnected network. Keep live Luma,
OpenAI, Agora, Upstash, Cloudflare deployment and outbound email disabled during
local rehearsals. Apply short retention, access controls and verified deletion before
using attendee data.
