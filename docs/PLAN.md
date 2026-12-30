# Persephone build plan

27 December 2026. Replaces the architecture in System Spec v1.1 where the two disagree. Dashboard visual design is out of scope for now.

**The rule for every decision here:** if something can be handled by the server or before the event, the attendee never sees it.

## 1. What people actually do

| Who | What they do | What they never deal with |
| --- | --- | --- |
| Attendee | Press the middle button or tap the screen once to ask. Repeat to finish early. Likely meetings save on separation with an option to undo. | App, login, Wi-Fi, pairing, typing, retries |
| Speaker / host | Press **Open Q&A**, read grouped questions, mark them answered | Uploads, transcription, moderation queues |
| Organiser | Upload the attendee CSV, scan a badge at check-in, scan it again on return | Matching, provisioning, firmware, reports |

The attendee's whole experience after the event is one email with their spreadsheet.

## 2. What changes from spec v1.1, and why

**Prototype decision.** Compare the current 1.54-inch Waveshare non-touch unit with the 2.8-inch LCDWiki ES3C28P touchscreen. Start with the Waveshare for wearability. Use the [paired trial](BOARD-TRIAL.md) and [battery calculator](http://127.0.0.1:8783/battery) to decide on measured runtime, voice quality and ease of use. Keep the installed Quipus images intact during planning.

On 27 December 2026, COM13 reported Quipus 0.15.23 on a Waveshare ESP32-S3-LCD-1.54. It enabled ES7210 stereo capture but used MIC1 for the mono stream. This supersedes the earlier comparison with the ZHENGCHEN board. COM9 matched the Quipus V2 LCDWiki hardware record and ran Quipus 0.9.6. Both units reported 8 MB PSRAM, 16 MB flash configuration and microSD mount timeouts. Verify card write and readback on each. The charging status and active wake detector observed on COM13 cannot establish Persephone battery life.

| Spec v1.1 | Now | Why |
| --- | --- | --- |
| Reuse an existing board configuration | **One Persephone application with two board profiles** | Map a short click or a tap to the same action. Share the Q&A, BLE, storage and sync rules. Isolate display, input, power and microphone drivers. |
| Kube32 manages the badges | **Not in V1.** The server handles updates and health | Kube32 is not an add-on. It is a complete firmware that would replace ours. Its S3 build has Bluetooth turned off, it has no profile for this board, and I found no evidence of it running at hundreds of boards. |
| Agora first, Whisper as fallback | **Local Whisper first**, Agora optional | Works without venue internet. Our Agora path replays clips in real time, so a 20-second question takes at least 20 seconds. |
| Speaker Lock isolates the wearer | **Close microphone and low gain**, Speaker Lock as a later experiment | It belongs to Agora's Conversational AI agent product, not the speech-to-text path we have. It also locks onto the first clear voice, which may be a neighbour. |
| microSD for storage | **Persistent local queue** | Support microSD and a bounded internal flash queue where partition space allows. Check capacity at boot and before recording. PSRAM alone cannot preserve a recording across a power loss. |
| 10 compatible people per badge | **30** | Cards are tiny. With 10 matches among 500 people, many attendees may never pass one during a break. |
| API on Vercel, data in Supabase | **Venue FastAPI, Postgres and Redis Streams** | The venue can accept and transcribe questions offline. An asynchronous relay uses Upstash Redis for eligible cloud overflow. |

## 3. System design

```mermaid
flowchart LR
  subgraph Before["Before the event (cloud or your PC)"]
    CSV[Attendee CSV] --> PREP[Match people and write cards]
  end
  subgraph Venue["Venue (no internet needed)"]
    B1[Badge] <-- "Bluetooth: introductions" --> B2[Badge]
    B1 <-- "WebSocket: commands, heartbeat" --> API[FastAPI server]
    B1 -- "HTTPS: audio, meetings" --> API
    API <--> DB[(Postgres + local disk)]
    DB --> R[Local Redis Streams via outbox]
    R --> W[Whisper GPU workers]
    W --> DB
    DB --> G[Group by round] --> HOST
    API --> HOST[Host screen]
  end
  subgraph Cloud["Optional overflow when connected and authorised"]
    RELAY[Outbound sync] --> U[Upstash Redis Streams]
    U --> CW[Cloud transcription workers]
    CW --> RESULT[Private results]
  end
  DB -.-> RELAY
  RESULT -.-> RELAY
  RELAY -.-> DB
  subgraph After["After the event"]
    DB --> X[Private spreadsheet by email]
    X --> Q[Quipus import]
  end
  PREP --> DB
```

Start with a venue server and one GPU worker on the same machine. Other workers can join over the venue LAN. Only the relay needs access to Upstash and the cloud audio store. Badges talk to FastAPI.

### The server controls the badge

The badge knows five modes. The server pushes changes over one permanent connection.

| Mode | Badge shows | Radio |
| --- | --- | --- |
| `session` | Printed identity, screen off until requested | Wi-Fi in power save |
| `qna` | Short press or tap to speak, repeat to finish | Wi-Fi prioritised, discovery paused |
| `break` | Name, or an introduction | Bluetooth active, Wi-Fi idle |
| `offline` | "Disconnected. Discovery still works." | Bluetooth, reconnecting in the background |
| `return` | Thanks, please hand me back | Wi-Fi |

The agenda is loaded at check-in, so an offline badge can still enter `break` on time. Losing venue Wi-Fi prevents new Q&A starts. A recording already authorised can finish and queue locally. Losing the venue's internet connection has no effect on local Q&A.

"Out of range" means 15 seconds without a heartbeat. We do not try to measure 30 metres. The badge drops out of the Q&A count and rejoins automatically.

## 4. The three flows

### Q&A

1. The host opens a round. The server pushes `qna` with the time remaining, so badge clocks don't matter.
2. A short middle-button press on A or a tap on the visible microphone control on B starts recording. Register the start with the venue while the round is open. Record until the same action repeats, a reliable end of speech or the 20-second limit.
3. If the voice is weak for two seconds, the badge says **Speak closer**. If nothing usable was heard, it says **Couldn't hear you, try again** and sends nothing.
4. The badge compresses the clip, writes it to persistent storage and asks for an upload slot. Show **Saved** only after the write succeeds. If persistence fails, retain the clip in RAM for immediate upload and report the failure until the venue confirms receipt.
5. The server grants 25 slots at a time. A slot that goes quiet for 10 seconds passes to the next badge.
6. The server confirms receipt, and only then does the badge erase its copy.
7. The worker transcribes in batches. Questions appear on the host screen as they finish, grouped by topic.

Three rules prevent lost and duplicate questions:

- **The badge creates the question ID.** Scope the ID to the event and authenticated assignment. Return the original receipt for a retry with the same content, even after the deadline. Reject a conflicting payload.
- **Rounds go `open → draining → closed`.** Anyone who starts speaking before the deadline gets their full 20 seconds, and uploads are accepted for another 2 minutes. Today the API rejects uploads the moment a round closes, which would lose every late or queued question.
- **Late means late.** After draining, check for an existing receipt first. Expire only unaccepted clips. Accepted work continues through transcription even after the round closes.

### Distributing audio jobs with Redis and Upstash

One job represents one complete question. This preserves speech context and lets a fast worker take the next available job. Keep audio bytes in private storage. Queue entries contain opaque IDs, a generation number and an object reference. Exclude attendee details, access tokens and audio.

1. **Accept.** FastAPI validates the upload and durably stores the clip on the venue SSD. In one Postgres transaction create the question, its job and an outbox row. Send the receipt after commit. Clean up unreferenced files after interrupted writes.
2. **Dispatch locally.** An outbox publisher uses `XADD` on `stt:{event_id}:local`. Start with one stream per event and a shared `transcribers` consumer group. `XREADGROUP` distributes jobs among GPU workers. Each worker fetches the clip from authenticated venue storage. Start with one process per GPU and batches of up to 16, waiting at most 200 ms to fill a partial batch. Tune against observed queue age and GPU memory.
3. **Commit once.** Workers renew a job lease. A result must match the active job generation and lease. Enforce one final transcript per question and one membership per question in its round. Commit the transcript and a grouping event together before `XACK`. Serialise grouping updates per round so simultaneous completions cannot create competing clusters. A duplicate delivery of completed work only needs acknowledgement.
4. **Recover.** Use `XAUTOCLAIM` for abandoned pending entries and check the database lease before retrying. Reconcile incomplete jobs from Postgres after Redis loss. Retry transient failures with backoff. Quarantine repeated failures and expose them to the operator. Keep the audio until processing completes or retention expires.
5. **Overflow to Upstash.** Enable only for events that allow cloud processing and have reachable workers. Estimate wait from outstanding audio seconds divided by measured processing capacity. When wait exceeds the event target, assign eligible unclaimed jobs to the cloud in Postgres. Copy each clip to private short-lived object storage before publishing a reference to `stt:{event_id}:cloud` on Upstash Redis. A cloud consumer fetches the object, runs the configured transcription provider, durably saves the result and emits its ID. The venue relay fetches results over an outbound connection. Apply the same generation check and delete cloud copies under the retention policy.
6. **Lose internet.** Stop new cloud dispatch. Reassign timed-out cloud jobs to local workers with a higher generation. Ignore stale results after reconnection. Reconcile remote cleanup. Never make badge receipts or live host updates wait for Upstash.

The first version distributes computation through consumer groups. Add physical Redis shards only if measured queue throughput requires them. If needed, partition by a stable hash of the submission ID across virtual buckets, keep the partition assignment with the job and let workers serve multiple buckets. A single busy round should span workers. Adding queues alone cannot increase GPU throughput. Keep Wi-Fi upload permits, GPU batch size and cloud provider concurrency independent.

**Acceptance test.** Replay 500 distinct recordings with duplicate uploads, crash a consumer before and after its database commit, restart Redis, and disconnect the internet with jobs in flight. Verify one receipt and one final result per accepted valid clip, correct round counts, no stale overwrites, no unauthorised exports and bounded recovery time. Record queue age, throughput, retry count and time to first and last transcript.

### Discovery

Badges advertise rotating event identifiers and availability. Use a brief authenticated BLE GATT exchange to agree on a shared encounter ID and exchange approved public cards. Keep phone numbers and email addresses off the radio.

1. A free badge hears someone on its shortlist strongly three times in five seconds.
2. The badge with the lower current ID initiates the exchange. Prefer one unambiguous, sustained peer. If several candidates are equally likely, let the wearer select someone.
3. B, if free, acknowledges A. Both show the introduction once confirmed. Allow organic encounters outside the shortlist without proactive alerts.
4. No answer in four seconds means both go back to listening, and nobody is told.

Both badges calculate the same colour, symbol and number from the shared encounter ID.

Start with roughly one advertisement per second with jitter. Measure packet loss and false matches in a crowd before selecting production thresholds.

### Meetings and Quipus

1. Mark a likely meeting after about 45 seconds of sustained, unambiguous mutual proximity during networking. Save privately after 15 seconds apart, or on an earlier deliberate tap. These timings need validation. Proximity alone cannot prove conversation.
2. Offer **Undo** for 30 seconds. Persist removal records alongside saves and reconcile them by encounter ID when connected. Delayed saves must never override an undo. Ignore brief signal gaps and ambiguous groups.
3. **Exchange direct contact details only with both people's explicit permission.** Automatic saves carry approved public fields only. Follow-up choices are optional.
4. After the event, each attendee is emailed a private, expiring link to their XLSX.
5. Quipus imports that file with a preview before saving.

Quipus follow-ups must belong to a meeting in its current database, so the importer creates one meeting per encounter, then attaches the contact and follow-up.

### Matching (runs once, before the event)

- **Filter:** both opted in, a shared language, different organisations, no exclusions.
- **Score:** what A needs against what B offers, in both directions, plus shared topics.
- **Assign:** up to 30 people each, always mutual, with a cap so popular people aren't on every list.
- **Write cards:** a language model drafts one short intro and three opening questions per person, using only their registration answers. That is 500 drafts, not thousands of pairs. The organiser can edit them.
- **Speakers:** the same scoring picks two speakers per attendee.

## 5. Tech stack

| Layer | Choice | Status |
| --- | --- | --- |
| Badge firmware | ESP-IDF, C/C++, independent Persephone board profile | Verify board revision and drivers |
| Badge screen and controls | A uses ST7789 with a middle button. B uses ILI9341 with FT6336G touch. | Test both with identical content and shared actions |
| Bluetooth | NimBLE advertising, scanning and short GATT exchanges | New |
| Audio | 16 kHz mono. WAV first, then Opus at about 20 kbps | WAV exists, Opus is new |
| Badge storage | NVS for settings, LittleFS or microSD with FATFS for clips and meetings | Test power loss and full or missing media |
| Updates | ESP-IDF HTTPS update with automatic rollback | Partly exists (manual upload) |
| Server | FastAPI, one process, WebSocket + HTTPS | API exists, WebSocket is new |
| Database | Postgres on the venue box, audio on its disk | Replaces Supabase behind the existing database and storage classes |
| Local work queue | Redis Streams with Python `redis.asyncio` | New, backed by a Postgres outbox and reconciliation |
| Cloud overflow | Upstash Redis Streams over TLS, private object storage and separate transcription workers | New, only for authorised events |
| Transcription | faster-whisper, `large-v3-turbo`, batched on GPU | Exists, but one clip at a time |
| Grouping | `paraphrase-multilingual-MiniLM-L12-v2` | The current model is mainly for English |
| Host screen | Existing dashboard | Reuse as is |
| Spreadsheet | openpyxl | New |
| Delivery | Supabase Storage signed links + a transactional email service | New, needs internet after the event only |
| Quipus import | New route in the Quipus app | New |

V1 skips Kube32, MQTT, Kubernetes, Vercel for live traffic and an attendee app.

## 6. Can it handle 500?

### Transcription capacity estimate

I timed this on your PC (RTX 3060 12 GB) with 40 synthetic clips averaging 18.9 seconds. The last column extrapolates to 500.

| Setup | Per clip | 500 questions |
| --- | ---: | ---: |
| `small`, one at a time (how the worker runs now) | 804 ms | 6.7 min |
| `small`, batches of 16 | 142 ms | 1.2 min |
| `large-v3-turbo`, one at a time | 722 ms | 6.0 min |
| **`large-v3-turbo`, batches of 16** | **275 ms** | **2.3 min** |

These are GPU numbers. The worker's current default is `base` on the CPU, which I did not time. A more realistic round of 100 questions would take about 28 seconds of GPU time, much of it while people are still talking.

In both batched runs, all 40 clips kept their own spoken badge number, so batching did not mix them up. The clips were clean computer speech. **This proves speed, not accuracy in a noisy hall or with Malaysian accents.**

### Network: probably, but the venue decides

| 500 full questions | Size | At 10 Mbps of real throughput |
| --- | ---: | ---: |
| WAV | 320 MB | 4.3 min |
| Opus | 25 MB | 20 s |

WAV is fine for four badges. Opus is required before 100.

The harder limit is keeping 500 badges connected. The ESP32-S3 only uses 2.4 GHz, which has three non-overlapping channels, shared with every phone in the room. One vendor's guidance suggests planning for around 150 devices per radio. Start with 4 to 6 wired access points on low power, a dedicated network name, and a test in the real hall.

### Battery target

- The first 1,000 mAh pack allows **66.67 mA** on average for 12 hours with 20% in reserve. This is a design limit. Neither board has completed a discharge test.
- Measure battery-side consumption across the actual event schedule and verify charging time with the intended badge and battery before planning overnight turnaround.

## 7. Data and API

**New tables** include `attendees`, `assignments` (badge to person for one event), `matches`, `cards`, `meetings`, `encounter_removals`, `agenda`, `transcription_jobs`, `outbox` and `transcripts`.

**Changed tables:**
- `rounds` gains `draining`, a deadline and a grace period.
- `questions` takes its ID from the badge.
- `badges` gains its own secret, firmware version and battery level.

| Endpoint | Purpose |
| --- | --- |
| `WS /badge` | Mode changes, heartbeat, upload slots, receipts |
| `PUT /questions/{id}` | Upload a clip, safe to repeat |
| `PUT /meetings/{id}` | Save a meeting, safe to repeat |
| `DELETE /meetings/{id}` | Record a persistent undo, safe to repeat |
| `GET /badge/bundle` | Name, matches, cards and agenda at check-in |
| `GET /firmware` | Update file |
| `POST /admin/import` | Attendee CSV |
| `POST /admin/assign`, `/admin/return` | Check-in and check-out scans |
| `POST /admin/mode` | Switch the room between session, Q&A and break |
| `POST /admin/export` | Build and send the spreadsheets |

### Privacy and security

- Each badge gets its own secret. Today all badges share one key.
- Remove the badge ID from what the host sees. The current dashboard API includes it, so questions are not truly anonymous.
- Audio is deleted from the server within 24 hours and from the badge on receipt.
- Only a deliberate Q&A press or tap opens the microphone. Discovery never records. Disable wake-word listening for Persephone.
- Badge return syncs, then wipes. A badge that cannot confirm its sync is set aside, not reissued.
- Before a public event, turn on flash encryption and signed updates. Test on one sacrificial board first because these settings are permanent.

## 8. Build order

Each stage has a pass test. Don't start the next until it passes.

| Stage | Build | Pass when |
| --- | --- | --- |
| **1. Two board profiles** | Verify both controls, 20-second limit and "Speak closer". Local server, Postgres, Redis Streams and one worker. | Ten questions per board reach the host screen with venue internet unplugged. Run the paired power and usability trial before fleet selection. |
| **2. Four badges, nothing lost** | WebSocket modes, badge-made IDs, draining rounds, upload slots, persistent queue, batched worker | Pull Wi-Fi or power after "Saved" and verify one stored result per accepted question. A question started at second 59 is kept. |
| **3. Four badges meet** | Bluetooth handshake, cards, save on separation, offline undo | Verify brief passes, ambiguous groups, genuine meetings and undo under reordered sync. |
| **4. Whole event, small** | CSV import, matching, check-in and return, spreadsheet, Quipus import | Four people go from CSV to a correct spreadsheet and a Quipus import, with no contact shown without both agreeing. |
| **5. Scale** | Opus, 500 simulated badges, Upstash overflow and outage drills, then 25, 100 and 500 real badges | Target 95% of badges showing Q&A within 500 ms. Verify 500 distinct clips, correct counts and all-day battery life. |

**Test the acoustics during stage 1, not at the end.** It is the biggest risk to the product, and it needs only four people sitting together asking different questions at once. Compare the badge at chest height with 5–10 cm from the mouth, and try a neighbour speaking first. If close range doesn't work, everything else in Q&A has to change.

## 9. What you need

**For stages 1 to 4**

- [ ] Identify the intended Persephone units and verify their board profiles, microphone, touchscreen and usable persistent storage.
- [ ] Comparable batteries with known usable capacity and a battery-side power logger for the paired trial
- [ ] One 2.4 GHz router
- [ ] Your PC as the server. It already has a suitable GPU. **Its C: drive is 97% full (16 GB free), so clear at least 50 GB.**
- [ ] Postgres, Python 3.11+ and local Redis on a venue host or Linux development environment.
- [ ] For the cloud test, an Upstash Redis database, private object storage and a separate transcription worker. Store credentials only on the relay and workers.
- [ ] A 3D-printed case with a clear microphone hole near the top edge
- [ ] Optional language model API key for writing cards.
- [ ] An email sending account with a verified domain (stage 4)

**For 500 people**

- [ ] 550 badges, to cover failures and no-shows
- [ ] A venue server with a 12 GB NVIDIA GPU, plus a spare
- [ ] 4 to 6 managed access points, PoE switch, wired backhaul, UPS
- [ ] Charging capacity based on measured draw and recharge time.
- [ ] QR stickers, lanyards, and someone running check-in
- [ ] Site access before the event to test Wi-Fi

## 10. Defaults I chose

Tell me if any are wrong. Otherwise the build uses these.

1. **Kube32 stays out of the badges for V1.** Revisit it if it gains Bluetooth and support for this board.
2. **Agora stays optional.** If you need it for a sponsor or demo, the existing switch still works. One full 500-question round is about 167 minutes of audio, or roughly US$2.83 at the listed rate of $16.99 per 1,000 minutes. It needs a Linux worker, internet and a confirmed concurrency limit.
3. **English and Malay first.** The current worker is fixed to English. Mixed-language speech needs its own test with real voices.
4. **`edith` is the new home** for firmware and server together. The Persephone and Quipus repos stay untouched, apart from the Quipus importer.

## Sources

- Code reviewed: `persephone-codebase` at `4283821`, `kube32-test-re-version-5` at `98ce5b5`, `Quipus` at `c814af9`
- [LCDWiki ES3C28P specification](https://www.lcdwiki.com/2.8inch_ESP32-S3_Display), cross-checked with the Quipus firmware profiles and the device record in `Quipus/docs/recording-release-status.md` line 23.
- [Waveshare ESP32-S3-LCD-1.54](https://www.waveshare.com/esp32-s3-lcd-1.54.htm), cross-checked against the Quipus 0.15.23 serial startup report on COM13.
- [Redis consumer groups](https://redis.io/docs/latest/commands/xreadgroup/) and [acknowledgements](https://redis.io/docs/latest/commands/xack/)
- [Upstash Redis compatibility](https://upstash.com/docs/redis/overall/compatibility), [XREADGROUP](https://upstash.com/docs/redis/sdks/py/commands/stream/xreadgroup) and [XAUTOCLAIM](https://upstash.com/docs/redis/sdks/py/commands/stream/xautoclaim)
- [ESP32-S3 Wi-Fi and Bluetooth coexistence](https://docs.espressif.com/projects/esp-idf/en/v5.5.6/esp32s3/api-guides/coexist.html)
- [Agora speech-to-text pricing](https://docs.agora.io/en/realtime-media/speech-to-text/reference/pricing) and [Speaker Lock](https://recipes.agora.io/recipes/speaker-lock)
- [Aruba very-high-density Wi-Fi guidance](https://www.cwnp.com/uploads/chuck-very-high-density-design.pdf) (via search summary; confirm with your Wi-Fi vendor)
