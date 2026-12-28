# Edith local integration rehearsal

## Windows regression run

With MSVC x64 Build Tools, ESP-IDF 5.5.3, Python 3.11+, uv, Node 22+ and npm installed,
run these commands from the repository root.

```powershell
npm --prefix cloud ci
.\integration\check.ps1 -IdfPath $env:IDF_PATH
```

The script runs the portable firmware tests for both board targets, the venue,
matching, fleet and ticketing suites, the C-to-FastAPI tests, the 500-clip
simulation, Worker type checks, Oxlint, local Worker tests and the private inbox
rehearsal below. The Worker build uses Wrangler dry-run mode. The script never
flashes a badge. Build each firmware separately for its physical board.

## Four-guest event rehearsal

Run from the repository root with Node 22+, Python 3.11+ and uv.

```powershell
npm --prefix cloud ci
node integration/rehearse.mjs uv run --no-project --python 3.12 --with 'fastapi>=0.115,<1' --with 'pydantic>=2.7,<3' --with 'cryptography>=43' --with 'httpx>=0.27' python
```

If those Python packages are already cached, add `--offline` after `uv run`.
With the venue dependencies and httpx installed in your active Python
environment, run `node integration/rehearse.mjs`.

FastAPI runs in TestClient and writes to a temporary SQLite database. Miniflare
starts the real delivery Worker on a dynamically assigned loopback port with
temporary D1, Queue and R2 state. Each run uses a fresh local token and test
inbox mode. The script shuts down the Worker and discards rehearsal state.

The rehearsal checks in four synthetic attendees using the matches example
roster. During the talk, two simulated badges upload generated WAV test signals.
The voice worker uses deterministic fixture transcripts. The moderator approves
one question, rejects another and verifies that retention removes audio and records.
The rehearsal compiles reciprocal suggestions using venue assignment IDs, then
submits two independently signed approvals. A separate pair cancels before
its late approval arrives. Badge return checks include missing wipe proof,
verified wipe, repeat return and reassigning a returned device in another
event. The venue rejects cross-event access and the old device credential.

The venue freezes the export and runs its real HTTP outbox. Each contact in
the two private CSVs contains only the fields that person approved. Replay
preserves the two sent jobs and the four private R2 objects. The rehearsal
also checks that credentials are required to fetch inbox entries and that
the entries cannot be fetched through a different event path. After the previews,
retirement removes the Worker artifacts and blocks replay of that version.

## Synthetic room

Run `python -B -m integration.scale 25` from the repository root using the
venue environment. This checks a simulated fleet outage, the talk and a
room in which each guest meets two others. One in five connections is
cancelled. The desk must identify each missing approval before accepting
the final sync and signed return. The rehearsal compares every address,
contact and shared field in the private export with an independent list.
The export stays in a temporary database. No messages are sent.

Use size `100` for four simulated access points. One area loses service
during a session change. The exercise checks each offline, sleeping and
healthy badge, then replays the delayed area's contact receipts in reverse
order. Size `500` expands this to twenty simulated access points with five
in the affected area. No real Wi-Fi configuration changes are made.

Each size also runs a separate audio ownership check. Every badge uploads
a different generated one-second WAV using the same question number. The
rehearsal acquires up to 25 permits at a time, restarts the local service,
recovers each receipt and checks the private draft against the correct
device after processing all five queue shards. The projector must stay
empty. The clock and transcript text are synthetic. Requests run in process
and the workers drain sequentially. This measures correctness only.

The [recovery exercise](RECOVERY.md) uses separate journals and a standby
directory. Run it and all three room sizes with the Windows regression
script above or individually with the venue Python environment.

```powershell
python -B -m integration.rehearse_recovery
foreach ($size in 25, 100, 500) {
    python -B -m integration.scale $size
    if ($LASTEXITCODE) { throw "Room rehearsal failed for $size guests" }
}
```
