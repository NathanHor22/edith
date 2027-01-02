# EDITH private rehearsal, 2 January 2027

**Hold public use.** The board accepted a nearby person's words as the wearer's question. The live controller passed the single-sender checks, but the room audio system and real radio links have not been qualified.

## Follow-up with the 0.59.0 stage source

The [one-minute stage](STAGE.md) supersedes the 20-second limit in the original runs below. The paired test used seed 7301 and 142 synthetic cases. For the same 12 slow questions lasting 22–30 seconds, 1 of 12 matched exactly when cut at 20 seconds and 12 of 12 matched when allowed to finish. A separate local GPU test decoded speech at both ends of a minute-long fixture with silence between. Continuous minute-long speech and 500 long questions have yet to be tested.

The longer turn did **not** solve speaker selection. All 12 bystander-only clips still posted. Neighbour words appeared in 34 of 47 clips with a quieter wearer. The next test needs an effective way to withhold unintended speech.

The controller took five requests in the same clock tick, followed by 100 retries from each badge in reverse order. Each got one grant in original receipt order. Additional tests covered stale cancellation, repeated sends, no audio after a grant, 3,000-frame and elapsed-time limits, and missed turns. These were software tests. The 0.59.0 firmware built successfully but was not flashed for this run.

## What ran

Windows x64, RTX 3060 12 GB, the venue PC's local Faster-Whisper turbo-1 model, 16 batch slots and the existing GPU cooling policy. The stage code is based on 5f3cffa. All speech was generated. No actual microphone, PA, badges, guest roster, email delivery or external transcription service participated. Traffic enters the software room after radio transport. Tests elsewhere on the same PC could compete for resources. Treat timing as a rehearsal result.

### 500 staggered arrivals

The seed was 7301. First taps spanned 130.763 seconds, with three rushes, a peak of 36 taps in a one-second bucket and 214 arrivals after the first minute. The test paced 16 kHz audio in 20 ms frames. It used three English synthetic voices, 12 questions, different pitches, volume levels, speeds and pauses. This is a stress fixture, not a representative sample of 500 human speakers.

* **Live mic** — 20 people tapped. The first link went silent after one second. Its grant ended 0.343 seconds later. One caller missed the turn. There were 19 grants and 4,377 authorised frames. The output received zero unexpected frames despite injections from another badge. The operator's Next action was simulated. Arrival scheduling lag at p99 was 28 ms. This measures software scheduling only.
* **Board** — 472 spoken submissions posted, including wrong answers. Repeated submit commands did not duplicate receipts. Four silence and four noise-only clips did not post. The board produced 27 groups for 12 reference questions, including recognition errors and competing speech.
* **Latency** — 331 of 472 posted within 60 seconds of their own submission. Median 46.3 seconds, p95 85.9 seconds, maximum 91.2 seconds. The queue peaked at 195 jobs. The run lasted 207.3 seconds from the first tap and included 76.2 seconds of cooling waits.
* **Accuracy** — 401 of 472 matched the exact reference after normalising English word case and punctuation. Word error rate was 10.23% across all reference words. A different article, a numeral, or an incorrect name all count as edits. A correct intent is not guaranteed by a keyword match.

| Speech condition | Exact text | Contained neighbour's words |
|---|---:|---:|
| Normal | 45 / 48 | 0 |
| Lower pitch, −4 semitones | 45 / 48 | 0 |
| Higher pitch, +4 semitones | 44 / 47 | 0 |
| Soft, −44 dBFS target RMS | 39 / 47 | 0 |
| Loud, −8 dBFS target RMS, clipped peaks | 44 / 47 | 0 |
| Fast | 46 / 47 | 0 |
| Slow with 1.7 s pause | 42 / 47 | 0 |
| Very slow with 4.5 s pause | 44 / 47 | 0 |
| Wearer 5 dB above neighbour | 39 / 47 | 4 |
| Quiet wearer 3 dB below neighbour | 13 / 47 | 34 |

Digital levels do not establish microphone distance or room sound levels. Pitch shifting by resampling also changes duration. The neighbour always spoke an unrelated sentence about a purple umbrella. All 38 affected board transcripts began with that line. For example, a question about waiting for the next group activity became a statement about leaving an umbrella in a taxi.

### Matched speech checks

The additional 130 recordings tested recognition using the same local stage, without real-time pacing. The 47 paired cases reuse the quiet overlap fixtures above. Do not add them to the 472.

* Raising only the simulated wearer's signal by 15 dB changed exact matches from 13/47 to 45/47. Neighbour words fell from 34/47 to 0/47. No speaker isolation algorithm was applied. This experiment does not prove a particular badge position will achieve that improvement.
* When an attendee started a question but only a bystander spoke, **12 of 12 posted the bystander's sentence**. Speech detection alone cannot establish who spoke.
* All 12 hesitant questions within the limit retained their final two cue words. For the same questions spoken slowly with a long pause, generated durations ranged from 22.31 to 29.61 seconds. The badge's 20-second input limit was simulated. All 12 posted, but only one retained both final cues. One ended mid-sentence at “if I am going home early can”.
* Exact results can vary slightly between decodes. The hesitant set matched 11/12 on the expanded run and 12/12 on the initial run.

### Simultaneous burst

A separate 499-clip burst plus one live sender used four short, repeated clean English prompts. All 499 completed, 140 by 60 seconds, first at 0.80 seconds and last at 217.01 seconds. There were 86.7 seconds of cooling waits. All 900 live frames came from the authorised sender. The one-minute goal remains unmet. The staggered run measures latency from each submission and is not a direct speed comparison.

## Other checks

* The published Windows preview opened its six-badge sample. Its original importer rejected a public Luma page with no timed agenda. An updated local build previewed the advertised hours as a single editable session. The page was in the past and its description mentioned a different date. The app required a date selection. Windows UI Automation exercised date selection, save, start, extension, Q&A, incoming cards, end and exit without modifying the page. The sample questions were scripted. The real speech tests ran separately.
* The timed programme simulation started a talk 12 minutes late with 500 virtual identities, moved into Q&A, stopped new requests near the end, extended, rejected a stale finish, then handed over to the next speaker. This was a synthetic itinerary.
* The separate 25, 100 and 500 registration rehearsals covered outage recovery, restart, question receipts and returns. At 500, 100 badges went offline and 25 slept. All recovered the session. The completed-file workflow reconciled 500 uploads after restart. **Live stage audio and pending anonymous questions are temporary** and this does not show they survive shutdown.
* The local test inbox received only simulated deliveries. Matching, cancellations, export replay, event isolation, retention, badge firmware host logic, offline RTC replay, database and desktop tests ran locally.

## Before a public trial

1. Prevent unintended speech from appearing on the public board. Compare a private wearer preview with a retry prompt. Keep all decisions off the host's workload. Test silent wearers beside active speakers. Do not accept any bystander-only posts.
2. Warn before timeout and let a wearer retry a cut-off question before publication. Verify the last words with very slow speakers.
3. Resolve queue latency or reduce admitted load for a private pilot. Repeat the same tests with GPU cooling enabled. Confirm the room never loses accepted questions when a session ends.
4. Rehearse with consenting staff, real badges and an isolated PA. Check accents, code-switching, breath noise, feedback, proximity, audio delay, mute, missed turns and power loss. Verify the 1,000 mAh battery over an event day. Repeat on 25, 100 and ultimately 500 physical units with venue-equivalent Wi-Fi, Kube32 and no public audience.
5. Rehearse setup and rollback on a clean Windows PC and verify the exact installer, speech pack and firmware that will be taken to the venue.

[Run the synthetic crowd again](../pilot/bench/README.md#synthetic-crowd)
