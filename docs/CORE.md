# EDITH · One room, one event

**Product and system specification · 2 January 2027 · 0.59.0 wireless stage source**

EDITH is a reusable event badge. It helps someone ask a question from their seat, find out what is happening next and leave with the details of the people they actually met. One organiser should be able to run the room while the speaker concentrates on answering.

**Release decision — private rehearsals only.** Up to 500 people in one room is the design target. Two physical badges have completed selected earlier checks. No full room has been qualified. The [Windows preview](../desktop/README.md) predates this stage revision. Its six-badge sample is scripted.

## What problem earns the badge a place on someone's lanyard?

- **Audience** — A roaming microphone is slow. Competing raised hands are hard to order. Many attendees have a useful question but would rather avoid speaking to the whole room. The badge should give them an immediate choice without a phone, login or trip down the aisle.
- **Speaker** — Have one person speaking at a time, see repeated questions together and get a private timing cue. The speaker should never have to approve a queue of requests.
- **Organiser** — Reuse the event agenda, absorb late starts and see which badges need attention from one desk. Keep the room running when the internet goes away.
- **People meeting** — Make a mutual introduction useful after the event. Walking past someone must never exchange details. A meeting should still work if the speech model is unavailable.

The first milestone is a smooth session from check-in through the last answer. Measure success by whether first-time wearers can ask and finish unaided, nobody else is heard or quoted in their place, and the speaker can run the handover alone.

## The event journey

1. **Prepare.** Import a public Luma link, timed text, TXT, CSV, DOCX, XLSX or text PDF. Review the date, local offset, speaker assignments and fixed times. One day, one track, up to 24 rows. A page with only event hours can create one editable block. Import the roster separately. A public link alone cannot issue a badge or identify its wearer.
2. **Check in.** Bind a badge to one event and one temporary assignment. Check name, battery, sound, firmware and connectivity. Issue the correct speaker role. The desired experience is a single desk workflow. Enrollment, Wi-Fi and launching a configured venue service still need separate setup.
3. **Attend.** Lift to view a name. Browse current and upcoming sessions. The speaker starts the talk and sees cues at five, two and one minute and at time. The organiser can extend by five minutes. Delays consume gaps and flexible time first. The desk flags fixed-time conflicts. A clock reaching zero never starts another talk.
4. **Ask.** The speaker or desk opens Q&A once. Eligible connected badges wake and prompt. Anyone can ignore it. The speaker answers, then presses **Next**. The desk always has **Mute** and **Close**.
5. **Meet.** On-demand Bluetooth discovery works with provisioned pairing data offline. Compare the same code, both confirm, allow 30 seconds to undo. Encrypted approvals persist on the badges for USB sync. Current supervised pairing and 21 saved encounters per badge need a scale plan. Recommendations are optional.
6. **Return.** Sync both sides, reconcile withdrawals and missing devices, filter each person's permitted fields, deliver a private contact list and clear the old assignment before reuse. Private CSV delivery has run with synthetic inboxes. Real delivery, revocation and any Quipus import still need an end-to-end trial.

## One Q&A button for the speaker

| What the wearer sees | What happens |
| --- | --- |
| **Q&A open** | Do nothing and stay silent. **+ Ask live** joins the line. **− Anon** starts the optional board path when available. |
| **Joining** | One request per badge. Repeated + taps cannot create another place. A prompt grant lets the first wearer go straight to **LIVE**. |
| **In line · Position 3** or **You're next** | The microphone stays off. **−** leaves the queue. |
| **Your turn** | After a wait, press **+ Speak** within 10 seconds. **−** or no response skips. This prevents the badge going live after the wearer has put it down. |
| **LIVE** | Speak close to the badge. **+ Finish** stops the mic. The speaker can answer without the next person cutting in. |
| **Recording** | Board only. **+ Send** or **− Discard**. The PC buffers the clip in memory and transcribes only after Send. No PA playback. |
| **Time limit** | Both paths stop audio at 60 seconds. A board clip gets 10 silent seconds to send or discard, then expires. No automatic posting at timeout. |

**Who goes first?** The venue PC processes valid requests in receipt order on one event loop. An ordered queue keyed by authenticated badge assignment prevents double booking. A request number distinguishes a retry from a fresh action. This is deterministic even when timestamps tie. Wi-Fi delay can invert physical tap order. Never promise to identify which fingertip moved first.

**Who can be heard?** Only the current badge and turn can feed the PA. A fresh grant must arrive within 1.2 seconds of the qualifying tap. No initial audio, a missed call or a skip advances the line automatically. Once audio begins, a 350 ms gap revokes the turn. A badge losing control stops its stream. Old audio cannot resume on reconnect. An explicit close cancels unfinished work and clears cards. A restart comes up closed.

**What if time runs out?** Below 20 seconds left in a scheduled slot, the desk stops new requests, releases the waiting line and lets the active turn or accepted board work finish. Extending the slot can reopen intake. Before public use the desk should make any pending losses clear before a manual close, and each affected wearer needs an unambiguous outcome.

**Who can be identified?** Anonymous means the audience sees text and count only. The venue still authenticates the badge. A question can identify its author through its wording. Matching text after normalisation shares a count. Semantic clustering, automatic speaker isolation and abuse screening are unproven. Keep the board off outside controlled tests.

## System design

```mermaid
flowchart TB
    input["Luma or documents · roster"] --> desk["Windows desk · Tauri, Rust, React and TypeScript"]
    desk <-->|"agenda, room controls and status"| pc["Venue PC · Python, FastAPI and asyncio"]
    pc <-->|"assignments and programme decisions"| db[("Local SQLite")]
    a["Attendee badge"] <-->|"provisioned BLE discovery"| b["Peer badge"]
    a <-->|"local Wi-Fi · controls and audio"| pc
    s["Assigned speaker badge"] <-->|"clock, open and next"| pc
    pc -->|"one live grant"| out["PortAudio → room PA"]
    pc -->|"submitted board clips"| asr["Local Faster-Whisper"]
    asr -->|"text and count"| desk
    a -.->|"health via bridge"| fleet["Kube32"]
    a -->|"return and sync"| sync["Desk reconciliation"]
    b -->|"return and sync"| sync
    sync -->|"mutual approvals and allowed fields"| mail["Private CSV and delivery service"]
```

| Layer | Current boundary |
| --- | --- |
| [Wearable](../firmware/edith/README.md) | Waveshare ESP32-S3-LCD-1.54, 240 × 240 non-touch LCD, 16 MB flash, 8 MiB PSRAM on test unit, physical +, − and Power keys, motion sensor, microphone, external speaker, microSD. ESP-IDF C via PlatformIO. Four orientations, six-second lift glance, 12-second manual wake. |
| [Desktop](../desktop/README.md) | Tauri 2 desktop window with Rust and React/TypeScript. Show the room state, queue, cards, schedule and fleet. Keep personal review and operator credentials off the projector. |
| [Venue](../pilot/README.md) | One local authority per room. SQLite persists assignments and programme decisions. Active turns, stage clips and cards are volatile. Local Wi-Fi is required for the stage. With the model installed locally, the room can operate without internet. |
| [Live audio](STAGE.md) | 16 kHz, 16-bit mono PCM in 20 ms frames. Direct to the selected PC audio output. No speech recognition dependency and no live recording kept for the board. |
| [Question board](../pilot/stage.py) | Local Faster-Whisper with CTranslate2. CUDA batching for short clips, full decoder for clips over 20 seconds. A missing model permits live-only operation. Pending work expires or is dropped on disconnect or room close. |
| [Fleet](../pilot/README.md#kube32-health-monitor) | Kube32 health through a laptop bridge over USB or Wi-Fi. Track assignment, firmware, power and storage. The venue stage owns the mic. Updates and rollback belong in supervised maintenance. |
| [After the event](../cloud/README.md) | The delivery Worker uses D1, Queues and private R2 files. Reconcile once per recipient and version. Internet-dependent delivery can wait until after the session. |

The older USB and completed-file trials have different behaviour. The latter can use Opus, controlled uploads and encrypted microSD recovery. The current live stage does **not** inherit those protections for pending board clips. A stopped session must never replay speech later.

[Hands-free meeting memory](MEETING-PILOT.md) remains a separate, disabled-by-default experiment. Both participants opt in, both see the active indicator and each privately reviews suggested follow-ups. No automatic sending. Manual voice notes have been retired. Neither feature is required to run the room.

## Capacity and evidence

- **Time on stage** — A ten-minute Q&A with a minute per question and a minute per answer fits five people before handover time. A queue alone cannot give 500 people a speaking turn. The board is how other questions can reach the speaker.
- **Airtime** — A single live stream uses 256 kbit/s of payload. The current board also streams PCM while people speak. One live badge and 499 simultaneous board badges would send 128 Mbit/s before overhead. Retaining 499 full minutes alone takes about 958 MB of raw audio. Test compressed, paced board uploads separately while protecting live audio and controls.
- **Battery** — The first pack is 1,000 mAh. Keeping 20% in reserve over 12 hours allows about 66.7 mA average at the battery. Screen sleep alone proves little. Log actual current through Wi-Fi, wake, BLE, cues, questions and a late finish.
- **Queue** — In the 0.59.0 controller test, five simultaneous requests with 100 retries each yielded five turns in receipt order. Software also exercised a 500-badge queue. This excludes real wireless contention.
- **Speech** — The [private rehearsal](REHEARSAL-2027-01-02.md) matched 401 of 472 generated questions exactly. The previous short-clip burst posted only 140 of 499 by one minute. Those trials predate the longer limit. The new matched test recovered all 12 slow questions but published all 12 bystander-only clips. A one-minute speaking cap and a one-minute processing target are independent.

## What the organiser should be able to see

Before opening the room, show the assigned and reachable badge counts, missing speaker, low batteries, selected PA output, test sound and whether board transcription is available. During Q&A, keep the current mic, time left, waiting count, pending board work, **Mute**, **Next** and **Close** together. Project only audience content. At return, highlight unresolved badges and undelivered exports. These are acceptance criteria for the unified desk. Today some checks still live in separate tools.

## What must pass before an event

Run each rehearsal privately on the exact installer, firmware, venue laptop and intended audio path. Record the versions, number of real badges, failures and measured timings. An untested feature stays off.

| Order | Rehearsal | Pass condition |
| --- | --- | --- |
| 1 | One badge through headphones, then four people with the intended PA. Stop the model, unplug audio, disconnect the current badge and close the viewer. | Only the granted wearer is audible. No lost opening words, echo loop, stale playback or mic after stop. Measure mouth-to-output delay, mute delay and dropouts. The speaker can advance without a technician. |
| 2 | Simultaneous taps, frantic retries, missed calls, queue exits, reissue, late packets, venue restart and Wi-Fi outage. | One position per active badge, stable order, no surprise activation, accurate prompts, clear retry and restart closed. The next speaker can proceed. |
| 3 | Quiet wearer beside a talker, silence, accents, slow and fast speech, interruptions, names, numbers, negatives, Malay, English, Mandarin and mixed speech. | Zero bystander-only posts in the test set. Verify meaning and last words with human scoring. Trial a close-mic retry or a private check by the wearer for uncertain text. No host review needed. |
| 4 | Run the whole fake event with a fresh organiser, a late talk, changed speaker, empty battery, lost badge and two nearby meeting pairs. | Correct reminders, no accidental contacts, no stale permissions after reissue, every return reconciled, only approved fields in each private test inbox. |
| 5 | Repeat with 25, 100 and 500 real radios on the planned access points. Run simultaneous starts, staggered bursts, long clips, BLE traffic and an all-day battery test. | Report alert delivery, queue delay, audio gaps, board completion and errors, heat, reconnects and remaining charge. Meet the declared room size and battery target or reduce the advertised capacity. |
| 6 | Install on a clean Windows PC, test offline startup and model readiness, then rehearse rollback and losing the laptop. | A single organiser can tell what is ready, mute immediately and switch to a spare handheld mic. No dependency on a developer terminal during the session. |

**First private pilot** — Run the agenda and live mic with four real wearers. Keep a handheld mic ready. Enable the board only after the competing-voice tests pass. Keep optional follow-up experiments outside the critical path.

Further detail is in the [field evidence](FIELD.md), [programme guide](PROGRAMME.md), [stage protocol](STAGE.md) and [longer-term architecture](EDITH.md).
