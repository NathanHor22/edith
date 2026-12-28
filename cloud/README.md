# Edith delivery Worker

The venue sends a finalised, consent-filtered export to this Worker. D1 freezes each event and
version and creates its recipient jobs atomically. Cloudflare Queues carries opaque job IDs and
R2 holds private CSVs and simulated messages. Miniflare supplies all three services locally.
Use synthetic contact details for rehearsals.

## Local rehearsal

From this directory with Node.js 22 and npm, run:

```powershell
npm ci
npm run typecheck
npm run lint
npm test
$env:WRANGLER_SEND_METRICS = 'false'
'OPERATOR_TOKEN=local-rehearsal-token' | Set-Content -Encoding utf8 .dev.vars
npm run migrate:local
npm run dev
```

Use `http://127.0.0.1:8788` as the FastAPI replay target and configure the same bearer token
on both services. Replay the venue export as the JSON body of
`POST /v1/events/{event}/finalise` with `Authorization: Bearer local-rehearsal-token`.
A 202 confirms the export and jobs were recorded and pending jobs were queued. Keep the export
and retry the same version after a connection error or a 503. A 409 requires operator review
because that version was already frozen with different contents. A 410 means the version has
expired. Limits are 500 recipients and 512 KiB per request.

```powershell
$worker = 'http://127.0.0.1:8788'
$headers = @{ Authorization = 'Bearer local-rehearsal-token' }
$body = @{
    event_id = 'rehearsal'
    version = 1
    recipients = @(@{
        assignment_id = 'badge-a'
        delivery_email = 'guest-a@example.test'
        contacts = @(@{ name = 'Guest B'; company = 'Edith Workshop' })
    })
} | ConvertTo-Json -Depth 6
Invoke-RestMethod -Method Post -Uri "$worker/v1/events/rehearsal/finalise" -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod -Uri "$worker/v1/events/rehearsal/finalisations/1" -Headers $headers
Invoke-RestMethod -Uri "$worker/v1/events/rehearsal/test-inbox/1/badge-a/message.json" -Headers $headers
Invoke-WebRequest -Uri "$worker/v1/events/rehearsal/test-inbox/1/badge-a/contacts.csv" -Headers $headers -OutFile "$env:TEMP/edith-badge-a.csv"
```

Wait until the status response shows `states.sent` before reading the inbox. All reads require
the operator token. Each test inbox contains only the selected recipient's contacts. The route
uses assignment IDs from the venue and the bucket uses opaque object keys. For outage testing,
stop the Worker, finalise at the venue, then restart the Worker with the existing `.wrangler`
state and replay the venue outbox.

## Retry and retention

A repeated version with the same recipients returns `replay: true`. Recipient order and null
versus omitted optional fields preserve replay identity. Contact order determines the order
delivered. Recipient assignments and destination emails must be unique within a version.
The venue verifies receipts and filters contacts by consent before finalisation.
Before sending a queued export it compares the frozen contents with current eligibility,
receipts and field permissions. If they differ, the job fails with `finalisation_stale`.
Prepare a new version after reviewing the changes. If a previous handoff may have reached
the Worker, retire that version there as well.

After a withdrawal changes an export already handed to the Worker, send
`DELETE /v1/events/{event}/finalisations/{version}` with the operator token.
Retirement immediately blocks reads, replay and new delivery claims. It removes private
artifacts and jobs, with active leases left for the scheduled cleanup. Treat a live send
already submitted to the provider as delivered. Recheck venue consent before creating a
corrected version.

A replay or the five-minute scheduled sweep dispatches pending jobs and jobs with expired
consumer leases. Retries use the same private object keys and provider idempotency key.
A job with a first attempt older than 23 hours moves to `held`. This keeps live retries within
[Resend's idempotency window](https://resend.com/docs/dashboard/emails/idempotency-keys).
A provider rejection other than a conflict, rate limit or server error also becomes `held`.
The status endpoint shows counts by state. For live delivery, `sent` means Resend accepted
the request.

Private objects and delivery jobs expire after 30 days. The scheduled sweep clears expired
contents in batches. Event ID, version and aggregate metadata remain as tombstones to prevent
sending expired versions. Apply compatible backup and bucket lifecycle policies before
handling attendee data.

## Live delivery configuration

Use a D1 database with the migration applied, a private R2 bucket with public access disabled,
a Queue and the scheduled trigger. Store a random operator bearer token as a Worker secret and
use TLS. Set `DELIVERY_MODE=resend`, exactly one `LIVE_EVENT_ID`, a verified `RESEND_FROM` and
a Worker secret named `RESEND_API_KEY`. The ledger pins the mode at first finalisation. A
previously rehearsed export needs an explicitly finalised new version for live delivery.
Resend receives a separate email with an attached CSV per recipient.
