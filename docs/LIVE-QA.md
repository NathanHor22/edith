# Live Q&A and conversation memory

**Earlier design.** Use the [wireless stage guide](STAGE.md) for the current
button actions, queue and one-minute audio limit. The milestones below
describe the original plan.

**Next milestone** — hear one real badge through the venue PC while the wearer
is still speaking. The desktop controls the room. Only one lanyard can reach
the PA. Require playback to work even with transcription stopped.

**Pilot status** — 0.58.0 adds an opt-in [wireless stage](STAGE.md),
[speaker controls](PROGRAMME.md) and [two-badge memory](MEETING-PILOT.md).
USB and legacy wireless trials still use completed recordings. The rest of
this page describes the intended release experience. In particular the
pilot hides attribution on the board but still authenticates the sender.
Manual private voice notes remain retired.

## Question time

The host clicks **Start Q&A** once. Keep the board in place. Wake the ready
badges, chime once and show two actions. Ignoring the prompt leaves the mic off.

| Badge | What happens |
| --- | --- |
| **+ Ask live** | Show **Joining** immediately. The room PC grants the first valid request it receives while free. Show **LIVE · Speak now** once the mic and output are ready. The winning wearer can speak without pressing again. |
| **You're 3rd · Mic off** | Keep a place in arrival order. **+** leaves the queue. **−** offers to switch to an anonymous question. Switching cancels the live request before any recording begins. |
| **Your turn · + Talk · − Skip** | After waiting, require a fresh press. Skip after 10 seconds without a response. Never open a delayed or reconnected mic automatically. |
| **LIVE · 20 s** | Hold the badge 5–10 cm away. **+ Done** or **− Stop** ends audio immediately. The badge also stops at the deadline. |
| **− Ask anonymously** | A separate screen explains **Text only · + Record · − Back**. Capture up to 20 seconds after confirmation. **+ Send** finishes early and **− Discard** cancels. The room never hears this audio. |

While the host answers, keep all audience mics closed. **Next** releases
the room to the next person. No host approval or sorting. Keep **Mute** and
**End Q&A** available at all times. The live indicator should show the active
speaker's chosen display name only with permission. Anonymous cards arrive
independently and never move the card the host is reading.

## Build order

### 13A · One working wireless microphone

1. Add a live frame output to the badge microphone driver. Start with 20 ms
   frames of 16 kHz, 16-bit mono PCM. Bypass file encoding, card recovery,
   upload permits and transcription. Keep just short, bounded RAM buffers.
2. Connect one enrolled badge over local Wi-Fi. Use an authenticated control
   link and a separate protected media stream. Send only after a fresh press
   and a matching grant. Test sequence numbers, late packets and loss.
3. Play through a native audio worker on the venue PC. Select the wired output
   in the Tauri dashboard and check it before opening. Keep playback independent
   of React redraws and the GPU. Disable badge speaker cues during a live turn.
   Never write live audio or transcripts to files, logs, databases or replay.
4. Test with headphones first, then a consenting speaker and the actual PA.
   Measure mouth-to-speaker delay separately from press-to-ready time. Check
   first syllables, intelligibility, feedback, and echo heard by the wearer.
   Aim for the lowest usable delay. Treat 200 ms p95 as a failure ceiling,
   and fail earlier if speaking feels distracting. Compare streaming Opus
   only if radio tests justify it.

### 13B · First press and safe handover

- Preconnect badges before Q&A. Have one room controller serialize requests
  and issue one short-lived grant bound to room, session, badge and turn.
  The PC can order received presses. Wi-Fi cannot guarantee physical order
  for nearly simultaneous taps. Retry the same request ID without adding a
  second place. Ignore held keys, old sessions and accidental repeated taps.
- Accept only current-turn frames. A stop, mute, timeout, lost link or closed
  session revokes the grant and flushes playback. Use a short stream watchdog
  independent of fleet heartbeats. Restart muted. Never play a backlog.
- Try two physical badges racing, then 500 simulated requests. Prove one
  speaker, 499 silent waiters, idempotent Next, no stale audio after Mute and
  no surprise mic after a reconnect. Check the [room trials](LIVE-QA-500.md)
  separately with real radios. Keep a wired microphone available.

### 13C · Anonymous questions on the board

Reuse local speech recognition, grouping and the card view. Only this mode
creates a temporary recording. Keep it in RAM, drop it after transcription,
cancellation or expiry and give the wearer an explicit result on failure.
Do not silently save to SD, fall back to live audio or retry in another session.

Separate admission from the content. Use a single-use submission token. Keep
names, badge IDs, ports and linkable request logs out of cards, operator views,
exports and analytics. A hidden name alone does not guarantee anonymity. Verify
what the operator can correlate and explain that boundary before launch. Warn
that spoken details can identify the author. Display only the question text and
a count such as **Asked by 20 people**. Group only confident matches, preserve
negation and amounts, and publish automatically without host approval.

### 14 · Hands-free conversation memory

**One choice at check-in.** Offer **Remember my conversations** for this
event, off by default and separate from contact sharing. Explain that when
two participants connect their badges, EDITH will listen during the meeting
and suggest follow-ups. Either person can turn this off at any time. Clear
the choice at return, reassignment or event end.

**No extra prompts during introductions.** Use the existing
[Connected state](../pilot/README.md#meeting-confirmation-and-undo) during
networking. When both event choices are active, show **Memory on** on both
badges before starting one microphone automatically. Keep that indicator
visible throughout. If either choice is off or cannot be verified, the
introduction proceeds normally with both mics off. Walking past another
badge never starts listening.

Keep the existing 30-second **Undo** action. Undo stops listening and discards
all pending work for that meeting. After the undo window, **− Stop** ends
memory without removing the contact. Also stop on separation, withdrawal,
loss of the processing link, timeout or Q&A opening. A reconnect cannot
restart a stopped meeting. Require a new introduction.

Try this with a pair speaking away from bystanders.
Process speech transiently on the local computer and discard the audio and
working transcript. No SD clips, background listening, saved raw conversation
or route to the PA. If the service is offline, keep ordinary contact exchange
available. At the end, offer each wearer a short summary and suggested actions
with an owner and any stated deadline. Keep only confirmed items, encrypted,
with deletion and expiry controls. No automatic follow-up messages.

Test all four combinations of event choices, a missing choice, passing badges,
Undo, withdrawal, reassignment, a third voice, uncertain ownership, mixed
languages and network loss. Verify that eligible pairs see no extra prompt.
Require zero unintended starts and no audio retained. Check
action accuracy with consenting pairs and measure battery cost on the 1,000 mAh
badge before extending the trial.
