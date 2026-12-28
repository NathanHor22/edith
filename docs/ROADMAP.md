# Edith · Roadmap to the first 500-person event

[Field results](FIELD.md) record what passed. The [system design](EDITH.md)
describes the intended product. Batches 052 through 071 include software
and simulated checks. See the [pilot decision](FIELD.md#software-rehearsals)
before planning a physical trial. A release number alone never qualifies a badge for an event.
Test each batch, publish only its reviewed changes and keep a known working
firmware image. Physical trials need their own evidence.

## Voice and badge reliability

| Batch | What people get | How we check it |
| --- | --- | --- |
| 051 | Optional pauses when the venue GPU gets hot. Digitally silent clips stop after one attempt in the two-model preview mode. | [Local cooling trial](../voice/bench/LATENCY.md#cooling-trial). Confirm the queue stays available, work resumes once and expired clips stay expired. |
| 052 | Questions can arrive during the talk and be ready for the speaker sooner. | Test staggered finishes, quiet periods and a closing rush. Compare time from stopping speech to private display, oldest wait, temperature and energy per finished question. Keep the 500-at-once test separate. |
| 053 | More accurate Malay, English, Mandarin and mixed questions. | Revisit the six missed phrases. Score names, prices, negatives and lost endings on fresh examples, then consenting speakers. Keep both original readings available for private correction. |
| 054 | A clear speaker queue and a private review step. | Group similar questions without merging different amounts or opposite meanings. Preserve the original questions, require moderator approval and test the projector during reconnects. |
| 055 | Better results when neighbours talk at once. | Test microphone placement, gain and the speak-closer prompt with two, then four different speakers. Check meaning, wrong voices and delay against references. |
| 056 | A saved question survives real interruptions. | Test both cards, a supervised power cut, venue Wi-Fi loss, a failed credential check and an expired session. Recover exactly one receipt per accepted question. Verify cancellation and deletion. |
| 057 | A badge that lasts the day. | Measure charging from a known start, normal runtime and powered-off retention separately. Compare the compact and touch versions under the same schedule. Target 12 hours with 20% reserve before aiming for 16 hours. |
| 058 | A comfortable badge with readable controls. | Choose the board using measured battery life and usability. Check the enclosure, mic opening, lift to wake, display sleep, buttons or touch and access to charging. Recheck power after fitting. |

## Meeting people

| Batch | What people get | How we check it |
| --- | --- | --- |
| 059 | Two people can choose each other offline, even without a recommendation. | Remove desk selection from the pairing flow. Have two wearers compare codes, approve, undo and sync in either order. Neither walking past nor a single tap shares contacts. |
| 060 | A quick badge-to-badge bump if it proves reliable. | Try a bystander and two pairs together. Target 95 of 100 intended matches in two seconds with zero wrong peers. Require both people's consent and keep manual confirmation available. |
| 061 | Useful introductions and conversation starters on the badge. | Load event-specific suggestions before going offline. Check matches, opt-outs, repeated encounters and plain explanations. Keep the service working without a live AI call. |
| 062 | Saved connections survive disconnects. | Reconcile cancellations, full storage, missed acknowledgements, repeat sync and returns. Revoke access on loss or reassignment. Keep contact details off the badge. |

## Running the event

| Batch | What people get | How we check it |
| --- | --- | --- |
| 063 | Check in from a guest list and choose which details to share. | Import CSV first. Test duplicate guests, late arrivals, replacement badges and split permissions for phone, email and LinkedIn. Verify erasure before reuse. |
| 064 | A private email listing the people each attendee connected with. | Reconcile both approvals before Cloudflare creates an email and optional spreadsheet. Test private delivery, repeated sends, revocations and expiry in test inboxes. Real delivery requires event approval. |
| 065 | A complete small event without a ticketing dependency. | Run four guests through check-in, a talk, networking, returns and private email previews. Reconcile all receipts, exceptions and deletions. |
| 066 | Luma registration with CSV as a backup. | Compare a test event against the CSV flow. Replay duplicate, late and cancelled registrations. Confirm the venue can operate from its saved guest list. |
| 067 | Staff can monitor and recover badges through Kube32. | Distinguish sleep from disconnection, test a real access-point outage, reconnect, update one returned badge and verify rollback before a wider rollout. |
| 068 | The event can continue through internet or computer failure. | Rehearse loss of internet separately from loss of Wi-Fi. Restore the local journal on a standby computer with one writer. Rebuild Redis notifications without repeating uploads, approvals or emails. |

## Physical rollout

| Batch | Trial | Evidence to advance |
| --- | --- | --- |
| 069 | 25 badges | Run one room end to end. Record coverage, battery reserve, wrong matches, Q&A delays and reconciliation on return. |
| 070 | 100 badges | Exercise several access points, simultaneous questions, noisy groups and a network interruption. Verify recovery and consent for every contact list. |
| 071 | 500 badges | Rehearse the full event at the venue. Measure actual participation, upload capacity, speaker delay, heat, charging logistics, returns and staffing. Publish the supported limits and make a launch decision. |

Stop expansion if a contact goes to the wrong person, an acknowledged
question disappears, an update cannot roll back or a badge cannot be
cleared. A simulation alone cannot certify a room. The illustrated event
recap is deferred. The first release ends with the private contact email.
