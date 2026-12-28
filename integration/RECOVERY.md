# Offline journal recovery rehearsal

## Batch 084 · Recover one pilot with private notes

From the repository root run

```powershell
uv --project pilot run --locked pytest -q pilot/tests/test_pilot_recovery.py pilot/tests/test_interrupted_upload.py pilot/tests/test_kube32.py pilot/tests/test_wireless.py
```

The tests interrupt a simulated wireless fetch and both sides of the
acknowledgement. They also stop a disposable Python collector during an
insert and after commit. The badge still has its original clip ID. When the
collector runs again it either saves the uncommitted clip or acknowledges
the committed one without another transcription. An active assignment, its
original keys and the same event are required. Only the test child exits
abruptly. The host, USB ports, network settings and real services stay up.

The pilot snapshot format adds the notebook and its encrypted test inbox.
It requires a pilot directory containing `venue.sqlite3`, `voice.sqlite3`
and `notes.sqlite3`. The SQLite files contain the whole pilot directory's
event data, so keep the source, snapshot and standby private. The event
argument verifies the expected event and does not filter other data.

For a controlled rehearsal, stop writes to **all three** files, including
collectors. Keep the venue secret and operator credentials separately.
Call `take_pilot_snapshot(primary, snapshot, event)` from
`integration.journal_snapshot` with directory paths as `pathlib.Path`
objects. A complete manifest has version 2. After closing the primary,
call `restore_snapshot(snapshot, standby, event, pilot=True)` with a new
destination. Verify the active assignment and private preview before
resuming badge sync. Do not start an incomplete restore.

The test starts the restored services explicitly and uses a simulated radio.
Kube32 monitors badge availability. Moving a snapshot, fencing the previous
writer, restarting laptop services and restoring Wi-Fi access remain
operator steps. A snapshot cannot recover later writes already removed from
a badge. Protect the original disk until every receipt has been reconciled.

## Two-journal venue and voice rehearsal

Run from the repository root with the existing venue Python environment.

```powershell
.\venue\.venv\Scripts\python.exe -B -m integration.rehearse_recovery
```

The rehearsal creates synthetic records in two temporary SQLite journals. An unavailable
cloud stub leaves an outbox job retryable while local processing continues. A later attempt
settles that job using the same delivery key. The rehearsal snapshots while both journals
have committed WAL frames and restores to a separate standby directory. The original
services close before the standby opens either journal.

The standby replays accepted badge receipts, the finalisation operation, and an audio
upload. It finishes the unsent test inbox entry and preserves the sent entry and settled
cloud job. An in-memory Redis stub rebuilds one wakeup from the durable audio queue after
stream loss, and the worker consumes the original audio once. All temporary data is
discarded after the run.

The SQLite backup API captures committed WAL changes. Pause writes to both journals
before taking the snapshot so the pair represents one stop point. A snapshot set is ready
only after its manifest is present. The restore verifies the event and file integrity
before creating an exclusive new destination directory. Keep the source and snapshot
private and retain the same venue credentials separately from the database. The manifest
checks accidental corruption and event selection. Keep sole writer ownership with the
primary until standby activation.

Use this synthetic rehearsal to verify the software path. A separate venue drill must
test Wi-Fi loss, persistent storage transfer, writer handoff on the actual standby and
delivery provider reconciliation beyond the snapshot stop point.
