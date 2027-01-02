# Edith

*Even in denial I'm the hero.*

**[Core specification, system design and event readiness](docs/CORE.md)** ·
The current source adds [automatic break-time introductions and two Q&A modes](docs/INTERNAL-REHEARSAL.md).
The downloadable preview below predates these changes.

**[Download EDITH Desktop for Windows x64](https://github.com/NathanHor22/edith/releases/download/desktop-v0.2.0-preview.1/EDITH-Desktop-0.2.0-Windows-x64-Setup.exe)** · [Preview notes and SHA-256](https://github.com/NathanHor22/edith/releases/tag/desktop-v0.2.0-preview.1)

Install the preview, open **EDITH Desktop**, choose **Try sample event** and
press **Start Q&A**. Six virtual badges let you try the question board,
badge controls and agenda without a model or hardware. The installer is
unsigned. A real event needs a [configured local venue](docs/STAGE.md).
[USB testing](desktop/README.md) needs a compatible badge and a local speech model.

Edith is a wearable for a single event. Two attendees can choose each other, even without a
recommendation. They should leave with a private email containing only the contact details
each person agreed to share. A separate, deliberate action lets them ask the speaker a
question. Ordinary networking keeps the microphone off. An optional
[meeting rehearsal](docs/MEETING-PILOT.md) tests private follow-ups for pairs
who both opted in at check-in.

**Current stage — compact firmware 0.60.0 source and a local pilot.** The Waveshare ESP32-S3-LCD-1.54
supports [verified check-in and return](pilot/README.md#enrolled-badges), lift and button wake,
six-second panel sleep, on-demand Bluetooth
discovery and supervised Q&A. Two physical badges authenticated in both directions.
The [meeting trial](pilot/README.md#meeting-confirmation-and-undo) adds matching codes,
individual approvals and 30 seconds to undo. In [save mode](pilot/README.md#saved-meetings)
each enrolled badge keeps encrypted approvals through a restart. The USB desk
syncs both to the local venue. Badge storage contains no contact details.
The [Kube32 pilot](pilot/README.md#kube32-health-monitor) registers the badges as
workers through a laptop bridge. They report health over USB or
[local Wi-Fi](pilot/README.md#wireless-health). The [venue monitor](pilot/README.md#venue-monitor)
shows assigned badges, voltage, firmware, storage and Q&A control status.
Staff can [update returned badges](pilot/UPDATES.md)
one at a time over Wi-Fi, with USB supervision and automatic rollback during the trial boot. The separate
[fleet tools](fleet/README.md) analyse saved observations. The pilot uses synthetic attendees.
In the completed-file trial, the host can open [wireless Q&A](pilot/README.md#wireless-qa)
from the dashboard. Only the wearer can start the microphone. The laptop retrieves
each question with a permit. As soon as local transcription finishes, the
question appears on the board. Repeated wording gets one row and a count.
An enrolled badge can keep one [encrypted question on microSD](pilot/README.md#recovering-a-question)
through a restart. With `--recover` at Wi-Fi setup it can reconnect once to
finish that question. The normal name and Q&A session still require reissue.
See the [field checks](docs/FIELD.md) for the current test coverage.
The [wireless encoder](firmware/edith/audio/README.md#wireless-compression)
compresses audio on the badge while the wearer speaks. Only a completed
question can be saved or uploaded. A 20-second test clip takes 51,714 bytes
in Opus. Speech quality and latency in a crowded room still need measurement.

**Wireless stage pilot.** Choose [Live mic or Question board](docs/STAGE.md)
before opening the session. One grant routes live audio to the PC output.
Board cards show names from active assignments and combine repeated wording.
[Agenda import and speaker controls](docs/PROGRAMME.md) use the same
connection. Start with synthetic accounts. No physical PA, 500-radio or
all-day battery qualification has been completed for this build. The USB
shortcut still launches the completed-file trial.

Manual voice notes have been retired. Lift the badge for the
[agenda](pilot/README.md#personal-agenda) when loaded. Existing encrypted
items can still be [recovered](pilot/README.md#offline-note-queue).

**One badge first.** Run the [USB check and local voice trial](firmware/edith/question/README.md#one-badge-voice-check).
The [HTTPS rehearsal](pilot/README.md#one-badge-https-rehearsal) runs the compiled
badge receipt client through check-in, upload, local speech recognition and
one live dashboard on a laptop. Before testing speech, run the
[microphone-off Wi-Fi check](pilot/README.md#physical-trial) on the physical badge.
Local Whisper goes first. [Agora fallback](voice/AGORA.md) requires event opt-in.
The [React and TypeScript app](frontend/README.md) brings together Q&A,
the fleet monitor and the battery calculator. Its [live dashboard](voice/README.md#live-dashboard)
shows the latest questions automatically.
[Rehearse seven questions](voice/README.md#try-the-react-dashboard) locally with Docker Compose or npm and uv.
Use the [USB rehearsal](pilot/README.md#one-badge-usb-rehearsal) to open
Q&A on one badge while a synthetic question passes through the dashboard.
The [wireless timing rehearsal](pilot/README.md#time-one-wireless-question) measures
one question from microphone shutdown to the first private draft on each screen.
The [two-badge USB check](pilot/README.md#two-badges-over-usb) verifies concurrent
transfers and supports a private voice trial. The [private burst test](voice/bench/LATENCY.md#concurrent-private-questions)
measures speaker latency while every submission awaits moderation.
With [early private drafts](voice/README.md#early-private-drafts) enabled,
the speaker can see a provisional reading while the second local model
finishes. Only completed drafts can be reviewed for publication.
The [rojak trial](voice/bench/ROJAK.md) checks Malay, English and Mandarin switches.
The [500-badge rehearsal](voice/bench/README.md) covers admission, sharding, Upstash and GPU decoding.
See the [microphone policy](firmware/edith/audio/README.md) and [battery trials](firmware/edith/power/README.md)
for bench diagnostics and limits.
Finish the [single-badge checks](docs/FIELD.md#one-badge-first) before trying a second badge.

## Rehearse locally

From the repo root with uv, Python 3.11+, Node.js 22+ and npm, run

```powershell
uv --directory venue sync --locked
npm --prefix cloud ci
node integration/rehearse.mjs .\venue\.venv\Scripts\python.exe
uv --directory pilot run --locked pytest -q
```

Use `./venue/.venv/bin/python` on macOS or Linux. The [rehearsal](integration/README.md)
checks in four synthetic guests, confirms one introduction, revokes another and verifies
two private contact lists in local test inboxes. No account, badge or email delivery is
needed. The [pilot](pilot/README.md) mounts venue and voice in one loopback process.

## Where to start

The [batch roadmap](docs/ROADMAP.md) lists the remaining work through
the first 500-badge venue rehearsal. See [field results](docs/FIELD.md)
for the difference between tested features and proposed trials.

| Area | Code and tests |
| --- | --- |
| Wearable | [Compact firmware](firmware/edith/), [touchscreen comparison](firmware/touch/), [motion experiment](firmware/b01/) |
| Meeting | [Bluetooth check](firmware/edith/README.md#batch-005-discovery), [pairing rules](firmware/edith/pair/), [signed receipts and undo](firmware/edith/meeting/) |
| Event | [Venue check-in](venue/), [matching](matches/), [Cloudflare delivery](cloud/), [read-only Luma adapter](ticketing/) |
| Q&A | [Dual mic](firmware/edith/audio/), [wireless room](pilot/README.md#wireless-qa), [USB test](firmware/edith/question/), [admission and transcription](voice/) |
| Operations | [Fleet checks](fleet/), [system design and milestones](docs/EDITH.md), [field checklist](docs/FIELD.md) |

**Before an event** verify physical storage recovery, authenticated two-badge pairing,
real venue Wi-Fi, competing speakers, battery runtime, and the consent and deletion process.
The 500-device runs are software simulations. Public commits do not deploy software to badges
or enable real email. Keep identities, recordings, credentials, device traces and recovery
images out of Git.

Quipus and Persephone inform the design. Edith has its own firmware, data model and release cycle.

## Earlier prototypes and fit studies

The root npm package, `src/`, `migrations/`, `wrangler.jsonc` and
[`firmware/badge.c`](firmware/badge.c) preserve the earlier contact prototype.
Run `npm ci`, `npm test` and, on Windows with MSVC, `npm run test:badge`.
The [original plan](docs/PLAN.md) and [board trial](docs/BOARD-TRIAL.md)
are historical. Use the Edith services above for current work.

The [mechanical studies](mechanical/) include CAD sources and printable
prototypes. Digital clearance and mesh tests do not verify physical fit,
retention or battery safety.
