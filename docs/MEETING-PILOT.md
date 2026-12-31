
# Two-person memory rehearsal

Use synthetic accounts and two enrolled 0.58.0 badges in a quiet test area
away from bystanders. Conversation memory is disabled by default. These
controls are for a supervised rehearsal. Keep the usual networking path
available when memory is off.

## Check-in and review

1. Set up the [wireless stage](STAGE.md) with the local speech model.
   Set EDITH_STAGE_MEMORY to 1 in the launching shell. Do not connect a PA
   for the meeting test. Each participant needs an active assignment with
   networking enabled and a signed Wi-Fi profile. Open the personal window
   privately on the venue PC. Keep it off the projector.

       python desktop/venue.py path/to/edith-desktop.exe your-event --personal

   Use the port of the venue service if it differs from 8781. At the hidden
   prompt use the assignment package's credentials.device_token. Never
   hand out an operator token. The start command passes credentials over
   stdin. The webview receives neither the token nor a list of assignments.
   The issuer of the package can possess this credential. It authenticates
   the badge assignment and does not prove who is sitting at the computer.

2. Let each wearer choose **Remember my conversations** or close the
   window. No choice leaves memory off. A second private launch cannot
   bring another guest's window to the foreground. Close it between
   wearers. It exits after 90 seconds without keyboard or pointer input.
   Choices are scoped to the live venue process and the assignment.
   Reissue, return, expiry, service restart or event closure requires
   a new choice. Network disconnection cancels capture for that meeting.

3. Run the existing [saved meeting trial](../pilot/README.md#saved-meetings).
   At the start of discovery keep each enrolled badge's stage connection
   online. The supervised link still requires signed pairing data and
   matching code confirmation for the contact. There is no additional
   microphone prompt during the introduction. Only linked badges with
   matching encounter IDs and reciprocal assignments qualify. A missing
   model, disabled choice, busy room, offline peer or full processing slots
   leaves ordinary contact exchange available.

4. Check **Memory on** appears on both displays. Only one streams audio
   after both have acknowledged the indicator. Press minus in the 30-second
   undo period to cancel both contact and capture. After both contacts
   save, press minus to finish the conversation. Test leaving range, losing
   either connection and opening Q&A. These interrupt processing and can
   discard unconfirmed work. The three-minute ceiling is a backstop.
   The controller allows two concurrent pairs by default. A short lease,
   fresh BLE votes and a provisional −75 dBm threshold gate the session.
   This threshold needs testing with actual bodies and enclosures.

5. Reopen the personal window before returning the badge. Refresh to review
   suggestions within 30 minutes. Confirm as yours, theirs or unassigned,
   or dismiss. Only confirmed excerpts go into followups.sqlite3 on this
   path. They are encrypted with a key derived from the venue secret and
   scoped to an event and assignment. The service expires items after seven
   days. Turn off and delete clears both sides of the affected meetings.
   Individual deletion affects only the current reader. No follow-up is sent.

6. Export only on a private machine. The explicit export writes unencrypted
   follow-ups.csv and handbook.json to a new folder in Downloads. These
   include confirmed actions and contact display names. Phone and email
   sharing remain with the existing verified venue export. The JSON record
   format is edith.followups.v1. A Quipus importer has not been verified.
   Copies already exported are outside the deletion and expiry controls.

## What needs testing

Working audio, transcripts and unconfirmed candidates stay in process memory.
Running native inference can finish after cancellation, but its result cannot
be published. The meeting channel does not feed the PA or SD card. The
energy gate drops quiet frames. It cannot isolate nearby conversation.
Unknown ownership remains unassigned until review. Check false positives
and missing speech with consenting pairs before any public trial.

The default extractor selects explicit clauses in English, Malay and Chinese.
An optional second pass can be enabled with EDITH_MEMORY_GGUF pointing to
a local chat model when llama-cpp-python is available. It can only remove
candidate IDs. The locked pilot does not ship that library or any weights.
The model contract has been tested with a stub. Benchmark a real model on
the target language mix before relying on it.

The controller test exercises 500 identities as 250 synthetic pairs, with
admission at two and at 250. It does not decode 250 simultaneous streams.
Uncompressed 16 kHz mono audio would take 64 Mbit/s for 250 pairs before
overhead. Verify radio coexistence, output routing and battery current.
For the 1,000 mAh prototype, 12 hours with 20% reserve allows an average
of 800 / 12 = 66.7 mA at the battery. Measure the whole duty cycle, including
the illuminated screen and both radios. Runtime remains unmeasured.
