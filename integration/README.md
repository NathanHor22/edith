# Edith local integration rehearsal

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
roster. It compiles reciprocal suggestions using venue assignment IDs, then
submits two independently signed approvals. A separate pair cancels before
its late approval arrives. Badge return checks include missing wipe proof,
verified wipe, repeat return and reassigning a returned device in another
event. The venue rejects cross-event access and the old device credential.

The venue freezes the export and runs its real HTTP outbox. Each contact in
the two private CSVs contains only the fields that person approved. Replay
preserves the two sent jobs and the four private R2 objects. The rehearsal
also checks that credentials are required to fetch inbox entries and that
the entries cannot be fetched through a different event path.
