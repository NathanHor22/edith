# EDITH — compact badge firmware

*Even in denial I'm the hero.*

ESP-IDF firmware for the Waveshare ESP32-S3-LCD-1.54 without touch.

## 0.63.0 on the badge

- Before check-in, the badge gives one instruction, **Check in at desk**.
  A charging desk badge shows its battery and a single status instead.
- After check-in, lift the badge to see the current or upcoming talk.
  **Back** returns through earlier talks to your name. **Next** appears
  only when another talk is available. You can also open **Agenda** from
  your name. A glance lasts six seconds and browsing lasts 15 seconds.
- For live Q&A, press **Ask** or **Dismiss**. If you have to wait, the
  badge shows your position. Press **Speak** when called. While **LIVE**,
  either button ends the turn. The one-minute limit still applies.
- For a named board question, the badge says your name will show before
  you start. Press **Post** to submit. The badge displays **Posted on the
  board** only after the venue confirms it. If you reach the time limit
  without posting, the badge offers ten seconds to post or discard.
- The left and right labels match the physical keys. Passive confirmations
  have no button bar. During a session the battery stays in the corner.

## Charge indication

Tap Power to wake the badge. During charging, the desk screen shows a bolt
and **Charging**. It shows **Checking** during the final observation minute,
then a checkmark and **Fully charged**. Charging and Checking cap the estimate
at 99%. A question mark indicates an unavailable reading. An idle badge on a
computer USB data port wakes briefly and chimes once per connection.
See [how the badge confirms completion](power/README.md#charge-indicator)
for the timing and limits on wall adapters and after a restart.

## 0.61.0 battery run

A desk can [arm a single timed run](power/README.md#timed-battery-run)
on an empty badge. The recorder is normally off. It saves elapsed time,
screen activity, terminal voltage and charge status on microSD without
keeping the radio on. A disconnect or reboot requires checking the last
saved row before interpreting the result.

## 0.60.0 wireless rehearsal

The [venue service](../../docs/STAGE.md) selects one mode per session.
Press **Ask** or **Dismiss**. Live requests keep one queue position.
A called wearer presses **Speak** before going live. On the board,
**Finish** submits a named question and **Discard** cancels. The mic
cuts off at one minute in either mode. The older USB trial keeps its
own limits. During an active break the venue can lease a short-lived
alias for [passive proximity](../../docs/INTERNAL-REHEARSAL.md).

## 0.55.1 · Retired private voice notes

The name card and wireless Q&A no longer offer a double-tap action. The
old remote note prompt is rejected. Previously saved items remain eligible
for [recovery](../../pilot/README.md#offline-note-queue). The existing Q&A
pilot still captures a completed question. See the [live microphone
plan](../../docs/LIVE-QA.md) for the next firmware work.

## Phase 11A · Screen controls · 0.55.0

Tap **Power** to show the card for 12 seconds. Tap again to put the display
to sleep immediately. A lift gives a six-second glance. Put it back in its
original resting position and the display can sleep early. During a recording
or meeting decision the prompt stays visible. Holding **Power** for two
seconds still releases the battery latch. USB can keep the badge powered.
Pickup works only while the badge has power.

The microphone, speaker and Bluetooth start off. Wi-Fi stays off unless a
pending question has a one-use recovery profile. A two-second PLUS press or USB
command `b` starts one 45-second Bluetooth discovery window. The identity card works
without PSRAM. On the test badge, the Q&A image detected 8 MiB.

## Speaker cues · 0.54.4

The [cue generator](audio/cues.c) plays short, tapered sweeps on the
compact badge. It uses the ES8311 output and an attached speaker.
It clocks out 200 ms of silence after enabling the NS4150B to allow
for the [typical 120 ms startup](https://datasheet.lcsc.com/lcsc/Shenzhen-Nsiway-Tech-NS4150_C189961.pdf#page=3).
The durations below are the audible portions.

| Event | Sound | Meaning |
| --- | --- | --- |
| Power-on | 140 ms rise | The badge has started. Wakes and software restarts stay quiet. |
| Both badges finish | 110 ms fall | The exchange completed after the undo period. A practice exchange still shares no details. |
| Question recorded | 80 ms rise | A usable recording entered the queue. Look for **Saved** to confirm delivery. |
| Fully charged | 180 ms rise | The idle badge observed the end of charging on a USB data port. |

No sound announces a session or the start of recording. Retries,
weak or cancelled questions and incomplete exchanges
stay quiet. A capture request interrupts playback. The display remains
the source of status if the speaker is absent or a cue is dropped.

With an idle, returned badge connected by USB, run this from the repo
root, replacing `PORT` with its serial port.

```powershell
uv --project pilot run --locked --extra card python -m pilot.sounds --port PORT
```

Listen for the first three sounds in table order, about a second apart. The
framed commands `I SOUND 1` through `I SOUND 3` play the normal cues
without opening the microphone or creating an exchange or question.
On 0.62.0, send the separate command `I SOUND 4` to audition just the
completion chime without changing charge status.
An `OK` reply confirms the audio driver finished. Check volume and
speaker connection by ear.

For a single louder beep, keep the badge away from your ear and add
`--beep`. This explicit USB test (`I BEEP`) wakes the display and ramps
up a 1 kHz tone for a two-second test. It leaves the microphone off.
The normal cues keep their original volume. Both USB checks require
an idle badge with no active assignment, pending records or update.

On one enrolled badge, temporary instrumentation measured the same
1 kHz tone before and after a speaker swap. The electrical reference
was present both times. Only the replacement produced clear microphone
readings and an audible beep. The [schematic](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-1.54/ESP32-S3-LCD-1.54-Schematic.pdf)
shows that the reference is upstream of the amplifier. A silent test
can still indicate a fault in the speaker, lead or plug. The measurement
command is absent from 0.54.4.

The host tests check event selection, durations, amplitude and silent
endpoints. On a compact test unit, check the level and listen for clicks
at power-on, verify a silent lift, complete an exchange, then try a valid
question, a cancellation and a quick repeat. Verify the captured audio
contains no cue and that a replayed upload makes no sound.

## Four-way screen rotation

When the lower edge of a hanging badge comes up past horizontal and stays
above the lanyard edge, the display turns 180° for the wearer. The two side
positions turn the content by 90° or 270°. Returning to the hanging position
restores 0°. These are the only four display positions. The sensor measures
tilt and cannot tell who is looking. Near flat, face down or between two
edges the badge keeps its last stable orientation.

The [rotation filter](src/rotation.c) uses the existing 50 ms accelerometer
poll. It requires a stable direction for 200 ms, with a clear dominant axis,
before changing the display. A failed reading or a gap over 100 ms breaks
the hold. Rotation keeps working while the panel sleeps so a normal
lift can wake directly into the new position. Turning alone never
requests a wake, extends a timeout or changes a button assignment. All
cards share the same rotation step. The separate touch target is unchanged.

The [host tests](host_test/test_host.c) exercise all four directions, a
wearer flip through the lift detector, ambiguous poses, an interrupted
hold, tick wrap and all 57,600 pixel positions in each orientation. The
0.53.1 mapping corrects an inverted first trial. It uses positive Y for
the top edge up, negative X for the right edge up and negative Z for
screen up. The wearer confirmed the corrected flip on the test badge.
Check all four physical edges on the assembled badge before deployment.

### USB rotation test · 0.53.1

For a returned, idle compact badge, run this from the repository root
with the selected badge's USB port and the pilot card dependencies.

```powershell
uv --project pilot run --locked --extra card python -m pilot.rotation --port COM14
```

Hold each edge uppermost for two seconds. Check that the text is upright
in each position. The check uses `w` every four seconds to keep the screen
lit. It stops at four confirmed orientations or after 90 seconds. It reads
no audio and changes no assignment. To check lift-to-wake separately,
let the badge hang while the panel goes dark, then immediately bring
the lower edge up toward your face. Repeat from a desk.

USB `o` reads one line without changing the wake timer.
`O <imu_ok> <x_mg> <y_mg> <z_mg> <selected> <drawn> <backlight> <lifts>`
reports the latest sensor sample, selected angle, last fully transferred
frame angle (−1 for no completed draw or a failed transfer), last successful
backlight command and lift count. Only a stable, matching, lit frame counts.
These checks cannot verify the physical orientation of the glass or whether
the backlight actually illuminated.

## Batch 080 · Idle work and power

The idle audio worker sleeps until a notification or a one-second maintenance
timeout. After a successful recording screen draw, capture wakes it directly.
Card reads, retirement and USB exports also wake it. The task advertises its
wait under the same lock as the request, so a request just before sleep is
retained. The agenda caches the next reminder deadline and still checks
visible card expiry and deliberate taps every loop.

At the test build's 100 Hz RTOS tick, the previous idle delay of two ticks
allowed about 50 checks per second. The new timeout allows about one per
second in the absence of requests. This estimate covers one task only.
The main loop still polls keys every 10 ms and motion every 50 ms. The
display timeout, Wi-Fi availability, ADC and encoder settings are unchanged.
Compare battery-side traces for the same day on each build with
[`fleet.power`](../../fleet/power.py) before claiming a runtime gain.

## Button handling

During wireless Q&A, tap **+** once after **Open** appears. A second
detected contact cancels the request even when too brief to debounce.
If the badge stays at **Open**, release, pause briefly and try again.
A tap can last up to 350 ms. The badge waits 360 ms after stable release
to reject a second press. Stopping a recording bypasses this wait.
USB bench capture retains its original single-press behaviour.

On the name card hold **+** for two seconds to discover or tap **−** for
an introduction. No gesture crosses a prompt or wearer change.

## Batch 076 · Personal agenda

After [desk setup](../../pilot/README.md#personal-agenda), tap **+** once
on the name card to see the next session and room. The schedule can show
silent reminders while offline. Reload it after a reboot or reissue.

## Recovery from older badges

A desk return remains blocked until outstanding encrypted notes have
synced to the original assignment. The firmware accepts only the legacy
NEXT, FETCH and COMMIT operations under the NOTE prefix. New note storage
is compiled only for host tests that create pre-upgrade fixtures.

## Batch 046 · Encoding during capture

The wireless path compresses complete frames while the wearer speaks.
The microphone still requires a visible prompt and a physical **+**.
The badge finishes and checks the recording before any storage or transfer.
While idle, send `Q PACED probe` over USB to supply a generated frame
every 20 ms. The reply `Q PACED 51714 <input_ms> <tail_ms>` separates
the simulated speaking time from the remaining encoding time. Use
`Q OPUS probe` for the same input supplied all at once. Neither probe
activates the microphones, writes the card or sends audio over Wi-Fi.

Real wireless captures log elapsed milliseconds for final encoding,
buffer cleanup and hashing, card staging, and the commit decision.
Check the Opus and backup flags before interpreting those timings.

## Batch 045 · One automatic reconnect

Use [wireless setup](../../pilot/README.md#recovering-a-question) with
`--recover` for an enrolled Q&A badge. The trusted desk sends `A AUTO` with
a distinct signing label. Normal `A JOIN` stays RAM-only. A verified
wireless recording can include the SSID, passphrase, voice session seed
and the remaining upload time in the **encrypted internal reference**.
The removable file still contains only encrypted audio.

On boot, a healthy badge checks the assignment, rewrites that reference
without the network fields and verifies the committed result **before**
starting Wi-Fi. A failed write prevents connection. An interrupted or
second restart can require a desk retry. The shorter record remains
compatible with the 0.44 recovery procedure.

The radio has up to 90 seconds, further bounded by the upload time left
at capture. Repeated polls and association retries cannot renew it. A
cold boot has no trusted wall clock, so a stale badge can briefly associate.
The desk checks absolute link and assignment expiry. The server verifies
the current credential, session, room and receipt before allowing a retry.
The badge limits traffic to the saved question. An `OPEN` offer is a poll,
and there is no name restoration, microphone activation, health listener
or OTA listener. A completed reply drains before Wi-Fi shuts down.
Expiry of the radio budget alone leaves the question available for the desk.

## Batch 044 · Pending wireless question

An enrolled badge has one recovery slot. After capture and encoding, the question
worker writes only AES-256-GCM ciphertext into a new `EDITH044/*.BIN` file.
It verifies the full length, authentication tag and original SHA-256 after
sync, close and reopen. The card mounts only during an operation. The same
lock serializes the separate [test journal](#test-journal) commands in
`EDITH003`. Neither path formats a card.

While holding the question lock, the worker rechecks the capture generation and
deadline. Only then does it commit an encrypted reference in the badge's NVS.
That reference contains the per-clip key, assignment, session, question ID,
digest, size and time left when recording started. Its wrapping key derives
from the enrollment secret with a separate purpose label. The badge displays
**On card** only after verifying this commit. **RAM only** means the live upload
can proceed but a reboot loses the recording. Uncertain NVS writes block
further handoff until reconciliation on boot.

On restart the reference pins the owner even if the meeting outbox is empty.
The badge never searches a card for questions. The [desk recovery procedure](../../pilot/README.md#recovering-a-question)
checks the original session before requesting a read. Restoring never arms the
microphone. USB recording and export stay blocked while a wireless clip is pending.

Confirmation, cancellation, expiry or signed return removes the internal
reference before best-effort cleanup of the authenticated file. An interrupted
write, removed card or failed cleanup can leave an encrypted file behind.
This is logical removal. Flash remanence, extraction of the enrollment secret
and restoring old flash snapshots remain outside this pilot's protections.
Keep cards and badges under staff control and use synthetic data for testing.

Run `question/test.ps1` with MSVC after building the firmware. The host tests
use the PlatformIO mbedTLS sources, real temporary files and simulated NVS.
Set `PLATFORMIO_CORE_DIR` for a non-default PlatformIO installation.

## Batch 043 · Smaller wireless questions

The microphone shuts down before **Preparing** appears. The badge encodes
one valid question as Ogg Opus in PSRAM. The wearer can press **−** to
discard it during preparation or before transfer starts. The desk receives
the same bytes on every retry. If compression fails the badge can send
the original WAV. Update the pilot with its locked dependencies first.

On an idle badge, send `Q OPUS probe` over trusted USB. The test encodes
a generated 20-second pattern without a microphone, network session or
saved question. Expect `Q OPUS 51714 <milliseconds>`. An allocation or
encoder failure reports `Q ERROR codec`. Measure on the target before
planning a room trial. See [encoder tests](audio/README.md#wireless-compression).

## Batch 042 · Wireless Q&A

After check-in and active Wi-Fi setup, a [room bridge](../../pilot/README.md#wireless-qa)
can display **Open** on enrolled badges. Lift to wake and tap **+** once.
Wait for **Recording** before speaking. Tap **+** again to finish or **−**
to cancel before upload. A held key or a key used to wake the panel cannot
start capture. A quiet input can be retried while the room is open.

The badge listens on TCP 39342 while eligible. Each request is bound to the
assignment, Wi-Fi session and a fresh challenge. The encrypted reply carries
status, a requested clip or a generated test pattern. The microphone has no
remote start command. Recording lasts at most 20 seconds. In 0.42 and 0.43
the clip lived only in PSRAM. Start with a short supervised
trial. Check [field results](../../docs/FIELD.md) before scaling up.

## Batch 040 · Supervised Wi-Fi updates

The [maintenance desk](../../pilot/UPDATES.md) requires a matched rollback
bootloader, a registered badge and a release verifier. Builds without both
`EDITH_UNIT_DIR` and `EDITH_UPDATE_DIR` omit the wireless installer. A fresh
build is required when changing either directory or the rollback setting.
The unit accepts an update only while empty and idle on trusted USB. It
verifies the entire encrypted transfer in PSRAM before writing the inactive
application. A trial must pass the desk checks within 90 seconds of update
initialization. A reboot before acceptance restores the previous application.

## Batch 039 · Power and repeated reconnection

The compact build uses [ESP-IDF dynamic frequency scaling](https://docs.espressif.com/projects/esp-idf/en/v5.5.3/esp32s3/api-reference/system/power_management.html)
with an 80 MHz minimum and a 240 MHz maximum as of 0.46. The RTOS and
drivers can request higher clocks. Automatic chip light sleep stays off
to preserve USB, touch-free wake and key handling. The panel sleeps
independently of the processor. See [screen timing](#behaviour).

While rejoining, the station tries its last successful channel first.
The hint clears on a failed association or a new session. From 0.46,
an opted-in pending question can retain it in the sealed one-use profile.
The bridge waits for the requested rest plus a short rejoin allowance
before polling. A sleeping station with a poll due keeps its receiver
available for address resolution for up to four seconds after rejoining.
After two failed attempts, normal modem sleep and backoff resume.
Active mode keeps the five-second interval.
Use a [wireless activity trial](power/README.md#wireless-activity-trial)
to compare schedules. Current draw requires a separate meter.

## Batch 038 · Wireless health

After check-in an enrolled badge can accept a temporary
[Wi-Fi session](../../pilot/README.md#wireless-health). The trusted USB desk
verifies the board and requests a one-use challenge with `A SEED`. The
signed `A JOIN` binds that challenge to the network, lifetime and rest
interval. USB carries the passphrase, so use a trusted desk with serial
logging off. `A NET` reports the current DHCP address or station state.
`A OFF` forgets the session. `A REJOIN` forces a disconnect for bench tests.
None of these commands is available over the air.

Only a valid poll on UDP 39338 elicits an encrypted health response.
A per-session key authenticates the request. A separate key protects
the response with AES-256-GCM and binds it to the full request. The
increasing request counter survives sleep and retries. Power loss
invalidates the session. Re-run setup after a reset or a desk clock
rollback. The unprovisioned board never starts a fleet radio.

The station uses modem sleep while connected. Optional rest stops
and deinitializes the radio after a reply. The badge releases Wi-Fi
before Bluetooth discovery or a Q&A transfer. It also stops the
station on disconnect, a 14-second join timeout or 40 seconds without
a verified poll. Retries wait 1, 2, 4, 8, 16, 32 and then 64 seconds
plus up to a second of jitter. A valid poll resets the backoff.

## Batch 037 · Kube32 health

The [desk bridge](../../pilot/README.md#kube32-health-monitor) requests
`A HEALTH` with a fresh 32-character lowercase hex challenge. An enrolled
board signs a versioned response with its unit key. It includes the challenge,
firmware version, uptime, last battery voltage estimate, charger flag, free
internal heap bytes and storage readiness. The USB response contains no
guest record, radio ticket or hardware ID. An unenrolled build refuses it.
An active question blocks the request. The query leaves the assignment
challenge intact and needs no background task, radio, display wake or flash
write. It reads the existing one-second power sample. Missing or stale
readings report unknown. An inactive charger alone cannot establish a full
battery. The Kube32 client and its worker credentials stay on the laptop.

## Batch 036 · Saved meetings

Use the [save trial](../../pilot/README.md#saved-meetings) on enrolled boards.
`A SAVE` binds the venue ticket to this assignment, the peer assignment,
consent version and field mask. Both sides derive the same encounter ID from
the first 16 bytes of SHA-256 over the full ticket. The code on screen is
only for comparison. Once both undo windows expire, each badge commits its
approval and reads it back before telling the peer. **Saved** requires both
writes. **Pending** requires desk reconciliation. A lone signed receipt
cannot save a contact at the venue. During the countdown either wearer
can still undo. A reset before the two finish votes never implies approval.

The enrolled build uses the `edith36` namespace in the existing NVS partition.
It encrypts one bounded snapshot with AES-256-GCM using a per-unit derived
key, a random boot prefix and a write counter. The snapshot holds the owning
assignment and up to 21 peer IDs, encounter IDs, consent versions and masks.
It contains no names, contact values, recordings or BLE tickets. A full queue
blocks new save trials. Storage errors block handoff. Never format NVS to
recover a badge. A missing, previously used snapshot requires investigation.

After restart the name stays hidden. With pending records, `I STATUS` says
`I CHECK`. Only the same assignment can be reissued or reconciled. The desk
reads signed rows using fresh `A READ` grants. A wipe grant must cover the
ordered list of all stored receipt IDs. Clearing replaces the current snapshot
with a verified empty one. Older flash pages can remain and the development
firmware contains its unit key. Use synthetic guests until hardware key
protection, rollback and physical power interruption have been tested.

## Batch 035 · Meeting confirmation and undo

The [meeting trial](../../pilot/README.md#meeting-confirmation-and-undo) uses a
separate `A MEET` authorization on top of the two-badge procedure below.
An ordinary discovery or `A LINK` command cannot request confirmation.
Only the assigned two badges can use the ticket. This bench version still needs
the desk to choose the pair before each trial. The 45-second discovery limit
applies to finding and authenticating the peer. A separate timer covers the
subsequent confirmation and undo exchange.

After mutual authentication, both badges display the same four-digit code
derived from the ticket's first private proof using `edp_code`. The code helps
people check that they have the expected peer. Each wearer has 30 seconds to
choose. A fresh **+** press approves, **−** skips or cancels, and a held discovery
key cannot approve. Both badges must acknowledge both approvals before the
30-second undo countdown starts. Either wearer can press **−** to undo.

The badge loop owns the temporary decisions. The central exchanges them with
the peripheral over the encrypted characteristic every 160 ms. The screen stays
awake during the choice and undo windows. Link loss or a missing acknowledgement
leaves the exchange unconfirmed. Shutdown erases trial state. The desk checks
both displayed outcomes and clean shutdowns. The signed meeting journal remains
separate. In this practice mode no meeting survives shutdown.

## Batch 034 · Two-badge Bluetooth trial

Use a fresh build directory and a fresh SDK configuration from `sdkconfig.defaults`.
The build rejects legacy pairing and debug keys. The [desk procedure](../../pilot/README.md#bluetooth-trial)
selects one central and one peripheral. Each enrolled badge accepts `A LINK` for
its own bound assignment, current challenge, role and venue-authorized ticket.
The ticket expires unused after 20 seconds. Returning the badge clears it.

The next deliberate discovery window consumes the ticket. The peripheral advertises
an eight-byte temporary alias. The central needs three sightings of this alias at
or above -64 dBm in eight seconds. Only then does it connect. The two boards use
NimBLE LE Secure Connections with a one-use passkey, no bonding, and a 128-bit
encryption key. The desk supplies the passkey to both boards over private USB.

The encrypted GATT characteristic ending in `3912` carries three ordered 16-byte
confirmations (write, read, write), each matching a separate random value in the
ticket. A connection alone never displays **Verified**. Each side checks its own
completion and the desk requires both logs. A disconnect ends the trial. Both
roles clear their ticket when the radio stops. Ordinary discovery preserves its
read-only public alias and cannot enter the authenticated exchange.

Run `test.ps1` for the portable exchange and display tests. The [meeting engine](pair/)
still runs separately. Nothing in this test approves a meeting or writes a journal.

## Batch 033 · Enrolled compact badge

The [check-in desk](../../pilot/README.md#enrolled-badges) handles the signed guest package.
The firmware checks its own factory identity and uses a separate per-unit key to
authenticate the name bitmap, lifetime and return. It keeps name pixels in RAM.
Enrolled firmware refuses the unsigned SHOW and CLEAR commands below.

The same USB connection carries three commands. `A HELLO` takes an assignment ID
and a fresh desk challenge. It returns a board nonce, authenticated state and proof.
A new challenge cancels any partial card. `A SHOW` commits the staged name only
with a valid venue grant. `A WIPE` requires an event, a fresh return operation and
a venue grant. Grants expire on the board after ten seconds and are consumed on use.
The firmware signs a return receipt only after clearing the name, assignment,
in-memory question identifiers, idle BLE observations, staged and active Wi-Fi
credentials, and redrawing Ready. Ongoing capture, delivery, discovery and pending
questions block the handoff. A failed display stays out of service until repaired.

The SD journal holds only the separate synthetic test below. The return leaves
that journal, other files, firmware, recovery images and the per-board credential
intact. The Batch 036 NVS queue is separate and is cleared at verified return.

## Batch 032 · Name card

The [operator tool](../../pilot/README.md#name-card) sends a 168 × 50 mask over trusted
USB. Keep this link private. A USB capture can reconstruct the name. The badge stores
4,200 bytes of pixels in RAM. Discovery and Q&A take display priority.

While idle, `I STATUS` reports `EMPTY`, `LOADING` or `ACTIVE`. The laptop sends
`I BEGIN <seconds>`, then 50 ordered `I ROW <index> <pixels>` lines and `I SHOW <crc32>`.
Fields are lowercase hex with 8 digits for seconds and CRC, 2 for the zero-based index,
and 168 for a row, left pixel first. The CRC covers the four big-endian lifetime bytes
and all packed pixels. An incomplete transfer expires in ten seconds. An active name
cannot be overwritten. `I CLEAR` clears this display only. Both SHOW and CLEAR wait for
the full redraw before acknowledging. A reboot always starts with an empty card.

## Batch 031 · Wi-Fi check

The [physical trial](../../pilot/README.md#physical-trial) can send the badge's
generated USB test pattern over Wi-Fi before anyone records a question.
The microphone remains off. The laptop and the badge both verify the transfer.
The check leaves Q&A closed. Provision a separate live session for speech.

## Batch 027 · microphone selection and battery measurements

The [audio policy](audio/README.md) now compares each microphone with its own
recent background. The USB bench reports the selected input, peak RMS counts
and clipping without logging a second audio stream. The wearer still has to
start each question and can stop or cancel it.

Use [battery observation](power/README.md) for supervised charging, runtime
and powered-off retention trials. USB command `p` returns an estimated
voltage and charge status. Command `i` reports the last completed interval
away from the USB host on this boot. Neither wakes the panel.

## Batch 026 · instrument dial

The red index rests at noon on the identity and prompt screens. While recording
it follows the two-digit countdown from 20 to 00, with three dot intervals
per second. An early stop or a closing question window can shorten this.
The lower strip identifies the physical keys available in each state. The
comparison touchscreen shows only the identity, with no PLUS or MINUS hint.

The compact build splits the same 11,520-byte buffer into 12 rows of
rendered pixels and 12 rows of rotated SPI data. Its countdown
updates on a change of seconds. The display sleeps on the original schedule.
The [lettering generator](face/generate.py) documents the pinned Inter source
and regeneration command. The compiled subset and dial geometry ship in
`face/face.inc` under the [font licence](face/OFL.txt). A firmware build
needs neither Pillow nor a font download.

## Batches 021–024 · supervised Q&A

The [live pilot](question/README.md#opt-in-live-pilot) can submit one question
on completion during a five-minute interval. It requires explicit venue
provisioning. The default [USB bench bridge](question/README.md) opens a
60-second question window. Press PLUS
once after the prompt appears, speak near the microphone, then pause for 1.2 seconds
or press PLUS again to finish. MINUS
discards the question. The recording indicator has to be drawn before capture can start.
A held key when the session opens cannot consent to recording. Discovery stays separate.

The [dual-channel input](audio/README.md) selects one channel and holds one mono WAV in PSRAM.
No question is saved to the SD test journal. Power loss or expiry can discard an unacknowledged
USB bench clip. The operator transfers the clip locally over USB and the badge accepts a
receipt only for the matching session, ID and digest. The voice service also accepts Ogg Opus.
The 500-clip compression benchmark used a host encoder.

Batch 023 also supports an explicit [Wi-Fi upload](venue_link/README.md) from the
same waiting state. The USB operator must provision a matching session, trust
anchor and short-lived credentials, then request the transfer. Credentials stay
in RAM. Wi-Fi is off at boot. The physical board accepted and cleared synthetic
provisioning frames and rejected an idle upload. Venue association and an
upload over a real TLS endpoint remain field tests.

**0.26.0 bench result.** The compact badge booted, slept after six seconds,
woke on command and slept again. The USB probe verified 640,044 bytes in
10.48 seconds with no retries. The read-only microSD probe timed out.

**0.24.3 bench result.** The compact badge booted and verified a generated
640,044-byte clip both normally and with a deliberately lost chunk. The
second transfer retried one block. The read-only SD probe timed out.
The [audio policy](audio/README.md) now keeps the full final pause.
The wearer confirmed that the local transcript captured the end of one live question.

**0.24.2 bench result.** The [USB probe](question/README.md#one-badge-voice-check)
passed on the compact board with a full-size synthetic WAV. The first transfer
took 10.44 seconds with zero retries. The second took 10.62 seconds with one
deliberately lost chunk and one block retry. Both runs checked the whole file.
Leave enough time for USB export within the 60-second test window.

**0.23.1 bench result.** After moving the ES7210 gain setting after input
selection, both microphones reported the requested gain. A physical PLUS press
started capture and a spoken question reached a temporary FastAPI voice store
through USB. The badge accepted the matching receipt and local Faster-Whisper
produced a transcript for moderation. No clip or transcript is in the repo.

USB `k` reports debounced PLUS and MINUS counts since boot, the two current
pressed flags, and the question state. Use it before and after a key test
with the badge idle (state 0). It never arms Q&A or requests audio.

| File | Role |
|---|---|
| `src/main.c` | Board bring-up, ST7789 over hardware SPI (`esp_lcd`), QMI8658 over I2C, main loop. |
| `src/wake.c`, `src/wake.h` | Portable wake policy and button debounce. |
| `src/rotation.c`, `src/rotation.h` | Four-way orientation filter and RGB565 strip rotation for the compact badge. |
| `src/card.c`, `src/card.h` | Portable 240x240 RGB565 identity, discovery, prompts and countdown. |
| `src/name_card.c`, `src/name_card.h` | USB row order, integrity check, expiry and clearing. |
| `src/journal.c`, `src/journal.h` | Portable power-cut-safe receipt journal, plus a C stdio file backend. |
| `src/store.c`, `src/store.h` | microSD over SDMMC and FATFS, and the `j` and `t` test commands, on their own task. |
| `host_test/test_host.c`, `host_test/test_journal.c`, `test.ps1` | Host tests for the portable code. |
| `partitions.csv` | Matches the partition layout already on the badge. |

## Build

Run from this directory. Use a short path without spaces for the ESP-IDF tools and project on
Windows. If needed, point a local directory junction at this folder. The tested build uses
PlatformIO with ESP-IDF 5.5.3 through `espressif32@6.13.0`.

```powershell
pio run -e edith
```

ESP-IDF directly, from this folder:

```powershell
idf.py -DEXTRA_COMPONENT_DIRS=src set-target esp32s3
idf.py -DEXTRA_COMPONENT_DIRS=src build
```

Settings: 16 MB flash, DIO at 40 MHz, console on USB Serial/JTAG. The firmware version comes from
`PROJECT_VER` in `CMakeLists.txt` and is printed at boot.

The tested badge has `ota_0` at 0x20000, `ota_1` at 0x410000, both 0x3f0000 bytes, and a `model`
data partition (subtype 0x82) at 0x800000. Signed updates write only the inactive application
and OTA selection data. The model partition stays untouched.
For an existing badge, back it up and verify its own layout, active slot and bootloader
before following the maintenance procedure. A generic full upload can overwrite the
bootloader, partition table and OTA selection. Keep device-specific backups out of source control.

## Batch 005 discovery

The NimBLE service advertises a fresh public eight-byte alias on a fresh random address in
each window. It reads the same alias over GATT and counts three sightings of another Edith
advertiser within eight seconds. No identity, contact details, consent or attendance record
are exchanged. BLE stops after the window. The [pairing engine](pair/) and [signed meeting
bridge](meeting/) are tested separately with authenticated simulated links.

Run the following command from this folder with the badge connected, replacing COMx with
its USB port. The check selects only the alias sent over that USB connection.

On the compact board, the laptop saw two successive advertising windows, matched both
USB aliases to the respective GATT reads, and confirmed the aliases changed. The NimBLE
stack shut down after both windows. This validates one badge with a laptop central.

```powershell
uv run --with bleak --with pyserial radio/probe.py COMx --twice
```

Regenerate any local `sdkconfig.edith` from an older batch so ESP-IDF reads
the current NimBLE, PSRAM and TLS settings. Preserve local overrides separately.

## Batch 003 test record

The 0.3.0 image booted from the second slot on the compact badge. The first read-only SD
probe timed out with `ESP_ERR_TIMEOUT`. USB wake still worked, the display went back to sleep
and the IMU logged 589 reads without errors in the first 30 seconds. This run verifies the
no-response path. A real card write and replay after reboot still need to be verified.
On the host, 576 simulated interruptions across 64 write boundaries passed.

## Batch 002 test record

On 27 December 2026, one USB-powered board booted v0.2.0 from the second application slot. We
verified the image by reading it back, switched back to the original application and checked its
health, then installed the final build. The original application, bootloader, partition table,
settings and model data passed integrity checks.

The device reported a QMI8658 at 0x6B, 21 Hz mode, 589 successful reads and zero read errors
in the first 30 seconds. The log showed a six-second timeout after boot. Sending `w` over USB
woke the display, followed by another six-second timeout. The log records software events.
Pixel appearance, physical lift and key behaviour, battery power-off and runtime still need a
wearer check. The host tests exercise the wake logic with simulated motion.

## Host tests

```powershell
.\test.ps1
```

This builds with MSVC `/W4 /WX` and runs the tests. They also pass with clang `-Wall -Wextra -Werror`
and UBSan. The tests cover:

- Display: the boot wake, 6 s and 12 s timeouts, extensions and 32-bit time wrap.
- Lift to view, counting as a wake: from a lanyard, from a desk, and again after a new rest.
- Lift to view, not counting:
  - held at the viewing angle after the display sleeps
  - brief passes through the viewing angle
  - shaking
  - a tilted desk stand
  - flat or face down
  - lingering short of the viewing angle
  - a minute of walking
  - failed sensor reads
- Power: 100 simulated toggles with bounce, a protected prompt, a 2 s hold and startup release.
- Motion: 100 simulated lifts across speeds and directions, a level lift, an immediate
  second pickup, early sleep on return and manual sleep during an unfinished lift.
- Card: strip rendering matches a full render at any strip height, nothing is drawn out of bounds,
  the labels are present, and only the card palette is used.
- Journal, on an in-memory medium with synthetic records:
  - Power cuts: a 15-request script of receipts, revocations and acknowledgements, with three
    compactions, is cut at each of its 64 writes, with none, half or all of that write landing.
    After each cut the medium either reboots with writes kept, reboots losing unsynced writes, or
    recovers without a reboot (576 runs). Every confirmed request survives. Replay writes nothing
    and gives the same result twice. Retrying the whole script gives no conflicts and no
    duplicates, and ends in the same state as the run without a cut.
  - Idempotence and conflicts: the same operation ID with the same content is a no-op. With a
    different payload, assignment or type it is refused. These checks still hold after a reboot.
  - Revocation wins over an earlier receipt, and over a receipt that arrives after it.
  - Full: when records run out of bytes or slots the journal reports `FULL`. Acknowledgements
    still go through, folded into a compacted copy.
  - Torn tail: a cut body or commit marker is ignored and overwritten by the next record.
  - Corruption: a changed byte in any complete record, a commit marker or the header, records out of
    order, or a record's worth of garbage makes the journal read-only. Nothing is written after that.
  - An unidentified file in either slot is never written. Unreadable media is never taken for an
    empty store.
- Journal over real files in a scratch folder, through the stdio backend, including compaction.

A mutation check (scratch only, not in the repo) confirmed that each of these breaks some test:
classifying a torn tail as damage, skipping the content comparison, sealing before verifying,
skipping the reload after a failed write, letting a receipt override a revocation, dropping the
sequence check, accepting unknown files, and writing a record and its commit marker in one write.

## Behaviour

| Trigger | Result |
|---|---|
| Boot | The card shows for 6 s. |
| Tap Power, GPIO5 | Wakes on a debounced press when dark. A short release when already lit blanks the screen. |
| PLUS, GPIO4 (active low) | Wakes the display or extends the timer to 12 s. Its other gestures still work. |
| Lift to view | Wakes once for a 6 s glance. |
| Serial `w`, live Q&A opening or verified match | Wakes the display for 6 s without shortening a longer timer. |
| Power key GPIO5 (active low), held 2 s | Releases the battery latch, which powers the badge down on battery. On USB it logs that it is still powered and keeps running. |
| Timer expired | Backlight off, then the ST7789 sleeps. Required Q&A and meeting screens stay visible. |

The badge never powers down on its own.

**Lift to view.** The sensor looks for 350 ms of rest on a desk or lanyard,
or 800 ms at a stable incline. A pickup must reach a steady view within
2 seconds. A lanyard flip can end face-up or continue over to the wearer's
side. A desk pickup can end nearly upright. For a level pickup the sensor
looks for acceleration followed by braking. A very slow, perfectly level
lift may be indistinguishable from rest. Use Power in that case.

The view must settle for 200 ms. A sensor gap over 100 ms resets detection.
A manual blank clears any gesture already underway. A fresh rest arms the
next pickup without a cooldown after timeout. Returning to the original
rest for 1.2 s can end a glance early. A stationary view alone never
extends the timer. The existing four-way orientation logic is independent.

The sign of the screen-up axis comes from the B01 bench traces (`WAKE_UP_Z` in `wake.h`).
Lift thresholds are in `wake.h`. Rotation uses a separate hold timer.

The card redraws on wake and when visible content or orientation changes.
On wake the backlight comes on only after a complete draw. If a
display transfer times out, the display is disabled rather than touching a buffer the DMA may still
be reading.

The accelerometer runs at ±8 g in low-power 21 Hz mode (`CTRL2 = 0x2D`, checked by reading it back),
with the gyroscope off. It is polled every 50 ms. If the sensor is missing or fails 10 reads in a
row, the firmware probes it again every 5 s, and the button and serial wake keep working.

## Pins

These follow the Waveshare schematic. The LCD pins are the ones confirmed on the board by B01.

| Function | GPIO |
|---|---|
| Battery latch `BAT_EN`, held high from the start of `app_main` | 2 |
| Wake button, active low, internal pull-up | 4 |
| Power key, active low, internal pull-up | 5 |
| Speaker amplifier `PA_CTRL`, held low | 7 |
| LCD CS, SCLK, MOSI, RST | 21, 38, 39, 40 |
| LCD DC, backlight (active high) | 45, 46 |
| QMI8658 SCL, SDA, address 0x6B or 0x6A | 41, 42 |
| microSD CLK, CMD, D0, D1, D2, D3 (SDMMC 4-bit) | 16, 15, 17, 18, 13, 14 |

The microSD pins come from Waveshare's ESP32-S3-LCD-1.54 documentation and its SD example
(`SD_MMC.setPins(16, 15, 17, 18, 13, 14)`). One compact badge successfully
wrote and recovered a question with this mapping. A replacement card on
the second badge passed the synthetic journal restart and duplicate checks.
See [field results](../../docs/FIELD.md).

GPIO45 and GPIO46 are strapping pins. The board wires them to the LCD, and the firmware drives them
only after boot. The USB pins are untouched.

## Serial

USB Serial/JTAG at any baud rate. Logs carry the `edith` tag and contain no personal data.
On the Windows test machine, closing a serial port opened with both DTR and RTS asserted reset
the board (`ESP_RST_USB`, reason 11). The PlatformIO monitor configuration keeps both lines
deasserted. When using a separate serial client, set both lines low before opening the port.
On the bench, closing and reopening with both lines low preserved uptime and wake counts.

```text
I edith: EDITH B03 0.3.0 (<date> <time>, IDF v5.5.3), reset reason 1
I edith: demo card, offline: Wi-Fi, Bluetooth, microphone and speaker off
I edith: imu QMI8658 at 0x6b, revision 0x7c, accelerometer 21 Hz
I edith: display on (boot)
I edith: display off (timeout)
I edith: display on (lift)
I edith: diag up 30s display off wakes button 0 lift 1 serial 0 imu ok reads 598 errors 0 accel 12 -987 40 mg heap 300000
```

Every 30 s a `diag` line reports uptime, display state, wake counts, sensor health, the latest
acceleration and free heap. A missing sensor logs `imu not found: button and serial wake only`.
Type `w` to wake the display, and `j` or `t` for the test journal below.

## Test journal

This portable receipt journal (`journal.h`) is separate from the compact badge's internal NVS queue.
In B03 it holds only one synthetic test receipt, in a dedicated folder on the card.

**Records.** Each record is a receipt or a revocation. It carries a 16-byte operation ID, event ID,
assignment ID and subject ID, and up to 96 bytes of evidence. Acknowledgements are separate small
records naming an operation. Every record takes 180 bytes on the card. A store holds at most 64
receipts and revocations, in files of up to 16 KB.

**Power-cut safety.**
- Each record is written as body plus CRC-32, synced, then a commit marker, synced.
- Replay ignores a partial record at the end and overwrites it with the next one.
- Any other bad record, a bad header, or a file the journal does not recognise makes the store
  read-only and is reported.
- When a file is full, compaction copies every receipt and revocation, with acknowledgements folded
  in, to the other file under a provisional header. It reads the copy back, then seals it with a
  one-byte write before freeing the old file. A cut at any point leaves one complete generation.

**Requests.**
- Repeating an operation with the same content is a no-op. Repeating it with different content is
  refused as a conflict.
- A revocation wins over any receipt with the same subject, whatever the order.
- Records are never dropped, so these rules hold until the store is retired.

**Card handling.**
- The card is mounted only for one command, then unmounted.
- It is never formatted. A card that does not mount reports `DAMAGED or not FAT` and is left as it
  is.
- Only `EDITH003/J0.BIN` and `EDITH003/J1.BIN` are ever opened. Only `t` creates the folder.
- The commands run on their own task, so a missing or slow card never stalls the wake key.

| Command | Result |
|---|---|
| `j` | Mounts the card and replays the store read-only. Reports `NO CARD`, a damaged card, a missing store, or the store's health, generation, record and pending counts, and replay time. |
| `t` | Creates `EDITH003` if needed, then writes the synthetic receipt (fixed IDs, no personal data), replays the store from the card and checks the receipt. A second `t`, even after a reboot, reports `DUPLICATE` and writes nothing. |

```text
I store: t: card SD32G, 30436 MB
I store: t: EDITH003 ok, generation 0, 0 records, 0 pending, replay 3 ms
I store: t: append OK, 197 bytes written, 4 syncs
I store: t: EDITH003 ok, generation 1, 1 records, 1 pending, replay 5 ms
I store: t: synthetic receipt replayed from the card and verified
```

These lines show the format only. They have not been captured from the board yet.

Not in B03: an internal store for when no card is present, and acknowledgements from a backend.

## Bench checks

1. Boot shows the card, which goes dark after 6 s and stays dark.
2. Tap Power to wake, tap again to sleep, then tap again and check the
   12 s timeout. Press PLUS and verify the same 12 s timeout.
3. Hang the badge, then lift it to look at it and hold it still: the card shows. Keep holding it: it
   goes dark after 6 s and stays dark until the badge rests again.
4. Walk around with the badge on a lanyard for a minute: no `display on (lift)` lines.
5. Send `w`: `display on (serial)`.
6. If the IMU is missing (`imu not found` in the log), the button still wakes the display.
7. On battery, hold GPIO5 for 2 s: the badge powers down. On USB it logs `still powered`.
8. With no card, send `j`: `NO CARD`. Press GPIO4 during and after the probe: the card still shows.
9. With a FAT card, send `j`: `no EDITH003 test store`. Nothing on the card changes.
10. Send `t`: `append OK` and `verified`. Reboot, then send `j`: 1 record, 1 pending. Send `t` again:
    `append DUPLICATE`.
11. Remove power during the first `t` on a fresh card, then reboot and send `j`: the store reports
    `ok`, or `ok, torn tail ignored`, never `DAMAGED`.
12. With a synthetic card, hold each of the four edges uppermost in turn.
    Check that text reads upright, the dial is centered and no edge is cut
    off. Flip the lower edge up to read, return it to hanging, then try
    near-flat and diagonal holds. Check that movement alone never opens
    the mic. Repeat during a Q&A countdown and verify the key labels
    and the identity timeout for the last activity.
