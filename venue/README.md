# Edith venue service

FastAPI + SQLite (WAL) service for the venue laptop. It covers batches 10 (local server),
11 (assignment and receipt sync), 13 (CSV import) and 14 (test delivery) from
[docs/EDITH.md](../docs/EDITH.md). It never sends real email or calls the cloud unless a cloud
URL is configured, and none is by default.

## Run

```sh
cd venue
uv sync
uv run pytest
```

To start a local server (optional, needs the `serve` extra):

```sh
uv sync --extra serve
# Generate your own values; nothing ships with a default secret.
export EDITH_VENUE_SECRET=$(python -c "import secrets; print(secrets.token_hex(32))")
export EDITH_VENUE_ADMIN_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
export EDITH_VENUE_DB=venue.sqlite3
uv run uvicorn --factory edith_venue:create_app --host 127.0.0.1 --port 8080
```

| Variable | Required | Meaning |
| --- | --- | --- |
| `EDITH_VENUE_SECRET` | yes | Hex, at least 32 bytes. Derives device receipt keys, device tokens and the package signing key. Changing it invalidates every issued badge |
| `EDITH_VENUE_ADMIN_TOKEN` | yes | At least 24 characters. Creates events and rotates operator tokens |
| `EDITH_VENUE_DB` | no | SQLite path, default `venue.sqlite3` |
| `EDITH_VENUE_CLOUD_URL` / `EDITH_VENUE_CLOUD_TOKEN` | no | Optional export. Use `https://worker.example/v1/events/{event_id}/finalise` with the literal placeholder for multiple events. HTTP is restricted to loopback. Redirects are refused. |

## Model

- **Event**: the unit of isolation. Each has its own operator token (stored as a hash). Every
  query is scoped by event; an unknown event and a foreign token both return 403.
- **Registrant**: one CSV row, keyed by `(event_id, external_id)`. Delivery email is stored
  separately from the contact fields the guest chose to share. Changing a contact value or
  permission bumps `consent_version`.
- **Assignment** (check-in): one active badge per registrant and one active assignment per
  device across all events. `active → revoked → returned` or `active → returned`. A device is
  reusable only after return.
- **Receipt**: badge-signed `approve` or `revoke` for one encounter.
- **Encounter**: bound to the first pair of assignments seen. State is derived:
  `pending`, `saved`, `held`, `revoked`, `rejected`.

## Auth

`Authorization: Bearer <token>` on everything except `/v1/health` and `/v1/trust-anchor`.

| Token | Issued by | Can |
| --- | --- | --- |
| Admin | environment | create events, rotate operator tokens |
| Operator (`eop_…`) | `POST /v1/events` | everything inside one event |
| Device (`edt_…`) | assignment package | `POST /v1/events/{event}/receipts` only, while the assignment is active and unexpired (24 h) |

## API

All mutating operator calls carry `operation_id` (8–128 of `[A-Za-z0-9._:-]`). Replaying an ID
with the same content returns the stored result; different content returns 409
`operation_conflict`. Errors look like `{"error": {"code", "message", "details?"}}`.

| Method and path | Auth | Purpose |
| --- | --- | --- |
| `GET /v1/health` | none | `{status, schema_version}` |
| `GET /v1/trust-anchor` | none | Ed25519 public key badges pin to verify packages |
| `POST /v1/events` `{event_id, name}` | admin | Create an event. Returns `operator_token` once |
| `POST /v1/events/{e}/operator-token` | admin | Rotate the operator token |
| `GET /v1/events/{e}` | operator | Summary counts |
| `POST /v1/events/{e}/roster/import` `{operation_id, csv}` | operator | Import or update the roster (all-or-nothing) |
| `GET /v1/events/{e}/registrants` | operator | Roster with check-in state, sharing choices and contact field availability |
| `POST /v1/events/{e}/registrants/{registrant_id}/sharing` `{operation_id, consent_version, networking_opt_in, share}` | operator | Record the guest's choices before issuing a badge |
| `POST /v1/events/{e}/assignments` `{operation_id, registrant_id, device_id}` | operator | Check in and return a signed package |
| `GET /v1/events/{e}/assignments` | operator | Assignment log |
| `GET /v1/events/{e}/assignments/{a}/package` | operator | Re-issue the package for an active badge |
| `POST /v1/events/{e}/assignments/{a}/badge` | operator | Verify the physical board, inspect state or authorize display and return |
| `POST /v1/events/{e}/assignments/{a}/revoke` `{operation_id, reason}` | operator | Lost badge, wrong person |
| `POST /v1/events/{e}/assignments/{a}/return` | operator | Upload journal, verify wipe, free the device |
| `POST /v1/events/{e}/receipts` `{receipts: [...]}` | operator or party device | Reconcile receipts (≤ 500), one result per record |
| `GET /v1/events/{e}/encounters?state=held` | operator | Staff review list |
| `POST /v1/events/{e}/encounters/{enc}/resolve` `{operation_id, decision: release\|reject}` | operator | Decide a held encounter |
| `GET /v1/events/{e}/preview` | operator | What finalise would freeze, plus blocking issues |
| `POST /v1/events/{e}/finalise` `{operation_id, allow_unreturned?}` | operator | Freeze export version N and queue one delivery per recipient |
| `GET /v1/events/{e}/exports/latest`, `/exports/{version}` | operator | Export JSON (cloud handoff format) |
| `POST /v1/events/{e}/deliveries/run` `{limit?}` | operator | Send due jobs to the test inbox |
| `POST /v1/events/{e}/deliveries/retry-failed` | operator | Requeue failed jobs |
| `GET /v1/events/{e}/deliveries` | operator | Job status, no addresses |
| `GET /v1/events/{e}/test-inbox` | operator | Messages "sent" |
| `POST /v1/events/{e}/cloud-export/run`, `/cloud-export/retry-failed`, `GET /cloud-export` | operator | Optional cloud handoff (409 `cloud_export_disabled` when unconfigured) |

### CSV columns

Required: `external_id, name, delivery_email`. Optional: `company, role, contact_email, phone,
linkedin, share_email, share_phone, share_linkedin, networking_opt_in, status, industry,
current_work, needs, offers, event_goal`. Booleans accept `true/false/yes/no/1/0`; blank shares
mean false and blank `networking_opt_in` means true. `status` is `active` or `cancelled`;
cancelling revokes the active badge. Rows missing from a later file are left unchanged.
Sample: [examples/synthetic_roster.csv](examples/synthetic_roster.csv).

At the desk, read the guest's current `consent_version` from the roster, record their
networking choice, and send the selected field names in `share` (any of `email`, `phone`
and `linkedin`). The roster exposes field availability without revealing contact values.
Reload the row after a version conflict. If a checked-in guest changes their choices,
return and reissue their badge before starting a new saved meeting. Treat imported
CSV rows as complete replacements and keep any desk choices when preparing corrections.

### Package

```json
{"package": {"package_version": 1, "event_id": "...", "assignment_id": "<32 hex>",
             "device_id": "...", "issued_at": 0, "expires_at": 0,
             "card": {"name": "...", "company": "...", "role": "..."},
             "consent_version": 1, "share": ["email"],
             "credentials": {"device_token": "edt_...", "receipt_key": "<64 hex>"}},
 "signature": "<ed25519 over canonical JSON of package>", "key_id": "..."}
```

Canonical JSON is `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`
in UTF-8. Private contact fields never appear in the package.

### Receipt

```json
{"receipt_id": "<32 lowercase hex>", "event_id": "...", "encounter_id": "<32 hex>",
 "assignment_id": "<signer>", "peer_assignment_id": "<peer>", "kind": "approve|revoke",
 "consent_version": 1, "share": ["email", "linkedin"], "mac": "<64 hex>"}
```

`mac = HMAC-SHA256(receipt_key, message)`, where `message` is these lines joined by `\n`, with no
trailing newline:

```
edith-receipt-v1
<receipt_id>
<event_id>
<encounter_id>
<assignment_id>
<peer_assignment_id>
<kind>
<consent_version>
<share sorted, comma-separated, empty if none>
```

Per-record result `status`: `accepted`, `held`, `duplicate` (with `stored_status`) or `rejected`
with a `reason`: `invalid_format`, `event_mismatch`, `invalid_peer`, `unknown_assignment`,
`unknown_peer`, `not_a_party`, `bad_signature`, `consent_version_mismatch` (approvals only),
`receipt_id_conflict` or `encounter_party_mismatch`. A badge may delete only acknowledged
records (accepted, held, duplicate). Accepted results include `encounter_state`.

Rules: a verified revoke from either party always wins, in any arrival order and despite consent
changes. An approval signed by an assignment that is no longer active when it arrives is `held`.
A receipt naming a different pair for a known encounter marks it conflicted and `held`. Staff
`release` or `reject` held encounters; a later revoke still wins over `release`.

### Two-badge trial

An event operator can post two authenticated assignment proofs to
`POST /v1/events/{e}/link-trials`. The `central` and `peripheral` objects each
contain `assignment_id`, `challenge`, `nonce`, `state` and `proof`. Both must be
bound, active, distinct, in this event, outside return and valid for at least
90 more seconds. The [desk](../pilot/README.md#bluetooth-trial) receives a
random ticket and two unit-specific authorizations in a no-store response.
Never log the body. Each badge checks its own current nonce and consumes it.
Offline revocations cannot recall an already issued ticket. The trial neither
records a meeting nor grants permission to share details.

For a manual meeting rehearsal, set `meeting` to `true` and allow 155 seconds of
remaining assignment lifetime. The venue authorizes `edith-meet-v1` separately
from `edith-link-v1`. Swapping modes invalidates the authorization. No button
decisions are accepted through this endpoint.

### Durable approvals

Set both `meeting` and `save` to true for the supervised
[save trial](../pilot/README.md#saved-meetings). Both active registrants
must allow networking and match their assigned consent versions. Each
`edith-save-v1` grant binds the peer, version and current field mask to the
one-use ticket. Grant issuance does not create an encounter.

An operator requests `read` at the badge endpoint with a fresh proof and
an index from 0 to 21. The badge signs the canonical approval with an
event and assignment key derived from its own unit credential. The existing
receipts endpoint requires this unit-derived signature for enrolled approvals.
The package key is sufficient only for simulated approvals or revocations.
A single approval stays pending. The
usual hold, revocation and export consent rules still apply.

After sync, the operator supplies the ordered `inventory` of receipt IDs in
the wipe request. The venue checks that it holds all those approvals for
this event and assignment, then binds their digest to the grant. A badge
with saved meetings refuses grants for missing, reordered or truncated lists.

### Return

For [enrolled devices](../pilot/README.md#enrolled-badges), the reserved `ed33-` prefix
selects a per-unit key that never appears in a guest package. The desk obtains a fresh
operation from the badge endpoint. Schema version 2 stores this operation and its
60-second deadline. Starting a return prevents new display grants on that assignment.
A retry replaces the prior operation. The ordinary return endpoint checks the unit's
proof, the current operation and any declared journal entries before freeing the device.
Forced return is unavailable on this path.

Simulated badges use the existing receipt-key contract.

```json
{"operation_id": "...", "receipts": [...], "journal_receipt_ids": ["..."],
 "wipe_proof": "<HMAC-SHA256(receipt_key, 'edith-wipe-v1\n<event>\n<assignment>\n<device>\n<operation_id>')>",
 "force_reason": null}
```

The uploaded receipts are stored first and kept even if the return is refused. The return then
requires every journal ID to be stored (409 `unaccounted_receipts`) and a valid wipe proof
(422 `wipe_not_verified`). Only simulated badges accept a recorded `force_reason`
to override both checks.

### Finalise and export

Finalise refuses while any encounter is held (409 `held_encounters`) or badges are still active
(409 `unreturned_devices`, unless `allow_unreturned`). Each call with a new `operation_id`
freezes the next version. Export format (shared with the cloud handoff):

```json
{"event_id": "string", "version": 1,
 "recipients": [{"assignment_id": "string", "delivery_email": "string",
                 "contacts": [{"name": "string", "company": "?", "email": "?", "phone": "?", "linkedin": "?"}]}]}
```

A contact field appears only if the peer approved it in that encounter's receipt, still permits
it in the roster and has a value. Both people must be active and opted in to networking.
Recipients are people, identified by their most recent `assignment_id`; people with no contacts
are omitted. Contacts are merged per person and sorted by name.

Delivery key: `{event_id}:{assignment_id}:v{version}`. Cloud idempotency key:
`{event_id}:v{version}`. Retries back off from 30 s, doubling to a 1 h cap, for 8 attempts,
then `failed` until an operator requeues. A send interrupted by a crash is retried after a
5-minute lease with the same key. CSV attachments prefix `= + - @ tab CR` with `'`.

## Extending

```python
from edith_venue import create_app
from edith_venue.deps import get_conn, get_ctx, require_operator  # reuse auth and DB access
app = create_app(extra_routers=[qa_router, sync_router])
```

Append schema changes to `db.MIGRATIONS`; never edit an applied migration. Inject `clock`,
`transport` and `cloud_sink` into `create_app` for tests.

## Known limits

- Jobs run when an operator calls the `run` endpoints. There is no background scheduler yet.
- The wipe proof authenticates a firmware report. It cannot independently establish
  physical erasure. Enrolled boards use a nonce and server-issued operation. Simulated
  boards use the operation ID alone.
- Device tokens are bearer tokens over the local network. TLS and per-device pairing belong to
  the deployment and are not implemented here.
- Receipt keys are derived from one master secret. Rotating the secret between events
  invalidates outstanding badges, which matches "rotate credentials between events", but there
  is no key versioning.
- Revocations reach offline badges only at their next sync. The server enforces them at
  reconciliation.
- No retention or purge job yet. The test inbox stores message bodies in the same database.
- Single writer: one venue process per database file. There is no standby replication.
- Real email delivery and the Cloudflare event service are out of scope. The HTTP cloud sink is
  untested against a live endpoint.
