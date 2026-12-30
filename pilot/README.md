# Local Edith pilot

One FastAPI process mounts the venue API at `/venue` and the voice API at
`/voice`. The launcher runs on `127.0.0.1` with venue test delivery.
It uses one venue SQLite file and one voice SQLite file.

From the repo root, with Python 3.11+, uv and Node.js 22 for the
[React Q&A dashboard](../voice/README.md#build-and-deploy). FastAPI
serves the compiled app at `/voice/live`.

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
uv --directory pilot sync --locked
uv --directory pilot run --locked pytest -q
$env:EDITH_VENUE_SECRET = uv --project pilot run --locked python -c "import secrets; print(secrets.token_hex(32))"
$env:EDITH_VENUE_ADMIN_TOKEN = uv --project pilot run --locked python -c "import secrets; print(secrets.token_urlsafe(32))"
uv --project pilot run --locked python -m pilot.launcher --data-dir "$env:LOCALAPPDATA\Edith\Pilot" --port 8781
```

Use a private local data directory outside the repo. Keep the same venue
secret when reopening a pilot database so existing assignment credentials
and package signatures remain valid. The venue API docs are at
`http://127.0.0.1:8781/venue/docs`.

## Check-in and Q&A

1. Use the venue admin bearer to create an event through
   `POST /venue/v1/events`. Use the returned event operator bearer to import
   a synthetic roster and assign a badge through
   `POST /venue/v1/events/{event}/assignments`.
2. With the same operator bearer, call
   `POST /venue/v1/events/{event}/assignments/{assignment}/voice`.
   The response contains `token`, `device`, `event_id` and `expires`.
   Repeating the call reissues the same voice credential while the assignment
   remains active. For [wireless Q&A](#wireless-qa) the desk handles this
   step automatically and keeps the voice credential on the laptop.
3. Open a question session through `POST /voice/v1/events/{event}/sessions`
   with the event operator bearer. The server supports a control socket.
   A moderator can also open the room in the browser. Both wireless and
   [USB bench trials](../firmware/edith/question/README.md) use the same
   [voice permit and upload contract](../voice/README.md#api).
4. Revoke or verify return through the [venue assignment API](../venue/README.md).
   The voice API checks the venue assignment at each authenticated operation,
   including the final upload commit and control heartbeat. Previously committed
   questions remain available for event moderation. Rotating the venue operator
   token also changes voice staff access immediately.

The simulation covers provisioning, event isolation, token rotation, upload
and replay, expiry, revocation during an upload, and refusal of stale
credentials after verified return. It uses temporary state and synthetic WAV
bytes. Local transcription is a separate [voice worker](../voice/README.md#local-transcription).

## Private notes

Use a synthetic guest on one enrolled 0.51.0 compact badge with an active
assignment and a working test microSD. For everyday reminders use the
[offline note queue](#offline-note-queue). No live window or Wi-Fi is
needed to record. With the name or agenda showing, or with the screen
asleep, double-tap **+**. Say a name, company and reminder when recording
starts. Tap **+** once to finish, or **−** to discard. **Saved / On badge**
means the clip is on the card. The private text appears after sync. If
the screen says **Not saved**, follow the card or sync instruction and
record again. The room never receives a private note.

In a visible wireless Q&A window one **+** requests a question, while two
quick taps still select a private note. Check the **Private note** label
during Q&A. If the input is unclear and the badge stays at **Open**, release
the button and pause briefly before retrying. Close an introduction or finish a
meeting before using the shortcut. The USB bench is a separate test mode.

### Supervised live note window

The older Batch 072 trial uses temporary badge memory. Use an
enrolled 0.47.0 or later compact badge, an active assignment and an active Wi-Fi
profile from the [wireless setup](#wireless-health). Leave enough time on
both leases for the window and 90 seconds of transfer grace. Finish any
outstanding question and stop the room relay for this badge first.

Use the launcher's private data directory, the same `EDITH_VENUE_SECRET`,
the event's `EDITH_OPERATOR_TOKEN` and an existing local Faster-Whisper
model. Replace the placeholders. CUDA needs the local runtime on PATH.

```powershell
$badge = @('--data-dir', "$env:LOCALAPPDATA\Edith\Pilot", '--event', 'EVENT_ID', '--assignment', 'ASSIGNMENT_ID')
uv --project pilot run --locked --extra trial python -m pilot.notes @badge capture --state STATE --model LOCAL_FOLDER --device cuda
```

Lift to wake. At **Private / Note**, double-tap **+** on 0.50.0 or later
(single tap on earlier versions), wait for **Recording**,
then say “I met Daniel from Alpha Labs. Send the drawings on Tuesday.”
Tap **+** to finish or **−** to discard during recording. A pause can
finish a clip, with a hard limit of 20 seconds. Repeat the gesture for
each note. The trial lasts five minutes by default. Use `--once` for one note.

The laptop checks the speaker's assignment, validates the clip and runs
local Whisper. The resolver uses the spoken name, company and existing
two-sided meeting approvals in the same event. It recognises a limited set
of English, Malay and Mandarin phrases. It compares common Malaysian titles,
some Mohd spellings and company suffixes, and can match a Chinese name in
its original script. It does not invent transliterations. A first name alone can be ambiguous. Unclear
notes keep their transcript without a link or a confirmation prompt.
The resolver never creates a meeting or shares contact details.

Batch 081 allows one spelling edit in one longer Latin name token after
a meeting phrase. It requires a matching company or the rest of the full
name plus an existing two-sided meeting. Short names, conflicting entries
and uncertain matches stay unlinked. The transcript stays verbatim. A new
collision can hide an old link but cannot redirect it to another guest.
This is a conservative spelling check on text. It cannot repair arbitrary
speech errors or establish who was physically present.

Only the encrypted note payload goes to `notes.sqlite3` on this laptop.
Event, assignment and clip IDs are visible in the index. The venue operator
with the local secret can read the active badge's notes. The capture log
omits their contents. The explicit preview below writes private text to
the terminal. No audio is retained on disk. The badge shows **Saved**
after the laptop commits. A power loss before that can lose the recording.
If delivery is interrupted, check the preview before repeating the note.
The Q&A worker, Agora, cloud export and contact emails do not receive notes.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.notes @badge show
uv --project pilot run --locked --extra trial python -m pilot.notes @badge brief
uv --project pilot run --locked --extra trial python -m pilot.notes @badge clear
```

Preview before return. Clear test data when finished. The clear command
deletes only this assignment's notes and remains available after return.
There is no automatic cleanup or live delivery in this trial.

Batch 073 adds private preview highlights for a stated need, personal
commitment or follow-up. Rules quote the original clause and a single
recognised day expression. They never infer a calendar date, send a
message or create a task. The original text stays available even when
there is no match. These hints are generated locally at preview time.

Batch 082's `brief` groups reminders under each revalidated guest. It
lists personal commitments first, removes duplicate action lines and
keeps unresolved notes separate. Context quotes can include a stated
need or offer. The wearer's own registration can supply related topics
through exact phrases in comma-separated offers and needs. A suggested
question appears separately when context has no explicit next step.
These are local rules over the transcript. Review the original via
`show` for nuance. No model service, email or contact exchange is invoked.

### Daily handbook in a private test inbox

After syncing the guest's notes and both badges' meeting approvals, run
these commands **before return** on a private laptop. The recipient comes
from the assigned guest's roster entry and must have a synthetic `.test`
address. There is no recipient override or external mail transport.

```powershell
uv --project pilot run --locked python -m pilot.notes @badge handbook --day 2026-12-29
uv --project pilot run --locked python -m pilot.notes @badge inbox --day 2026-12-29
```

Omit `--day` for today in Malaysia. A reminder belongs to its first
successful sync day, which can differ from the recording day. Earlier
undated notes remain in `show` and `brief`. A connection belongs to the
day both approvals first reached the desk. The existing export checks
current sharing permissions. Reminders never establish a connection.

Each assignment gets one encrypted message per day in `notes.sqlite3`.
Regeneration replaces that day's draft. Reading rechecks access and content.
If notes, contacts or permissions change, run `handbook` again. `clear`
also removes that assignment's messages. No private handbook enters
the event-wide inbox, contact export, dashboard or delivery queue.
See the [synthetic example](../docs/handbook-example.txt).

### Offline note queue

The badge holds up to eight private clips. To collect them, use the
same private data directory, event credentials, `$badge` arguments and local
Whisper model described above. Enable the venue Wi-Fi profile and run

```powershell
uv --project pilot run --locked --extra trial python -m pilot.notes @badge sync --watch --state STATE --model LOCAL_FOLDER --device cuda
```

Omit `--watch` for a single drain. The collector never arms a microphone.
It checks the assignment, length, hash and media before transcription. A
repeated clip with the same digest only needs a receipt. A different
owner, mismatched hash, unavailable card or empty transcript stops the
handoff. Keep the original badge and card together. Resolve queued notes
before the assignment expires and before requesting return. After a reboot,
reissue the same assignment and renew the Wi-Fi profile before syncing.

### Personal agenda

Batch 076 accepts one chosen track per assignment. Use the same private
Wi-Fi profile and assignment options as the note trial. Load the agenda
while the assigned badge is idle, before leaving the desk.

```powershell
uv --project pilot run --locked python -m pilot.notes @badge agenda --state STATE --file day.csv
```

Supply the day's actual dates and local UTC offset. Example CSV

```csv
start,minutes,title,room
2026-12-29T09:00:00+08:00,45,Opening talk,Hall A
2026-12-29T12:00:00+08:00,60,Lunch,Level 1
2026-12-29T13:00:00+08:00,30,Robotics,Hall B
```

Use 1–24 non-overlapping sessions in order, within 24 hours. Use short
ASCII display titles (20 characters) and room names (13 characters).
The desk clock supplies the time. The badge replaces the previous schedule
only after the complete authenticated transfer. It runs offline in memory
until restart, reissue or return. Reload after a reboot. A short + press
shows the next session or the current final session. Visual reminders appear
five minutes before and at the start, when the badge is free. A missed
start alert expires after a minute. Q&A, meetings and recording take priority.

## Wireless Q&A

Update the pilot first. Its base install includes the Opus decoder, and
the launcher runs validation in a bounded pool so the control loop can
keep serving the room. The same bridge accepts 0.42.0 WAV and 0.43.0 or later
Ogg Opus or fallback WAV. The digest and media type refer to the original
payload. No re-encoding is needed at the desk.

Use enrolled compact firmware 0.42.0 or later, synthetic check-ins and a
private venue LAN. Run the pilot above. Issue the cards, then follow
[wireless setup](#wireless-health) without `--rest`. Allow the laptop to
reach TCP 39342 on each badge. The laptop initiates every transfer. Leave
the pilot bound to loopback. Check that the card and Wi-Fi lifetimes both
cover the question window and its upload grace.

1. Use one private `STATE` directory for the room. The bridge selects every
   active assignment for the event with a matching signed Wi-Fi profile
   there at startup. Restart after changing badges or profiles. Supply
   `EDITH_VENUE_SECRET` and the event's `EDITH_OPERATOR_TOKEN` privately.
   Substitute the event ID, room and state path. The default pilot port is
   8781. Use `--pilot-port` if needed. For a silent preflight, add
   `--probe` while all badges are idle. It verifies one generated 20-second
   WAV per badge in sequence, then exits. Start the bridge without that
   flag for the live trial. This checks raw transfer capacity. For encoder
   timing, use the [USB diagnostic](../firmware/edith/README.md#batch-043--smaller-wireless-questions)
   on an idle 0.43.0 or later badge before Wi-Fi setup.

```powershell
uv --project pilot run --locked --extra card python -m pilot.questions --state STATE --event EVENT_ID --room main
```

2. In another shell point `EDITH_VOICE_DB` to the launcher's voice database.
   Use a downloaded Faster-Whisper model directory. Use `--device cuda`
   on a configured GPU laptop. Keep this worker local for the bench trial.

```powershell
$env:EDITH_VOICE_DB = Join-Path "$env:LOCALAPPDATA\Edith\Pilot" 'voice.sqlite3'
uv --project pilot run --locked --extra trial python -m edith_voice.worker --model LOCAL_FOLDER
```

3. Check **Q&A ready** on the [venue monitor](#venue-monitor).
   Set **Room** to the room used by the bridge and click **Start Q&A**.
   First let the prompt expire without pressing a key.
   Confirm zero submissions. For a consented voice test, open a new window.
   Lift the badge, tap **+** at **Open**, speak when **Recording** appears
   and tap **+** again to finish. The limit is 20 seconds. **−** cancels
   before transfer. **Saved** confirms the server receipt. The completed
   transcript appears on the board automatically. Only ask questions
   intended for the whole audience.
4. Leave the bridge running through the upload grace period (45 seconds
   in the browser). Stop it with Ctrl+C, clear the wireless profiles
   using the procedure below and complete verified return. The ordinary
   pilot database contains private audio and text. Protect it accordingly.

The bridge receives room updates over the local voice socket. A fresh
authenticated badge response is required for each control heartbeat.
After 15 seconds without an offer, an unused prompt closes. A capture
started on time can finish and retry within grace. The bridge requests a
permit before fetching audio and limits retrieval to 25 at once. A retry
uses the same question ID and checks the session, ID and SHA-256 before
confirming receipt. Firmware through 0.43.0 holds questions only in RAM.
Kube32 can monitor health independently. It does not transport questions.

While Q&A is open, a bridge can check a recording or preparing badge
again after half a second. It grants up to 25 such shorter waits per
rolling second across the room. Other badges keep the one-second wait.
The upload limit and the separate recovery path are unchanged.

## Two badges over USB

Use two idle, unassigned compact test badges on trusted cables, with Wi-Fi
off. Stop other serial clients. Run from the repo root. The command checks
both badges before starting two concurrent transfers. Each verifies a
640,044-byte generated WAV. Neither microphone starts.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.pair_voice --ports COM13 COM14
```

For a supervised voice trial, get both wearers' consent. Use the local
reader paths from the next section and install the same browser.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.pair_voice --ports COM13 COM14 --live --model LOCAL_WHISPER --device cuda --transducer LOCAL_TRANSDUCER --cpu-slots 2
```

After the checks, tap **−** on the first port within five minutes. Both
badges open for 60 seconds. Tap **+** on each, speak at **Recording**
and tap **+** to finish. Start promptly to allow time for USB transfer.
**−** during recording cancels that question. Keep both connected.

The test uses two temporary identities, one in-memory voice database and
three local headless views. **Saved** confirms receipt during this test
only. No posting, replay file or transcript log is produced. The check
compares both receipts with the two private drafts and checks the projector
stays clear. Recording overlap is a lower bound from sampled key status.
Zero means concurrent capture was unverified. A pair of USB WAV transfers
does not exercise venue Wi-Fi, wireless Opus or restart recovery.

## Time one wireless question

Run from the repo root on the same laptop as the local model. Install
Edge on Windows or Playwright Chromium elsewhere. This starts a disposable
loopback venue, a local worker and three headless dashboard views. It needs
no running pilot, Redis, Agora or hosted model. Keep the test separate from
an event. See [field measurements](../docs/FIELD.md#one-badge-first).

First use generated mono 16 kHz PCM16 WAV or a pre-encoded badge Ogg file
of at most 20 seconds. Replace the paths with local files. The CPU reader
is optional. For Whisper alone omit `--transducer` and `--cpu-slots`.

```powershell
$reader = @('--model', 'LOCAL_WHISPER', '--device', 'cuda', '--transducer', 'LOCAL_TRANSDUCER', '--cpu-slots', '1')
uv --project pilot run --locked --extra trial python -m pilot.latency @reader --synthetic GENERATED.ogg
```

The synthetic clock starts with the clip already encoded. It includes
the next bridge check, permit, local upload, decode and browser updates.
It excludes the badge, radio airtime and card write.

For hardware, use a dedicated empty enrolled 0.46+ badge with a test
card and its private Kube32 worker directory. Stop any other client using
its USB port. Clear any previous Wi-Fi profile first. Connect the laptop
to the test LAN and supply the matching `EDITH_VENUE_SECRET`,
`EDITH_WIFI_SSID` and `EDITH_WIFI_PASSPHRASE` privately. This command
issues a temporary test identity and starts a five-minute session.

```powershell
uv --project pilot run --locked --extra trial --extra card python -m pilot.latency @reader --live-usb PORT_A --state PRIVATE_FOLDER --font FONT.ttf
```

Wait for the microphone-off transfer check and **Badge open**. Lift
the badge, tap **+**, speak at **Recording** and tap **+** to finish.
Keep USB attached through verified return. The desk listens to USB for
timing messages only during capture. Audio travels over the normal
authenticated Wi-Fi path. The test uses an in-memory voice database and
never approves a question. It checks that both private views match the
stored draft and the projector remains clear. If return fails, keep the
badge at the desk for reconciliation.

All durations are milliseconds. `to_speaker`, `to_moderator`,
`to_receipt` and `to_saved` share the same start. The physical clock
starts when the laptop observes the successful post-mic USB log.
`badge_prepare` is the device-reported work within `to_clip`.
`fetch` includes the permit request. `decode` includes both readers
when paired. A missing reader is reported separately. Browser times use
the first visible text element in the page. They exclude panel scanout,
the interval from last word to microphone shutdown, and human approval.

## Recovering a question

Use the updated pilot and bridge with enrolled firmware 0.44.0 or later. **On card**
means one pending wireless question has a verified encrypted copy. **RAM only**
means leave the badge on and restore connectivity before upload grace ends.
The regular USB and provisioned HTTPS trials still use volatile audio.

For automatic recovery on 0.45.0 or later, reserve the badge's DHCP
address, use a dedicated event network and opt in at [wireless setup](#wireless-health).
Keep the original room bridge running. The laptop initiates transfers.

Firmware 0.46 tries the previous channel first without pinning the access
point. On the first recovery join it listens continuously for up to eight
seconds after IP acquisition. An unanswered join retries with normal power
saving and backoff. The bridge staggers its first link retry and a second
timeout retry by 250–750 ms each, then returns to two-second intervals. It
reconciles a pending question before offering a new window, and checks
once 200 ms after requesting the card read. The normal upload limit applies.

```powershell
uv --project pilot run --locked --extra card python -m pilot.wireless --state PRIVATE_FOLDER setup --port PORT_A --recover
```

1. After a restart, keep the original card with its badge. The screen can
   show **Question pending**. With `--recover`, a badge with a verified
   checkpoint can rejoin once for up to 90 seconds. This never extends
   the venue deadline. Without a trusted clock the badge can briefly
   associate after expiry, but the bridge enforces the signed profile
   lifetime and assignment expiry. Recovered badges cannot record again
   or resume normal health reporting until reissued.
2. The bridge checks for an existing receipt using the assignment credential.
   A match confirms the question even if the card is absent or grace has
   ended. Otherwise an active room must match the original session. The
   pilot supplies only the time left in that session. No new recording
   window starts. Reading the card consumes no upload permit.
3. **Check original card** means a read, authentication or integrity check
   failed. The bridge retries during the remaining time. A different active
   room leaves the question pending. **Closed / No receipt** means the
   badge has no confirmation. Check the private queue before asking again.
   An unreachable pilot cannot authorize recovery or declare a session expired.
4. Resolve pending clips before verified return. A signed return discards any
   remaining recovery reference even with the card removed. Once the internal
   reference is gone, inserting an old card cannot restart a transfer.

If automatic recovery is unavailable, the IP changes or the badge resets
again, inspect and issue the **same active assignment** at the [desk](#enrolled-badges).
Repeat wireless setup and restart `pilot.questions` for the original
room. Upload grace can end during this procedure. Check for a receipt
before asking the wearer to submit again.

## Venue monitor

Open the [host board](http://127.0.0.1:8781/fleet) on the pilot laptop.
Use the event ID and its operator token. The token stays in page memory
and clears on sign-out. A rotated token signs out the old session on its
next check. The fleet refreshes every three seconds.

Select **Badges** to check devices and choose the bridge room (default
**main**). **Done** or Escape closes the panel. **Start Q&A** opens the
microphone invitation without leaving the board. The countdown replaces
the Start button. A finished question appears under the name printed on
the active badge. Let attendees know about attribution before projecting
the host board. Use the separate read-only stage for an unnamed feed.

The newest card has a cyan outline. Drag a card to move it or select
one to read it in full. New questions keep arriving while you read.
**Back to table** or Escape returns to the table. The button below the
cards opens every question in the window, newest first.

Repeats bring a visible card forward in place and update its count. The board
lists up to three badge names, latest first, and counts any additional
badges. If a badge assignment ends, its name changes to **Guest**.
One window accepts questions for 60 seconds
and reserves another 45 seconds for outstanding uploads before another
window can start. The event-wide ready count shows eligible connections.
Only bridges configured for the selected room offer the invitation.

**Remove** pauses Q&A for that assignment without cancelling registration.
The server blocks new uploads, revokes outstanding permits and stops offering
sessions on the next control heartbeat. An unused wireless prompt may stay
visible until its 15-second control timeout. **Add back** restores access
to the current window, if still open, and to future windows. Previously
submitted questions remain visible.

1. Start the local pilot above and assign badges. Use the same persistent
   venue secret as the [enrolled badges](#enrolled-badges). Start the
   [local Kube32 controller](#kube32-health-monitor) and enroll its workers
   once. The dashboard requires no controller administrator credential.
2. In the monitor shell, set `EDITH_VENUE_SECRET` and run one of the commands
   below from the repository root. Replace `PILOT_DIR` with the launcher's
   absolute `--data-dir`, `STATE` with the private worker directory and
   `CA_PEM` with the pinned certificate. Add `--api-port` for a nondefault
   Kube32 port. Complete [wireless setup](#wireless-health) before using
   the Wi-Fi command. Keep one monitor per badge. Close the USB monitor
   before using those ports for check-in, return, voice or maintenance.

```powershell
uv --project pilot run --locked --extra card python -m pilot.kube32 watch --port PORT_A --port PORT_B --ca CA_PEM --state STATE --dashboard-dir PILOT_DIR
```

```powershell
uv --project pilot run --locked python -m pilot.wireless --state STATE watch --ca CA_PEM --dashboard-dir PILOT_DIR
```

3. Select **Needs attention** to find overdue or missing reports, storage
   faults, expired access, pending returns and unavailable voice links during
   an open room. Search by the first eight characters of the assignment ID.
   Filter by connection or firmware and sort by voltage or report age.
   The overview grid appears above 25 assignments. One mark represents one
   current assignment in check-in order.

**Reporting** requires a verified badge response and successful Kube32
Node and Lease updates. Scheduled Wi-Fi rest extends the 15-second deadline.
An overdue badge loses live battery and storage readings. Firmware remains
the last reported version. Charger inactive does not prove a full battery.
Loss of all reports can also mean that the monitor or controller stopped.

The continuous Wi-Fi monitor staggers its first poll for 25 or more workers
across up to four seconds. Short timed runs use at most half their duration
for this spread. A scheduled wake permits two quick retries on timeout.
An invalid reply ends those retries. Only a fresh report accepted by the
controller can restore the battery and storage readings.

**Q&A ready** counts included badges with recent authenticated voice heartbeats independently
of Kube32. A voice credential on its own shows **Waiting**. Run the
[room bridge](#wireless-qa) for wireless control. An open Q&A room,
microphone performance, upload and transcription
each need separate checks.

The operator-only endpoint `GET /venue/v1/events/{event_id}/fleet` returns
current active assignments for this event. Returned and revoked assignments
disappear. No hardware ID, contact details, audio, transcript or token is
sent to the grid. The private `fleet.sqlite3` in the pilot directory stores
only the latest successful report per pseudonymous worker. A report older
than a day or earlier than the current assignment is ignored. Protect this
directory like the venue database. Stop the monitor and pilot before removing
the cache with its SQLite sidecars at the end of the event.

## USB dashboard

### Windows desktop app

The Windows app opens the same React board in a private WebView2 window,
starts a loopback server and runs transcription locally. Install the
WebView2 runtime if it is missing. From the repository root, build the
UI and create a desktop shortcut once, substituting your model directory.

```powershell
npm --prefix frontend run build
uv --project pilot sync --locked --extra trial --extra desktop --inexact
.\pilot\desktop-shortcut.ps1 -Model LOCAL_WHISPER -Device cuda -Port COM13 -BadgeName Nathan
```

Use `-Device cpu` for CPU inference. If CUDA needs a separate library
directory, add `-CudaBin PATH_TO_BIN`. Omit the port and name to choose
badges in the app. When given a port, the shortcut saves the public name
and the unit ID of that connected badge. It follows the badge when its
port changes and ignores other boards until you add them.

Open **EDITH Q&A** on the desktop. You can add badges while the local
transcriber loads. When a badge has responded and transcription is
ready, choose **Start Q&A**. Launching the app again brings the open
window forward. The shortcut uses this checkout, its pilot environment
and the model directory. It is local to this PC. For terminal diagnostics,
run `pilot.desktop` in place of `pilot.usb_desk` below with `--extra desktop`
alongside `--extra trial`.

### Browser window

For a local hardware test, close any serial monitor on the badge port. Run
these commands from the repository root with a local Faster-Whisper model.

```powershell
npm --prefix frontend run build
uv --project pilot run --locked --extra trial python -m pilot.usb_desk --model LOCAL_WHISPER --device cuda
```

The private browser window signs in to a temporary event on this PC.
Open **Badges**, connect an EDITH badge, enter its public test name and
click **Add** next to its USB port. A blank name gets a numbered label
such as **Badge 1**. Native ESP32 serial interfaces appear as candidates.
Only add boards running EDITH. The desk waits for a reply before showing
**Ready**. Select **Done** to close the panel. To preselect known badges,
append `--ports COM13 COM14 --names Nathan Mei` using the actual ports
and display names in matching order.

### Testing in either window

Use **Start Q&A** on the PC. Attendees may ignore the screen prompt.
To send a question, tap **+**, speak when **Recording** appears and tap
**+** again to finish. **−** cancels during recording. If the badge shows
**Retry**, press **+** to try again while the window is open. The wired firmware
has a hard 60-second limit including transfer, so start early. The desk
accepts one recording per USB badge per window. A local worker transcribes
it and updates the board automatically. The host sees recording, retry
and transfer feedback without a microphone prompt on the PC. The reader
keeps the round clock visible and lets you move to older or newer questions
with the arrow keys. For larger rounds, **All questions** lets you search
by question or badge name. After the 60-second window, the board shows
how long uploads can still finish. **Start next round** clears the table.

Closing the desk window stops the USB readers and clears the in-memory
voice store. The disposable roster uses test identities. The USB test
uses a visual invitation and no conference Wi-Fi or Kube32 controller.
Use the [wireless bridge](#wireless-qa) for enrolled conference badges.

## Enrolled badges

Use the current 0.40.2 enrolled firmware with this desk. Return older badges using
their matching desk version before upgrading. Keep the board, cable and
laptop under staff control. The desk verifies the signed guest record and renders the
name. The badge verifies the venue's permission to show those pixels. Staff still
check who receives the badge. USB carries readable name pixels and this development
board stores the unit key in unencrypted flash.

### Enroll once per unit

On the private build machine, set `EDITH_VENUE_SECRET` to the venue's existing master
(at least 32 random bytes encoded as hex). Set `EDITH_UNIT_DIR` to a new private
directory outside the checkout. From the repo root, select the native ESP32-S3 USB port.

```powershell
uv --project pilot run --locked --extra card python -m pilot.enroll --port COM_NUMBER
```

Record the printed `ed33-` device ID for check-in. Keep `edith_unit.h`, binaries,
debug files and backups private. Leave `EDITH_UNIT_DIR` set before configuring a
[fresh firmware build](../firmware/edith/README.md#build) in a separate build directory
for this unit. Install it only on the matching board. A clean build without the
variable supports the display demo below. Keep the venue master across restarts.
Changing it requires re-enrollment, so reconcile all outstanding assignments first.

### Issue and return

1. Close any serial monitor or battery observer. Use the enrolled device ID in
   `POST /venue/v1/events/{event}/assignments` from step 1 above. Keep the returned
   `package.assignment_id` until the badge is back.
2. Set `EDITH_OPERATOR_TOKEN` for the event. Pin `EDITH_VENUE_PUBLIC_KEY` independently
   during trusted setup using `public_key` from `GET /venue/v1/trust-anchor`.
3. Run `issue` with a local font covering the name. Check the display before handoff.
   Provision venue Wi-Fi **after** issue. Both issue and return clear prior Wi-Fi state.
4. At collection run `return` for that same assignment. Use `inspect` if interrupted.
   Reuse the badge only when the venue reports **returned** and the badge reports **empty**.

```powershell
uv --project pilot run --locked --extra card python -m pilot.badge --port COM_NUMBER --event EVENT --assignment ASSIGNMENT_ID issue --font PATH_TO_FONT
uv --project pilot run --locked --extra card python -m pilot.badge --port COM_NUMBER --event EVENT --assignment ASSIGNMENT_ID inspect
uv --project pilot run --locked --extra card python -m pilot.badge --port COM_NUMBER --event EVENT --assignment ASSIGNMENT_ID return
```

Expiry and reboot leave the venue assignment in place. The desk retries a timed-out
identification once with a fresh challenge. Retry a lost return with the
same assignment to obtain a fresh receipt or confirm an earlier success. For `A BUSY`,
finish or cancel pending questions and wait for discovery to end. For `A LOCKED`,
verify that this board has its own enrolled image and readable NVS. Keep the
unit aside if its storage cannot be verified. For `A PANEL`, quarantine the
badge, revoke the assignment if the guest needs a replacement, then repair the
display and retry the return. There is no forced return for enrolled badges.

To repeat the bench trial, use an idle, empty, dedicated test unit with its matching
venue secret. Set `EDITH_TEST_PORT`, `EDITH_TEST_FONT` (a Latin font) and
`EDITH_BADGE_TRIAL=synthetic-only` for this run. It issues and clears two test names
using a temporary database.

```powershell
uv --project pilot run --locked --extra card python -m pytest -q -s pilot/tests/test_physical_badge.py
```

## Wireless health

Wireless monitoring reuses the [Kube32 enrollments](#kube32-health-monitor). Keep the controller
on loopback and use its existing CA and private state directory. Stop
the USB monitor first. Use the venue key without a controller administrator
token. Never run both monitors against the same Node.

1. Connect the badges to the desk after issuing the guests' cards. Supply
   `EDITH_WIFI_SSID` and `EDITH_WIFI_PASSPHRASE` privately to the setup
   process. Use a 2.4 GHz WPA2-Personal network with a private IPv4
   address and a passphrase of 8–63 bytes. The laptop must be able to
   send unicast UDP to port 39338 on each badge and receive replies.
   Check client isolation. Reserve each DHCP address for the event.
2. Run setup on trusted USB. Keep serial logging off. The default session
   lasts four hours. Use `--ttl` for 60–86400 seconds. For slower sampling
   during breaks, add `--rest 30` to turn the station off for 30 seconds
   after each answer. The supported rest range is 15–120 seconds.

```powershell
uv --project pilot run --locked --extra card python -m pilot.wireless --state PRIVATE_FOLDER setup --port PORT_A --port PORT_B
```

3. Clear the network variables from the shell. The signed `.wifi` files
   contain a pseudonymous device ID, address, session challenge and rest
   interval. A recovery profile adds the original expiry. Keep these files
   private. Neither a network password nor a Kube32 token goes into the
   desk profile. By default Wi-Fi settings live only in badge RAM.
   `--recover` allows encrypted internal storage of the Wi-Fi credentials
   with a pending question and cannot be combined with `--rest`.
4. Run the monitor. It needs no open serial port. Add `--once` for one
   round of live checks, or `--api-port` for a different controller port.
   Setup verifies association. This step verifies actual reachability.

```powershell
uv --project pilot run --locked python -m pilot.wireless --state PRIVATE_FOLDER watch --ca CA_PEM
```

On 0.39.1 or later, add `--trace --duration 180` to collect three minutes of
[activity counters](../firmware/edith/power/README.md#wireless-activity-trial)
in a separate private CSV per badge. The monitoring deadline stops polling.
The independent badge session still expires at its configured lifetime.

The bridge verifies fresh encrypted replies independently before renewing
each Lease. In rest mode it reports `BadgeResting`, requests a Lease of
15 seconds plus the rest interval and skips scheduled polls while the
station sleeps. Missed replies never renew a Lease. Bluetooth and Q&A
take priority and can temporarily cause Unknown status. A longer outage
can add up to 65 seconds of retry delay before the next association.
Changing DHCP addresses or restarting the badge requires fresh health setup.
The monitor only reports health. [Signed updates](UPDATES.md) have a
separate staff command for returned, empty badges.

5. Stop the monitor and clear the sessions and local profiles. Setup
   runs per badge. If one fails, clear any already set up before retrying.
   Check-in, return, expiry and reboot also clear the badge side.

```powershell
uv --project pilot run --locked --extra card python -m pilot.wireless --state PRIVATE_FOLDER off --port PORT_A --port PORT_B
```

## Bluetooth trial

Use two separately enrolled compact badges on private USB cables. Issue
two distinct synthetic assignments in the same event with at least 90 seconds
remaining. Close other serial tools. With the event operator token set as above,
run from the repository root.

```powershell
uv --project pilot run --locked --extra card python -m pilot.ble_trial --event EVENT --central PORT_A ASSIGNMENT_A --peripheral PORT_B ASSIGNMENT_B
```

The command verifies both USB proofs with the venue, loads a single-use ticket
and opens both 45-second discovery windows. The badges authenticate over Bluetooth.
The laptop only checks the two results. Keep USB logs and response bodies private.
Expect **Verified** and **No details shared** on each screen. Require both
confirmations and two clean radio shutdowns before counting a pass. Swap the
roles and repeat. Finally return both badges through the normal desk procedure.

If either side fails, let both windows end and retry with a fresh ticket.
If setup stopped before discovery, wait 20 seconds for any staged ticket to expire.
This supervised trial uses no microphone, Wi-Fi, meeting storage or email.
It requires two physical units to validate the radio. For the host tests, run
`uv --directory pilot run --locked --extra card python -m pytest -q tests/test_ble_trial.py`.

## Meeting confirmation and undo

For the Batch 035 practice flow, use two badges with at least 155 seconds left on both
synthetic assignments. Follow the Bluetooth trial setup above. Run the command
when both wearers have the badges in hand.

```powershell
uv --project pilot run --locked --extra card python -m pilot.ble_trial --event EVENT --central PORT_A ASSIGNMENT_A --peripheral PORT_B ASSIGNMENT_B --meet
```

1. Compare the two four-digit codes. If they differ, press **−** to skip.
2. Press **+** on one badge. Check that it waits. Press **+** on the other
   within 30 seconds. Both should say **Connected**.
3. Press **−** on either badge while the 30-second undo countdown runs.
   Both should show **Undone**. The desk must report the same result.
4. Repeat with roles reversed and let the countdown finish to see **Confirmed**.
   Withhold one approval on a separate run and expect **Skipped**.
5. Return each assignment. If the desk reports an unconfirmed link, wait for
   both radios to stop, check the USB connections and request a fresh trial.

The desk only starts the trial and checks outcomes. The buttons and encrypted
Bluetooth link handle both decisions. The trial ends without saving a contact.

## Saved meetings

Use two enrolled badges running 0.36.0 or later and synthetic assignments. Keep the venue
database and its secret for the whole trial, including restarts. Follow the
same setup and timing as the practice flow, then choose `--save` in place of
`--meet`. The desk still selects the pair. Each attendee compares the code
and chooses **Save** with **+** or **Skip** with **−**. Either can undo for
30 seconds. Only **Saved** means both badges reported a local commit.

```powershell
uv --project pilot run --locked --extra card python -m pilot.ble_trial --event EVENT --central PORT_A ASSIGNMENT_A --peripheral PORT_B ASSIGNMENT_B --save
uv --project pilot run --locked --extra card python -m pilot.badge --port PORT_A --event EVENT --assignment ASSIGNMENT_A sync
uv --project pilot run --locked --extra card python -m pilot.badge --port PORT_B --event EVENT --assignment ASSIGNMENT_B sync
```

1. In a controlled test, restart both badges after **Saved**, before either
   sync. An `expired` card with a pending queue still belongs to its original
   assignment. Reissue that assignment to resume wearing it, or sync directly.
2. Sync one badge. Check the venue for one pending encounter. Sync the other
   for one saved encounter. Repeat both syncs. The receipt IDs stay the same.
3. Run `return` for each badge. It repeats sync, obtains a wipe authorization
   for the complete inventory, checks that the badge is empty and completes
   the venue return. Sync alone leaves each badge's copy intact.

If a write or link fails, sync both badges before retrying. A single approval
stays pending. A held receipt needs staff review. Never reassign a badge that
cannot prove a successful return. The queue holds 21 approvals per assignment.
The pilot has no automatic Wi-Fi sync or live email delivery.

## Name card

This display-only demo is for unenrolled firmware. Enrolled units reject these commands.

Use a synthetic assignment from step 1 and a trusted check-in laptop. Match the physical
badge label and USB port to the device ID at the desk. The software cannot verify this
physical mapping yet. Release the serial monitor or battery observer first.

Set `EDITH_OPERATOR_TOKEN` in the private operator environment. Pin the venue's
Ed25519 public key as `EDITH_VENUE_PUBLIC_KEY` (hex) during trusted setup. The local
venue exposes it at `GET /venue/v1/trust-anchor` under `public_key`. Keep the pin
independent of the assignment. Supply a local TrueType font covering the guest's name.
The command uses the first face of a collection. A name that cannot fit at 16 px
or larger is rejected. Check the rendering with the wearer.

```powershell
uv --project pilot run --locked --extra card python -m pilot.name_card --port COM_NUMBER show --event EVENT --assignment ASSIGNMENT_ID --device DEVICE_ID --font PATH_TO_FONT
uv --project pilot run --locked --extra card python -m pilot.name_card --port COM_NUMBER clear
```

The laptop fetches the active assignment from the local pilot on port 8781, checks
the signature, IDs and lifetime, and sends the rendered name. The badge can display
it offline for up to 24 hours, bounded by the remaining assignment lifetime. An
offline badge cannot learn of revocation. Clear it at the desk before handing it on.
If clearing is unconfirmed, keep the badge at the desk and retry when idle.

The device trusts USB. These commands handle the name display only. The venue's
return procedure still requires reconciliation and wipe proof. Never treat a display
acknowledgement as proof of return. Set `EDITH_TEST_FONT` to a local Latin font and
run `uv --directory pilot run --locked --extra card pytest tests/test_name_card.py`
to include the optional rendering check.

## Badge protocol rehearsal

On Windows with MSVC and ESP-IDF available, run these commands from the repository root.

```powershell
.\firmware\edith\venue_link\test.ps1 -IdfPath $env:IDF_PATH
$env:EDITH_PROTOCOL_LIBRARY = (Resolve-Path firmware\edith\venue_link\.host-build\venue_protocol.dll).Path
uv --directory pilot run --locked pytest -q
```

The optional protocol tests run the compiled C client against the mounted pilot.
They drop an acknowledgement after commit, interrupt an upload before commit
and simulate a 429 with a one-second retry instruction. Each case must yield
one receipt. Two approvals of the same operation must produce one visible
question. One adapter runs in process and another uses a real TLS socket on
loopback. No radio is needed.

For real local inference, also set `EDITH_SYNTHETIC_WAV` to an absolute path to
a synthetic 16 kHz mono PCM16 test question of at most 20 seconds and
`EDITH_LOCAL_MODEL` to a local Faster-Whisper model directory. Run the same
command with `--extra trial` before `pytest`. Without these two variables
the test uses a generated WAV and a fixed transcript. The temporary SQLite
database contains the supplied audio, so use synthetic material only.

## One-badge HTTPS rehearsal

Run from the repository root. This short-lived trial creates its own check-in,
assignment, local databases and certificate authority. Each run uses one
synthetic guest. It needs no ticketing account, venue credentials, Redis,
external speech service or cloud delivery. Stage the [local readers](../voice/bench/ASR.md#local-worker-and-load-test)
and the compiled client above first. Windows uses the installed Edge browser.
Other hosts require Playwright Chromium and their own host protocol library.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$reader = @('--model', 'C:/models/malaysian', '--transducer', 'C:/models/scicom-v6',
            '--device', 'cuda', '--workers', '4', '--batch-size', '4', '--cpu-slots', '1')
uv --project pilot run --locked --extra trial python -m pilot.trial @reader --protocol $env:EDITH_PROTOCOL_LIBRARY --synthetic-wav C:/fixtures/mixed/9.wav
```

The command above uses loopback only and leaves serial ports closed.
Use a trusted local build of the native library. The test posts a permit
request and sends PCM over HTTPS, drops the acknowledgement and gets the
original receipt on retry. One local decode must produce exactly one
question on the board without any review action. The trial checks the
wording in memory and reports timing without printing it. With two
readers the synthetic check also requires usable text from both.

In the earlier three-view benchmark on an RTX 3060, synthetic fixtures 1 and 9 from the
[mixed set](../voice/bench/rojak-references.txt) took 1.91 and 1.79 seconds
from submission to matching projector text. Fixture 10 failed the paired
check because the primary returned no usable text. These are single-question
trials. The replay waits a full second after the lost acknowledgement
(the upper end of badge jitter) before recovering the receipt and starting
both readers. The slower reader determines when review can begin. Timings
exclude speech capture, model loading, Wi-Fi and human moderation. Check
[phrase retention](../voice/bench/ASR.md) separately from delivery.

## One-badge USB rehearsal

This runs the local pilot and one React board in a disposable session.
Build [the frontend](../frontend/README.md) first. Use one idle compact
test badge, keep both keys released, and close other serial monitors.
Use a local model directory and substitute the actual USB port.

To show the Q&A prompt on the badge while the laptop submits a **synthetic**
question, set `EDITH_PROTOCOL_LIBRARY` as in the [protocol rehearsal](#badge-protocol-rehearsal).
Use an existing mono PCM16 16 kHz fixture of at most 20 seconds.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.trial --model LOCAL_WHISPER --protocol $env:EDITH_PROTOCOL_LIBRARY --synthetic-wav GENERATED.wav --prompt-usb COM13
```

Leave the buttons alone. The test waits for the board to confirm Q&A open,
checks that the synthetic question automatically appears exactly once
and returns the badge to idle. It never requests a recording from the badge.
The USB state check cannot verify LCD pixels or room acoustics. Omit
`--prompt-usb` to run the same synthetic test without contacting a board.

For **one real question** with the wearer's consent, run

```powershell
uv --project pilot run --locked --extra trial python -m pilot.trial --model LOCAL_WHISPER --bench-usb COM13 --consent-test-recording
```

Once the reader is ready, tap **−** once within five minutes. This starts
the session and opens one dashboard. Wait for Q&A Open on the badge,
then tap **+** promptly.
Speak after **Recording** appears. Tap **+** again to finish, or **−** to
cancel during recording. Allow time for the transfer inside the 60-second
badge window. The USB bridge verifies the recording and receipt. As soon
as transcription finishes the question appears on the screen. The board
stays open for up to 60 seconds. The temporary
voice store runs in memory. The test uses neither conference Wi-Fi nor hosted
transcription. Use the wireless trial below to measure the radio path.

## Physical trial

Use the compact [live firmware](../firmware/edith/question/README.md#opt-in-live-pilot)
and a trusted network where the badge can reach the laptop. Keep the serial
port free, including from the battery observer. The listener accepts a
specific private IPv4 address on the laptop. Choose a reachable port.
The pilot does not modify firewall rules, system trust or the badge firmware.
Windows may block incoming connections. The first physical run still needs
to verify network reachability, badge clock and TLS certificate acceptance.
Supply `EDITH_WIFI_SSID` and `EDITH_WIFI_PASSPHRASE` in the operator's private
environment. Never place them in command arguments or commit them.

First confirm the badge can reach the laptop over 2.4 GHz Wi-Fi. The
laptop can use another band on the same LAN. Use the laptop's reachable
private IPv4 address and substitute the actual USB port in both commands.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.trial --badge-ip 192.168.1.20 --badge-port 9443 --check-usb COM_NUMBER
```

The check uses a fresh session, a fixed pattern the size of a 20-second
question and no microphone or speech model. A pass requires a matching
receipt on the badge and the full pattern on the laptop. The badge
clears its test settings and the trial discards the in-memory database.
An assigned Wi-Fi address alone is insufficient. For TCP timeouts, check
the laptop address, client isolation and inbound access to the selected
port. For a TLS error, check the operator clock and trust configuration.

After the check passes, use the same reader settings as the local rehearsal.

```powershell
uv --project pilot run --locked --extra trial python -m pilot.trial @reader --badge-ip 192.168.1.20 --badge-port 9443 --live-usb COM_NUMBER
```

This command explicitly provisions and arms one badge over USB. It starts
the local models and dashboard before arming. The HTTPS listener accepts only
the permit and audio upload routes under `/voice`. The separate operator
listener stays on loopback. The trial signs the single dashboard in with a
read-only screen credential.

Press **+** to begin. A second **+**, the silence detector or 20 seconds
finishes and sends a usable question. **−** cancels during capture.
The completed transcript appears immediately and the trial closes 60 seconds
later. The disposable trial keeps speech and transcripts in memory. A crash
loses them even after a receipt. Use the persistent launcher for venue data.
On normal exit the test roster database and TLS files are removed. Badge credentials
expire in RAM. If the trial is interrupted, wait for expiry or clear the
badge using the [provisioning tool](../firmware/edith/venue_link/README.md).
## Kube32 health monitor

Batch 037 uses the [Kube32 host control plane](https://github.com/NathanHor22/kube32-test-re-version-5/tree/98ce5b58a6c790c2884d0300f566b52afc3da76a)
and two enrolled compact badges over private USB. Each physical badge signs
its own health. The laptop operates one Kube32 Node and Lease per badge.
All Nodes in this trial are cordoned with zero pod capacity. The bridge has
no inbound listener, pod runtime or access to meeting receipts. The separate
[maintenance tool](UPDATES.md) checks the same worker identity and readiness.

1. Use an isolated test controller on the same laptop with persistent storage,
   HTTPS, a private administrator token and the API confined to loopback.
   The tested host options were `--role control-plane --tls --enable-flash
   --data-dir data --node-name venue-test --ingress-port 0`. Set `--port`
   on the host and `--api-port` below for a nondefault port. Keep the host
   data directory and certificate across restarts. Verify the listener before
   use. The upstream simulator can bind to all interfaces.
2. Set `EDITH_VENUE_SECRET` as for badge enrollment. Use the controller's
   trusted public certificate in PEM format for `--ca`. Restrict `--state`
   to the operator's account outside the checkout. Connect each board on
   its own native USB port and close serial tools.
3. Set `KUBE32_API_TOKEN` only for the one-time `enroll` command. It
   authenticates the unit before creating a cordoned Node and requesting
   its scoped [worker credential](https://github.com/NathanHor22/kube32-test-re-version-5/blob/98ce5b58a6c790c2884d0300f566b52afc3da76a/docs/api-reference.md#worker-credentials).
   Keep the resulting token files private. Existing credentials are never
   rotated automatically. If setup is interrupted, reconcile the corresponding
   Node and WorkerCredential on the controller before enrolling again.

```powershell
uv --project pilot run --locked --extra card python -m pilot.kube32 enroll --port PORT_A --port PORT_B --ca CA_PEM --state PRIVATE_FOLDER
```

4. In a shell with only the venue secret, start monitoring. Add `--once`
   for a single verified sample per badge. Press Ctrl+C to stop. Stop the
   monitor before check-in, Bluetooth trials, voice capture or badge return.
   A busy port cannot renew its lease. Restart monitoring when the ports
   are available. If Windows renumbers a device, pass the new port.

```powershell
uv --project pilot run --locked --extra card python -m pilot.kube32 watch --port PORT_A --port PORT_B --ca CA_PEM --state PRIVATE_FOLDER
```

Every five seconds the bridge asks each board for a fresh signed sample,
checks its identity and cordon, patches the Node and renews its 15-second
Lease. The Node's Ready message shows firmware, uptime, battery millivolts,
charger state and free internal heap. Storage failure reports Ready=False.
When a badge stops answering the controller marks its readiness Unknown.
The next valid report restores readiness. Controller restarts require the
same trust anchor and persisted enrollments. Deleted Nodes, revoked credentials
and removed cordons require operator attention. The controller cannot tell an
unplugged USB port from deliberate sleep in this pilot.
