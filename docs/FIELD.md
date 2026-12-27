# Edith pilot checklist

**Promotion decision** — keep this build on the bench. Use synthetic event identities,
temporary credentials and a private test inbox. Advance one stage at a time.
The [architecture](EDITH.md) lists the target behaviour for each stage.

## Evidence to date

| Area | What passed | Still to prove |
| --- | --- | --- |
| Compact board | One Waveshare ESP32-S3-LCD-1.54 booted from the second slot. Original image recovery, readback, panel sleep and USB wake passed. Both physical keys registered. The IMU reported zero errors in the 30-second smoke test. The app found 8 MiB of PSRAM. | Battery-only runtime, enclosure ergonomics and repeatable recovery on other boards |
| Touch comparison | Separate ES3C28P target compiled. Host tests exercised touch debounce and panel timeout. | Display, touch, sleep current and wake latency on the actual board |
| Storage | Host journal survived 576 simulated interruptions over 64 write boundaries. Missing-card probes left the device usable. | Physical card write, reboot, power loss, protected meeting storage and audio recovery |
| Discovery | The laptop read the correct GATT alias in two successive discovery windows on one badge. Aliases changed and BLE stopped. | Authenticated badge-to-badge connection and safe assignment key provisioning |
| Meetings | Portable C peers exercised timing ambiguity, two approvals, reboot, signed receipt replay, changed signatures and undo against FastAPI. | Real BLE transport, wearer confirmation, undo after restart, and a policy for the current 21-encounter limit |
| Check-in and contact email | Four synthetic guests, two agreed contacts, one cancelled pair, returns, replay, two consent-filtered CSVs and two messages in isolated Miniflare inboxes | Physical package install, device wipe, live provider configuration and retention enforcement |
| Matching | Offline ranking ran with 500 synthetic attendees. OpenAI and ticketing adapters used fixtures. | Human usefulness, event-specific strategy review, opt-in provider checks and delivery to each badge |
| Q&A | A spoken question on compact firmware 0.23.1 passed both gain checks, reached FastAPI over USB, received a durable acknowledgement and produced a nonempty local Faster-Whisper transcript. Separately the C client recovered a lost response in simulation. Repeated moderator approval produced one dashboard entry. | Transcript fidelity, end-to-end venue Wi-Fi with real TLS, on-device Opus and persistent clips, noisy-room accuracy |
| Scale | The Windows regression run ingested 500 synthetic 20-second Opus clips in 15.10 s through in-process ASGI. At peak 25 uploads were active and 475 initially deferred. Five logical shards and a stub transcriber were exercised. Fleet outages were simulated at 25, 100 and 500 devices. | Real Wi-Fi capacity, transcription throughput, power use, Kube32 worker and OTA rollback on a canary |

## Next gates

1. **One badge.** Verify physical PLUS and MINUS using USB `k` while idle. Follow the
   [voice bench protocol](../firmware/edith/question/README.md). Test quiet speech, normal
   speech, silence, cancel, an interrupted transfer and a second receipt request. Log
   duration, channel power, clipping flags, retry count and moderation outcome. No voice
   samples, transcripts or USB frame dumps belong in the repository.
2. **Real storage.** Use an expendable FAT test card. Probe with `j` first. Only after
   confirming the test location is unused, write the synthetic record with `t`. Reboot,
   verify one pending record with `j`, and confirm the next `t` reports a duplicate.
   Repeat with interrupted writes on disposable media. Stop on any lost committed record.
3. **Two, then four badges.** Bind signed temporary assignments and authenticate the
   exchange before passing identities to the meeting bridge. Pair two people outside the
   shortlist. Test mismatched codes, nearby bystanders, dropped acknowledgements,
   revocation, returns and replay. Only then try simultaneous dinks. Target at least
   95 of 100 intended matches within two seconds and zero wrong peers. Ambiguity must
   require manual confirmation. A single tap must never share contact details.
4. **Voice in a room.** Place the pilot behind a venue TLS endpoint with a matching
   hostname and pinned CA. Verify connection failure on a wrong CA, refusal of a
   revoked assignment, lease expiry, retry and teardown. Use four consenting speakers
   with different questions. Compare reference meaning, wrong speaker and elapsed
   time. Any cloud audio experiment needs separate consent and retention rules.
5. **Power and rollout.** Compare both boards on battery with the same light and task
   schedule. Integrate measured battery-side current using [fleet](../fleet/README.md).
   A 4,000 mAh pack with 20% reserve allows 3,200 mAh. Verify 12 hours first. Require
   a successful rollback on a maintenance unit before updating any cohort.
6. **Venue trial.** Run 25, then 100, then 500 physical badges. For every run, track
   simultaneous associations, permit wait, upload and transcription latency, p95 and
   worst-case queue age, receipt counts, missed connections and battery reserve.
   Test internet loss separately from venue Wi-Fi loss. Reconcile returns and
   cancellations before finalising. Any wrong recipient, unaccounted receipt or
   failed wipe stops promotion.

## Data boundaries

The physical badge still displays a sample identity. The contact exchange test uses
an in-memory authenticated link. The local voice path holds one WAV in volatile memory.
Kube32 evidence analysis cannot restore a disconnected network. Keep live Luma,
OpenAI, Agora, Upstash, Cloudflare deployment and outbound email disabled during
local rehearsals. Apply short retention, access controls and verified deletion before
using attendee data.
