# EDITH wireless stage pilot

Firmware 0.56.0 and pilot/stage.py add a separate rehearsal path. The
original USB and completed-file paths continue to work. No production
unit was flashed. Use an enrolled, continuously connected badge with a
current assignment. The radio upgrades the existing authenticated Q&A
connection, with separate traffic keys per direction and connection.
A badge cannot use the legacy question relay on that socket at the same time.

A deliberate + after a visible prompt joins the line. The first valid request
received by the PC in a free room wins. The badge must receive a grant within
1.2 s. A called waiter has 10 s to tap again. Only a matching grant and a
successful screen draw permit the live microphone. End on either key or at
20 s. Mute clears queued playback. Next advances after the answer.
Loss of audio for 350 ms after startup revokes the grant. Loss of control
for 1.8 s shuts down the badge stream. Restart closed.

Minus offers a separate, short, board-only recording. Plus confirms and
sends, minus discards. This prototype provides audience anonymity only.
The local transport authenticates the device and temporarily associates it
with the job. The cards contain text and counts only. No recording, name,
or transcript is written by this path. People can identify themselves in
their own words. Close clears the cards. Do not promise operator anonymity.
The pilot groups matching wording and has no abuse classifier.

## Verification

Run the firmware host tests and pilot/tests/test_stage.py. The 500-client
checks drive the controller in memory. The mixed test injects ten generated
frames per anonymous job with a fake reader. An encrypted loopback test
uses an emulated peer. None measures wireless capacity, room feedback or
word accuracy. The first codec channel and 16 kHz mono PCM need physical
validation. At 256 kbit/s per active stream, 500 simultaneous anonymous
recordings would require 128 Mbit/s before overhead. Do not deploy this
transport for a 500-seat mixed burst without compression and network trials.

Start with one badge, a wired headphone output at low gain and the local
model disabled for the PA check. Verify stop, late packets, network loss
and mute before trying amplification. Measure actual mouth-to-output
delay and the first syllable. Test a second badge, then scale up in steps.
