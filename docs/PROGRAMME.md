# Running one room

The venue stage includes an editable programme. A plan belongs to one local
event, day and UTC offset. The operator sets the local date and verifies the
preview before saving. Keep a copy of the original running order.

## Import

Paste text, a public Luma event URL or a managed evt- ID. The ID uses
LUMA_API_KEY on the venue PC. Public links use visible text or event
description metadata. If a public page has no timed sessions but exposes a
single day's event hours, the preview can use those hours as one editable
session. Check the date, UTC offset and end time against the organiser's
running order. A past event requires a date selection. **Use today** uses
the selected offset. Paste the individual sessions for speaker reminders.
Private pages or events without usable hours need the actual agenda.
Upload TXT, CSV, DOCX, XLSX (active sheet) or text PDFs up to 4 MB. JPEG
and PNG require local Tesseract on PATH. Scanned PDFs need text pasted in.
Parsing is deterministic. Review unmatched lines and estimated end times.

One track, up to 24 timed rows. Example with a room and speaker

    9am Nathan Hor - Wearables
    9.30am Q&A
    9.45am Coffee break
    10:00-11:00 Robotics | Daniel Lim | Hall A
    11:00-12:00 Lunch

An explicit row can include title, speaker, room, eight-character badge code
and type, separated by vertical bars. Without an end, the next start gives
the duration. The last row defaults to 30 minutes. Type is talk, qa, break
or fixed. Only a unique exact roster name fills the speaker code automatically.
Use the issued assignment code to resolve ambiguity. Check speaker assignments
before saving. Reissue requires a new binding. Badge labels use the compact
display character set and shorter names. Keep an eye on similar titles.

## On stage

Only the current assigned speaker can start or finish a talk from a badge.
Operators can start, extend by five minutes or finish on the desk. A countdown
crossing zero never marks a talk complete. The next speaker must explicitly
start. Only one control revision is accepted. The original programme and
actual decisions persist in programme.sqlite3. After an interruption the
venue recalculates from those decisions. The media room restarts closed.

Talks retain their durations. Recover delays first from gaps, then as each
flexible item occurs. Q&A has a five-minute floor, breaks a ten-minute floor,
and a shorter original slot is never lengthened to meet a floor. A late fixed
item raises a visible conflict for the organiser. The estimate can move past
a protected time, but the application cannot cancel a talk or force a hard
venue cutoff. No continuous microphone monitoring is involved.

Opening Q&A during a talk also starts its immediately adjacent Q&A slot
if that slot has no other speaker. The current speaker keeps control and
any unused talk time. With fewer than 20 seconds remaining in the running
slot the controller stops taking requests. The audience board stays visible.
An existing live turn or accepted upload can finish. Extending the session
by five minutes lets people join again. A finish or explicit close clears
the board and cancels unfinished submissions. Handle those before ending.

## Badge rehearsal on 0.58.0

Browse the schedule with the badge buttons. Check the current item and the
next item after an edit and after a reconnect. The assigned speaker gets a
private on-screen countdown, with cues at five, two and one minute and at
time. Press + when prompted to start, + during the talk to open Q&A, +
after an answer for the next question and minus to finish. A missed cue
never starts the next speaker's microphone. Keep the venue viewer open.
The speaker needs an active signed assignment and a live stage connection.

## Checks

pilot/tests/test_programme.py covers extraction, speaker matching, late starts,
minimum breaks, fixed-time conflict, restart, stale actions and 500 simulated
deliveries. That is controller coverage. Before relying on the schedule check
the actual event document, roster, clock, Wi-Fi and both speaker controls.
