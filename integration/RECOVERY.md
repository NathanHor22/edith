# Offline journal recovery rehearsal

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
