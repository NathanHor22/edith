# Edith Luma roster adapter

This optional Python 3.9+ CLI stages a roster import for a single Edith event. It makes read-only
Luma requests and writes a local handoff file for the venue operator. The adapter has no Python
package dependencies.

The adapter reads all pages from `GET /v1/events/guests/list`, following `has_more` and
`next_cursor` using `pagination_cursor`. It reads each approved guest through
`GET /v1/events/guests/get` to inspect `event_ticket_orders[].amount_refunded`. Guest IDs,
rather than ticket keys or email addresses, are the stable source identifiers.
[Luma guest listing](https://docs.luma.com/reference/get_v1-events-guests-list) ·
[Luma guest details](https://docs.luma.com/reference/get_v1-events-guests-get) ·
[Luma OpenAPI schema](https://public-api.luma.com/openapi.json)

## Test with synthetic fixtures

```powershell
Set-Location ticketing
py -3 -m unittest -v
```

From the repository root, with the venue's Python environment already installed, run
`.enue\.venv\Scripts\python.exe -B -m ticketing.rehearse` for the synthetic
Luma-to-venue rehearsal. It compares the saved desk state against an independent
CSV import after duplicate pages and import replay, a late registrant, a
cancellation, a verified simulated return, and a venue restart. It uses fixture
responses in memory and a temporary SQLite database.

## Stage and apply a roster

Use a calendar-scoped Luma API key in the `LUMA_API_KEY` environment variable. Luma API access
requires Luma Plus. Keep the key in an operator secret store and keep bundles in an
access-controlled directory outside the repository. The bundle contains a private roster.
[Luma authentication and requirements](https://docs.luma.com/reference/getting-started-with-your-api)

```powershell
py -3 luma.py --luma-event evt-your-event --venue-event edith-pilot --out first.handoff.json
```

Inspect the JSON bundle in a text editor. Review the `scope` and all `review` entries first.
Exit code 2 means the batch is blocked for review. Exit code 1 means the adapter could not
complete the pull or write the handoff. A successful pull with no changes has a null
`import_request`.

When the batch is ready, send only the nested `import_request` to the venue endpoint. Set
`EDITH_OPERATOR_TOKEN` to the operator token issued for the venue event and point
`$venue` at its trusted server.

```powershell
$venue = 'http://127.0.0.1:8000'
$handoff = Get-Content -LiteralPath first.handoff.json -Raw | ConvertFrom-Json
if ($handoff.blocked -or $null -eq $handoff.import_request) { throw 'No import is ready' }
$body = $handoff.import_request | ConvertTo-Json -Compress
Invoke-RestMethod -Method Post -Uri "$venue/v1/events/$($handoff.scope.venue_event)/roster/import" -Headers @{
    Authorization = "Bearer $env:EDITH_OPERATOR_TOKEN"
} -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

Retry a failed handoff using the same JSON body and operation ID. After venue confirmation,
keep the reviewed bundle as the baseline for the next pull:

```powershell
py -3 luma.py --luma-event evt-your-event --venue-event edith-pilot --previous first.handoff.json --out second.handoff.json
```

Keep using the same baseline until the venue confirms a new handoff. A repeat against that
baseline produces the same operation ID and CSV. A repeat against the applied result stages
no changes. Initialize a baseline with a new Edith roster or after staff have reconciled
existing venue records against Luma IDs. Run one operator handoff at a time.

## Eligibility and review

- A new roster entry requires an approved guest, one current ticket and no reported refunds
  or ticket invalidation. The external ID is the Luma guest ID prefixed with `luma-`.
- Registration email is used only for delivery. The adapter imports no registration answers,
  phone number, LinkedIn URL or shareable contact email. Networking and all sharing flags
  default to off. Collect explicit consent in Edith using the venue's approved process.
- A previously active guest who declines, loses eligibility or has a reported refund becomes
  an explicit `cancelled` row, which invokes venue roster revocation on import. Partial
  refunds also produce cancellations. Review other valid tickets with the organiser before
  considering reinstatement. Finish the venue return and wipe workflow before badge reuse.
- A missing previously active guest, changed identity, replaced ticket, multiple tickets,
  or reinstatement blocks import. Resolve the record with the organiser and venue staff.
  Re-run after correcting the source or reconcile manually in the venue before advancing
  the baseline. Omission from a pull does not independently revoke a venue record.
- Conflicting duplicate pages, malformed pagination and a change between listing and detail
  reads abort the pull. The provider reads are not a transactional snapshot. Pull again before
  check-in and final reconciliation, and handle differences found after the import.
- The per-approved-guest detail reads can encounter Luma's rate limit. The CLI paces reads and retries HTTP 429 after the provider's requested delay. It sends no webhooks and calls no write endpoints.
  A ticket transfer or refund involving several tickets requires manual reconciliation.
  [Luma rate limits](https://docs.luma.com/reference/rate-limits)
