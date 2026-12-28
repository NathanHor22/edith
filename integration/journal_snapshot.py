"""Offline SQLite journal backup and restore for an isolated rehearsal."""

from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import sqlite3

JOURNALS = {
    "venue.sqlite": ("events", "event_id"),
    "voice.sqlite": ("sessions", "event"),
}


def open_readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def digest(path):
    with path.open("rb") as data:
        return file_digest(data, "sha256").hexdigest()


def verify(path, name, event):
    table, event_column = JOURNALS[name]
    with closing(open_readonly(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"{name} failed SQLite integrity check")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError(f"{name} failed SQLite foreign-key check")
        if not db.execute(
            f"SELECT 1 FROM {table} WHERE {event_column} = ? LIMIT 1", (event,),
        ).fetchone():
            raise ValueError(f"{name} does not contain the expected event")


def backup(source, destination):
    # The SQLite backup API reads committed transactions in the WAL.
    with closing(open_readonly(source)) as db, closing(sqlite3.connect(destination)) as target:
        db.backup(target, pages=128)
        target.execute("PRAGMA journal_mode = DELETE")
        target.commit()


def take_snapshot(venue, voice, destination, event):
    """Create a new snapshot set. Pause application writes across both source databases."""
    destination.mkdir(mode=0o700, exist_ok=False)
    fingerprints = {}
    for name, source in zip(JOURNALS, (venue, voice), strict=True):
        copy = destination / name
        backup(source, copy)
        verify(copy, name, event)
        fingerprints[name] = digest(copy)
    manifest = destination / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "event": event, "sha256": fingerprints}),
                        encoding="utf-8")


def restore_snapshot(source, destination, event):
    """Validate both journals before writing them into a new standby directory."""
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("version") != 1 or manifest.get("event") != event:
        raise ValueError("snapshot does not match the expected event or format")
    fingerprints = manifest.get("sha256")
    if not isinstance(fingerprints, dict) or fingerprints.keys() != JOURNALS.keys():
        raise ValueError("snapshot manifest has incomplete checksums")
    for name in JOURNALS:
        copy = source / name
        if any(copy.with_name(copy.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError(f"{name} snapshot must be a standalone SQLite file")
        if digest(copy) != fingerprints[name]:
            raise ValueError(f"{name} checksum mismatch")
        verify(copy, name, event)

    destination.mkdir(mode=0o700, exist_ok=False)
    for name in JOURNALS:
        copy = destination / name
        backup(source / name, copy)
        verify(copy, name, event)
