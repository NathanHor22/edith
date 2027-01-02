# Edith system design

*Even in denial I'm the hero.*

Start with the [current core specification](CORE.md) for the event journey,
wireless stage, system boundaries and release checks. The longer-term design
below includes earlier hardware and recorded-question experiments.

This is the target architecture. The [field checklist](FIELD.md) separates results on hardware
from simulations and remaining release tests. Batches identify areas of work. A later batch
number does not certify the earlier physical trials.

**What runs today.** The [compact badge](../firmware/edith/) displays a temporary name,
supports on-demand BLE discovery and runs [wireless Q&A](../pilot/README.md#wireless-qa). A [local pilot](../pilot/) hosts check-in,
voice admission and moderation. A [separate rehearsal](../integration/) runs the contact
flow through a local Cloudflare Worker using synthetic guests. The trusted laptop verifies
the signed assignment. An enrolled badge authenticates the venue's authorization for one
rendered name and lifetime. The venue verifies the device's return before reuse. The
[Bluetooth trial](../pilot/README.md#bluetooth-trial) authenticated one desk-selected
pair in both directions. The [meeting trial](../pilot/README.md#meeting-confirmation-and-undo)
offers a practice mode and a [durable mode](../pilot/README.md#saved-meetings).
The latter stores up to 21 encrypted approvals locally and syncs them by USB.
Protected persistent audio, hosted delivery and fleet adoption remain work for the pilot.

## What has to be true

The wearer should be able to forget about the badge until it helps. Someone they choose to meet
matters as much as a recommendation. A lost connection should cost time at most. A nearby stranger
must never receive contact details by accident.

These requirements determine where each decision belongs.

| Decision | Owner | Reason |
| --- | --- | --- |
| Wake, show identity, sense an impact, record a question | Badge | Needs immediate feedback with no network |
| Confirm a connection | Both badges | Each wearer controls their participation |
| Open Q&A, admit uploads, moderate questions | Venue computer | Works locally and controls radio load |
| Resolve identities, enforce consent, deliver personal emails | Event service | Can reconcile both devices and check revocations |
| Recommend introductions | Pre-event processing | Match quality should have no effect on pairing availability |
| Update firmware | Organiser on a maintenance network | A bad build must be contained before it reaches the fleet |

## System boundaries

```mermaid
flowchart TB
    T[CSV first, ticketing adapters later] --> C
    C[Cloudflare Workers · event service] --> D[(D1 · roster, consent, receipts, jobs)]
    C --> R[(Private R2 · files with expiry)]
    C --> Q[Queues · email ledger · Resend]
    C <--> A[Python · match ranking · OpenAI]
    C <-->|Signed event snapshot and deduplicated changes| V
    V[Venue laptop · FastAPI · SQLite journal] --> S[Five transcription shards]
    V -.->|Opaque references| U[Optional Upstash Redis Streams]
    U -.->|Wake workers| S
    S --> F[Local Faster-Whisper]
    F -.->|Local failure and event opt-in| G[Agora RTC and Real-Time STT]
    G -.-> M[Local speaker and moderation view]
    F --> M
    V <-->|Room control, permits and receipts on loopback| W[Room bridge]
    W <-->|Encrypted Q&A over Wi-Fi| B[Badge A]
    W <-->|Encrypted Q&A over Wi-Fi| P[Badge B]
    B <-->|Authenticated BLE, no Wi-Fi needed| P
    B -. signed health over Wi-Fi or USB .-> H[Edith desk bridge]
    P -. signed health over Wi-Fi or USB .-> H
    H -->|Worker credentials, Nodes and Leases over HTTPS| K[Kube32 on venue laptop]
```

One event is the unit of identity, permission, storage and deletion. Run a wired venue laptop on
an isolated network with managed access points. Keep an encrypted copy of its event snapshot and
journal on a standby host. Use one active writer at a time. Prove recovery before a live pilot.
The cloud is optional during an event once provisioning has finished.

## 1. Badge foundation

Use C, ESP-IDF and FreeRTOS. Keep the wearable policy testable on a computer. Hardware drivers own
sensor reads, display transfers, power and storage. Drivers report events. The application decides
what those events mean. Start with the compact board. Give the LCDWiki ES3C28P the same actions
through touch after the compact version passes. Never assume both boards have the same sensors.

| Part | First target | Design rule |
| --- | --- | --- |
| ESP32-S3 | 16 MB flash, 8 MB PSRAM | Two app slots with a known recovery path. Keep keys and small settings in encrypted NVS for production |
| ST7789 | 240 × 240, SPI | Draw on change, turn off backlight and sleep the panel after about six seconds |
| QMI8658 | Accelerometer over I²C | Detect a change in pose followed by a stable view. Suppress repeated wakes during motion. Provide a physical wake key |
| ES7210 | Two mic inputs, I²S capture | Power up on deliberate Q&A input only. Start with the cleaner channel and benchmark two-channel enhancement |
| microSD | FATFS on SDMMC | Store encrypted pending audio and recoverable logs. Never auto-format a card that fails to mount |
| BLE and Wi-Fi | Shared 2.4 GHz radio | Stagger BLE advertising, scan in short windows, boost briefly on interaction, schedule Wi-Fi association |

**Local receipts.** The two-generation [journal](../firmware/edith/README.md#test-journal)
syncs each body before its commit marker, replays complete entries and flags corruption.
The [meeting bridge](../firmware/edith/meeting/) reserves approval, confirmation and
revocation space for up to 21 encounters per assignment. This portable bridge and
the synthetic SD store remain separate from the [compact badge queue](../firmware/edith/src/outbox.c).
The latter uses encrypted internal NVS snapshots for up to 21 approvals. Reboot
after commit has been tested on both boards. Interrupted writes, protected unit
keys and post-save revocation remain open.

Test power loss at every write boundary, including compaction and acknowledgement. Reboot twice and
replay the same operations. Require all acknowledged records to survive, zero duplicate effects
and an explicit storage warning on full or damaged media. Measure boot time and bytes written.

**Power budget.** With the first iteration's nominal 1,000 mAh pack and 20% reserve,
allow 50 mA for 16 h or 66.67 mA for 12 h at the battery. These are planning limits. Measure idle,
view, discovery, recording and upload with USB charging disconnected. Record time in each state
and integrate measured current. Test both models at comparable readability. Panel sleep alone
does not establish MCU sleep or battery life. Measure motion-triggered wake, CPU scaling and
radio duty cycle separately. Keep the gyroscope, amplifier and unused radios off.

**Device states.** Boot checks the board and reports failures. A production badge with no assignment
shows check-in. An assigned badge defaults to sleeping with its event identity cached. Waking shows
identity, a pending introduction or an active question prompt. Pairing takes precedence over new
recommendations. Q&A requires a deliberate action. A reboot restores pending local work. A returned
badge may be reassigned only after verified reconciliation and removal of the previous event keys.
The first demo build uses a sample name and does not accept real registrations.

## 2. Meetings without a phone

**Suggested meeting.** Rotate opaque BLE identifiers. Preload the IDs needed for a bounded discovery
window and refresh them during sync. Show one introduction at a time when both badges opt in, a
shortlisted peer is consistently nearby and both are available. Start with three sightings within
eight seconds, a 15-minute cooldown on dismissed introductions and no repeat for confirmed meetings.
Use matching symbols and numbers as well as colour. Calibrate these settings in a crowd.

**Meet anyone.** Two people bring their badges together once. The impact opens a short BLE exchange.
Each side checks event membership, freshness, bilateral intent, relative timing and whether exactly
one peer fits. Compare local impact ages corrected for measured message delay, never raw device clocks.
The motion signal can be noisy. An isolated impact or Bluetooth proximity cannot create a connection.
The strict upright rule from the bench experiment is only a test setting.

Use NimBLE GATT with standard authenticated pairing and event-issued device credentials. Establish a
fresh session and derive one encounter ID from the exchange. Bind both receipts to the event, both
assignments, that ID, and the consent version. Require two independent approvals. If automatic dink
exchange is disabled, a sensor is absent, or candidates conflict, compare a name and a matching short
code and ask both wearers to confirm. Never silently select the strongest signal. A group of four
people connecting in pairs is the first collision test.

| State | Meaning | Failure behaviour |
| --- | --- | --- |
| Candidate | A nearby badge may be relevant | Expire silently. Save no meeting |
| Pending | Authenticated peer and partial approvals | Retry the same ID. Never show success for half an exchange |
| Saved | Both approvals persisted and acknowledged | Show the peer's name and offer undo for 30 seconds |
| Revoked | Either wearer cancels | Persist cancellation locally. It wins over earlier records arriving later |
| Reconciled | Backend verified receipts and eligibility | Export only the intersection of originally approved fields and current permissions |

Keep a small crash-safe journal for connection receipts even without an SD card. Use bounded storage
and explicit failure states. If a write fails, report that the connection is pending. Do not claim
success. No phone number, email, LinkedIn URL, recording or full roster belongs in an advertisement.
Do not record networking conversations.

## 3. Run an event end to end

**Registration.** Start with synthetic guests and CSV. Use the event and external guest ID as the
import key. Store delivery email separately from fields approved for sharing. Let each guest choose
which of their email address, phone number and LinkedIn profile to share. Collect name, role,
company, industry, current work, needs, offers, event goal and networking choices. Resolve duplicate
scans, refunds, swaps, late arrivals and lost badges explicitly. Add signed webhook adapters for Luma
or other providers only once this flow works without a ticketing account.

**Provisioning.** Bind one ticket to one badge assignment. Sign a versioned package with a minimal
display card, expiring event credentials, preferences, local schedule, two suggested speakers, up to
ten introductions and conversation starters. Provision at the venue. Keep private contact fields
server-side. Mark revoked assignments in the next event snapshot and reject invalid receipts at sync.
Offline devices cannot learn of a revocation instantly.

**Return and email.** Reconcile both confirmations and cancellations. Flag missing badges or conflicts
for staff. Hold disputed records until resolved. Preview each attendee's private list. When the organiser
finalises the event, send an individual email with approved details and optional CSV. Escape spreadsheet
formula prefixes and keep downloads private and expiring. Store a delivery key per event, recipient and
version. Use a test inbox until an event operator enables real delivery. Log counts and outcomes without
raw addresses or content. No ongoing CRM, cross-event profile, or annual recap is required.

**Cloud stack.** Workers with TypeScript and Hono, Access for organisers, D1 for relational records,
private R2 for files, Queues and Resend for delivery. Upstash Redis can cache rate limits. A cache loss
must not lose receipts or send duplicates. Set short retention periods with the organiser before collecting
data. A starting proposal is seven days for audio and 30 days for event records and exports. Purge local
copies, backups and cloud objects on schedule.

## 4. Useful introductions

Run on the backend before doors open. The [match compiler](../matches/) uses approved
catalog choices and deterministic reciprocal scoring. It excludes contact fields. It can
run without OpenAI, with optional Responses API wording for introductions. The original
Quipus strategy documents have not been verified against this implementation.

Evaluate structured extraction and embeddings separately if the catalog limits match quality.
Use needs/offer 30%, strategy 20%, commercial fit 15%, complementary
skills 15%, timing 10%, interests 5% and objectives 5%. Score the 124,750 potential pairs for 500
people locally. Apply consent and availability first. Balance exposure, rank both directions and
generate short, grounded introductions only for the final shortlist. Test usefulness with organisers
and attendees. Anyone eligible can still connect if a recommendation is missing or all AI calls fail.

## 5. Voice Q&A under load

The moderator opens a room in the browser. The [desk bridge](../pilot/README.md#wireless-qa)
follows that room's local control socket and forwards the remaining window over
authenticated Wi-Fi. USB is used at setup. Kube32 health runs separately. An unused
prompt closes after 15 seconds without renewal. A new PLUS press while the prompt
is visible starts one question. A second press, sustained silence after speech or
the 20-second limit ends capture. MINUS discards it before transfer.

The badge keeps one question in PSRAM. The [wireless encoder](../firmware/edith/audio/README.md#wireless-compression)
reads complete frames while the microphone is active. The badge retains
the original WAV until Opus succeeds. Cancellation and expiry apply during
capture and preparation. Only after microphone teardown and quality checks
can the completed payload be hashed, saved and announced. The desk gets
an upload permit, checks the clip, then relays the server's matching receipt. A question started
before closing can finish within the upload grace period. The [USB bench](../firmware/edith/question/)
and [provisioned HTTPS](../firmware/edith/venue_link/) paths remain available.
Firmware 0.44 can commit one encrypted wireless question to microSD and
pin its assignment in internal flash. Without a verified commit, power loss
still loses the clip. With 0.45 and `--recover`, the [desk](../pilot/README.md#recovering-a-question)
can reconcile automatically after one restart. The badge consumes the saved
network profile before association. The bridge verifies the assignment and
checks the original receipt first. Only the original session's remaining
upload time applies. Each retry reuses the same
payload and ID. The pilot validates compressed audio in its local process pool.
The [host rehearsal](FIELD.md) covers 500 transfers with the firmware codec.
Measure encoding time, receipt latency and battery use on real badges before
raising the physical pilot size. A fallback WAV still costs up to 640,044 bytes.

The following describes the event target.

1. A speaker opens a session locally for 60 seconds. Use a versioned room/session ID, deadline
   and policy for finishing an already-started question. Stagger Wi-Fi association before the session.
2. Press once to ask. Show a visible recording indicator and a 20-second countdown. Ask the wearer
   to hold the microphone 5–10 cm away. End on a second press, sustained silence after speech or
   the hard deadline. Cancel discards the recording. Weak speech prompts a retry.
3. Capture 16 kHz, 16-bit mono into a bounded buffer. Benchmark ESP-SR speech detection and
   verify 20 kbit/s Opus on target. Commit the clip, metadata and submission ID locally before requesting upload.
   If the card is unavailable, report volatile storage clearly or decline recording. Never claim
   that a recording will survive a power loss unless the write succeeded.
4. A local scheduler issues short-lived upload permits. Start with 25 across the whole room.
   Lease expiry releases abandoned capacity. Adjust based on measured airtime and queue age.
   On a durable acknowledgement, remove the local copy. Retry with jitter and the same ID.
   If the original session expires, explain the outcome and remove the clip according to policy.
5. FastAPI streams to a temporary file, checks size, format and integrity, persists the clip and
   records the audio and receipt together in SQLite. Workers claim work from five logical
   shards keyed by event, session, badge and submission ID. Optionally mirror opaque
   job references to [Upstash Redis Streams](../voice/bench/README.md).
   SQLite can rebuild the mirror. Throttle transcription separately from upload admission.
6. Run Faster-Whisper at the venue first. Only use Agora Real-Time STT after a local
   exception or an empty result, and only for opted-in events. A backlog alone never
   sends a question online.
   Preserve originals for moderators, group related questions with embeddings, show a
   representative question and an exact count, and update the speaker view progressively.
   Use OpenAI for approved language tasks such as matching and summaries. Enabling a
   language task must never authorize sending audio.

### One-badge Agora trial

**Implementation status.** The [venue worker and supervised USB check](../voice/AGORA.md)
support local Faster-Whisper with Agora fallback. The default check stays offline.
Each fallback uses a temporary headless Web SDK publisher. Each pool allows two
concurrent replays. Run the separate synthetic test before opting an event into online speech.
The OpenAI experiment stays off for this trial.

1. Keep one validated WAV and one question ID at the venue. Start with a synthetic
   question. A live test needs permission to send that new recording to Agora.
2. A venue worker joins an isolated RTC channel with temporary credentials. Start
   an [Agora transcription agent](https://docs.agora.io/en/api-reference/api-ref/speech-to-text/join)
   subscribed to that publisher only. Wait for a running agent before playing the
   first frame. Publish the clip at its recorded rate from the venue computer.
   The badge has no Agora keys and sends no live audio stream.
3. Bind final transcript segments to the channel, publisher, attempt and question
   ID. Wait for the last result before teardown. Bound the wait, stop the agent and
   leave the channel on success, timeout or cancellation. See the
   [agent lifecycle](https://docs.agora.io/en/realtime-media/speech-to-text/get-started/quickstart).
4. Check that good local results make zero online requests. Simulate empty text
   and a local failure on synthetic speech to exercise fallback. If both fail,
   retry the original job within its budget. A late callback must never duplicate
   or overwrite the result.
5. Measure the plain STT path first. Evaluate AI Noise Suppression and Speaker Lock
   separately if the selected SDK and replay route support them. Verify the
   intended speaker is retained before enabling either feature.

### Capacity targets

At the limit, 500 × 20 seconds is 10,000 seconds of speech. The 0.43.0 host test
measured 51,714 bytes per full Opus clip including headers, or 25,857,000 bytes for
500. At sustained application throughput of 10 Mbps this takes at least 20.69 seconds.
The same payload in WAV takes 256.02 seconds. Neither estimate covers radio contention,
encoding or moderation.
Clearing that speech in 60 seconds requires about 167× aggregate real-time inference. Benchmark the
actual laptop, provider quotas and access points. Never advertise capacity from a simulation alone.

## 6. Records, APIs and recovery

| Store | Key records and constraints |
| --- | --- |
| D1 | Events, registrants, consent revisions, device assignments, profiles, matches, sessions, verified receipts, revocations, exports and email jobs. All lookups include the event |
| Badge | Short-lived credentials, schedule, recommendations, pending receipts, cancellations and clips. Retain pending items until acknowledged |
| Venue | Cached snapshot, assignment log, sessions, upload leases, durable audio receipts, transcripts, moderation and sync outbox |
| R2 | Private event assets, optional retained clips and individual exports. Opaque object names with expiry |

Start with versioned HTTP contracts. Authenticate devices individually over TLS, pin the venue trust
anchor during provisioning, scope staff permissions by event and rotate credentials between events.
All mutating requests carry an operation ID. Reusing an ID with different content is a conflict.

| Operation | Interface | Success condition |
| --- | --- | --- |
| Assign | `POST /v1/events/{event}/assignments` | Ticket and device are each bound once. Client receives a signed package |
| Reconcile | `POST /v1/events/{event}/receipts` | Per-record durable acknowledgement, including repeats and cancellations |
| Session control | `WS /v1/events/{event}/control` | Reconnect with a cursor and recover current session state |
| Admit / transfer | `POST /v1/sessions/{id}/permits`, `PUT /v1/questions/{id}/audio` | Valid lease or existing durable receipt |
| Return | `POST /v1/events/{event}/assignments/{id}/return` | All pending records accounted for, wipe verified before reuse |
| Finalise | `POST /v1/events/{event}/finalise` | Freeze approved results and enqueue one job per recipient and version |

**Failure tests**

| Failure | Expected result |
| --- | --- |
| Internet lost | Local check-in from snapshot, BLE, local Q&A and transcription continue. Email waits for sync |
| Venue Wi-Fi or laptop lost | BLE meetings continue. Keep unfinished work locally. Pause new live sessions. Restore from the journal |
| Badge out of range | While actively connected, heartbeat every 5 s, mark offline after 15 s, show disconnected, rejoin with current session state. Treat 30 m as a coverage target |
| Planned radio sleep | Suppress offline alarms until next expected wake. Never reboot a healthy sleeping worker |
| Bad SD card or power interruption | Recover only complete records. Preserve pending IDs. Flag any unreadable storage |
| Queue failure or partial upload | Rebuild from receipts, retry safely and reject expired leases |
| Kube32 lost | Badge firmware and local venue services continue. Management resumes on reconnect |
| Lost device | Revoke assignment, reconcile surviving signed evidence and hold unresolved contacts for staff review |

**Fleet status at Batch 041.** The [live bridge](../pilot/README.md#kube32-health-monitor)
represents each enrolled badge as a separate cordoned Kube32 worker. It authenticates
a fresh USB or [wireless report](../pilot/README.md#wireless-health) before updating
that Node. The five-second poll uses a 15-second Lease in active mode. The optional
radio rest interval extends that Lease. [Private activity traces](../firmware/edith/power/README.md#wireless-activity-trial)
measure Wi-Fi station time, display demand, reconnections and report gaps.
The optional [venue monitor](../pilot/README.md#venue-monitor) reads the latest
successful Kube32 reports locally. The event operator sees only current assignments.
Opening another tab adds no device or controller traffic. Q&A readiness comes
from the separate authenticated voice control heartbeat.
The badge runs Edith. The laptop runs the Kube32 host control plane and the bridge.
Workers are cordoned and run no pods. The [offline tools](../fleet/README.md)
still inspect saved evidence. The meeting queue, BLE decisions, USB return and venue
reconciliation are independent of the controller. The desk still selects each pair.

[Supervised updates](../pilot/UPDATES.md) use an explicit list of returned badges.
Each badge checks its own signed Wi-Fi image before writing its inactive slot.
USB authorizes the transfer and confirms the exact trial image after 30 seconds
of healthy reports through Kube32. A reset before confirmation rolls back the
trial. Health monitoring and Git pushes cannot initiate an update.

Next measure RAM, wake time and battery-side current across a full event against
a build without the worker. Check DHCP reservations and client isolation at the venue.
At one device per 30-second readiness check, 500 checks alone take 4 h 10 min.
Pre-stage updates. Freeze deployments during live sessions. Consider ESP-NOW for short emergency
messages only after the main recovery path works. No extra relay badges are required for V1.

## 7. Build and release sequence

Use the [current roadmap](ROADMAP.md) for Batch 051 onward. The phase
table below records the earlier breakdown and its acceptance criteria.

Each batch has a testable outcome. Keep the last working image and its flash layout. Build fresh,
run host tests, verify the target and image hash, then test one unit. Record evidence and known gaps
before promoting the same build. A Git push never triggers a fleet update.

| Phase | Batches | Release evidence |
| --- | --- | --- |
| Wearable | 01 motion experiment, 02 Edith identity and wake, 03 local journal, 04 touchscreen comparison | Boots untethered, shows identity on lift or key, sleeps after viewing, survives interrupted writes. Measure battery draw on both variants |
| Pairing | 05 BLE discovery, 06 bilateral manual exchange, 07 dink, 08 collision handling, 09 undo and recovery | Two people outside the shortlist can connect offline. Try 100 intentional connections, target 95 within two seconds, zero wrong peers. Test simultaneous pairs, bystanders and reversed sync order |
| Small event | 10 local server, 11 assignment and sync, 12 cloud sync, 13 CSV import, 14 test delivery | Four people check in, meet, undo, go offline, return devices and receive exactly the permitted contact lists in test inboxes |
| Fleet | 15 Kube32 pilot, 16 rollback, 17 power trials | Bad update rolls back on a canary, intentional sleep survives network loss, 12 h minimum with reserve and a 16 h target |
| Intelligence | 18 profiles, 19 ranking, 20 introductions | Evaluate synthetic roster first. Verify every displayed claim, recommendation distribution, opt-outs and offline fallback |
| Voice | 21 capture, 22 quality and compression, 23 scheduler, 24 transcription, 25 clustering, 26 noisy-room trial | Four simultaneous distinct questions, then repeated trials. Target 95% meaning retained, under 1% wrong speaker, no missing or duplicate acknowledged submissions |
| Live integration | After the small-event flow works | Connect a ticketing sandbox, replay duplicate and out-of-order webhooks, test revocations and compare with CSV results |
| Venue scale | [028 simulated burst](../voice/bench/README.md), 029 protected badge audio and recovery, then 25, 100 and 500 physical units | Check radio association, discovery time, wrong-peer rate, battery reserve, queue age, transcript latency and full return reconciliation under outage and recovery |

Stop promotion on wrong-recipient disclosure, a lost acknowledged record, failed rollback or a
device that cannot be reassigned safely. Single-badge tap accuracy is a diagnostic. The decision to
ship a dink depends on the two-badge test. Manual confirmation must work before enabling dinks.

## Engineering references

- [Waveshare board and pin assignments](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54)
- [ESP-IDF OTA and rollback](https://docs.espressif.com/projects/esp-idf/en/v5.5.3/esp32s3/api-reference/system/ota.html)
- [ESP32-S3 radio coexistence](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/coexist.html)
- [Kube32 rollout behaviour](https://github.com/NathanHor22/kube32-test-re-version-5/blob/main/docs/firmware-updates.md)
- [Cloudflare Queues delivery guarantees](https://developers.cloudflare.com/queues/reference/delivery-guarantees/)
