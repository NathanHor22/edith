# Edith meeting bridge

This portable C bridge binds the pairing engine to the two-generation journal and signs
venue receipt JSON. It builds with the existing `pair/edith_pair.c` and `src/journal.c`.
The host fixture provisions three independent venue assignments and then stops
calling the venue while they meet. The in-memory transport supplies each
peer's authenticated assignment. Each simulated wearer has two nearby choices
and selects an identity from the prompts. Only one pair chooses each other and
compares the same code. The other choice and the first unilateral approval
produce no journal records.

## Badge integration

- Use the same lowercase 32-character hex event ID for the venue event and both badges.
  Decode the provisioned event and assignment IDs with `edm_id_hex`. Provision receipt
  keys through the trusted assignment package. The callback needs the binary,
  assignment-specific receipt key and the exact provisioned consent version.
- Call `edm_open` with a dedicated per-assignment journal and an HMAC-SHA256 callback.
  For ESP-IDF, compile `edith_meeting_mbedtls.c` with the mbedTLS component and pass
  `edm_mbedtls_hmac` with a pointer to the binary 32-byte key. Keep that key available in
  protected memory until the assignment is retired. Use real durable `j_io_t` storage
  with a power-loss-tested `sync` implementation. The stdio adapter flushes and syncs
  each file descriptor before close. Validate the filesystem and card under physical power loss.
- The transport provides cryptographic random bytes and queues outgoing frames without
  calling back into the bridge. After verifying the event and peer credentials, inject
  the proven assignment into `edm_link_open`. Route all receive and disconnect events
  through `edm_link_rx` and `edm_link_closed`. Serialize all calls on one task. Continue
  to call `edp_meet_button`, `edp_impact`, `edp_tick`, `edp_approve` and `edp_undo`
  on the embedded `meeting.pair` as appropriate.
- A local approval is committed before the pairing engine sends COMMIT. The later
  confirmation is a separate local journal record. Revocations get independent
  signed receipt IDs. Peer names are omitted from storage and venue JSON. Only set
  share mask bits when provisioning verified explicit consent. The mask is captured
  in the approval and survives reboot. No contacts or receipt keys are written to the
  journal.
- After boot or reconnect, iterate journal indexes and call `edm_receipt_json` with
  an `EDM_JSON_CAP` buffer. Skip `J_UNKNOWN_OP`. Wrap results in a `receipts` array
  and post to `/v1/events/{event_id}/receipts` using the provisioned token over the
  trusted venue connection. Check the per-record receipt ID and venue disposition.
  Call `edm_ack` after a durable accepted, held or duplicate result. Keep rejected
  and uncertain records for review. The venue return workflow needs the full receipt
  ID inventory, including previously acknowledged IDs, from the application handling
  that workflow.
- A storage error aborts the operation. After an uncertain write, reopen from storage
  and reconcile before making claims about success. The pair engine's local undo window
  does not survive a reboot. If a peer revoke cannot be persisted on this badge, the
  venue must reconcile the original revocation from its originating badge. Either
  valid signed revocation wins at the venue.

The default journal reserves space for an approval, a confirmation and a revocation
per encounter, plus room for ACK compaction. It holds up to 21 encounters per assignment.
The bridge authenticates record contents when replaying or exporting. The journal provides
bounded local retention and needs a protected storage backend for confidentiality or
rollback protection. Use a fresh journal after verified reassignment.

## Host test

Set up the venue development environment with `uv sync` in the `venue` directory.
With MSVC installed, run `firmware/edith/meeting/test.ps1`. The test builds the DLL
and uses the venue's Python environment. Synthetic credentials are generated in a
temporary database and fixture HMAC calls use Python's standard library. The test
covers bilateral approval, retry, reboot, durable ACK, authenticated peer undo,
venue rejection of a modified MAC and revocation precedence. It uploads the
mutual approvals to the actual venue API in both orders.

The bridge and ESP-IDF HMAC adapter are separate source files for integration into
the badge app. This host test exercises the transport, journal and MAC contracts
without enabling radio, flashing hardware or measuring durability on a physical card.
Live firmware still uses a desk-issued ticket scoped to a pair for authenticated
BLE meetings. The simulated authenticated discovery does not replace that ticket.
