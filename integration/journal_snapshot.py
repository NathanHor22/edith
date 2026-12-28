"""Offline SQLite journal backup and restore for an isolated rehearsal."""

from contextlib import closing
from hashlib import file_digest
import json
import sqlite3

JOURNALS = {
    "venue.sqlite": ("events", "event_id"),
    "voice.sqlite": ("sessions", "event"),
}
PILOT = {
    "venue.sqlite3": ("events", "event_id"),
    "voice.sqlite3": ("sessions", "event"),
    "notes.sqlite3": ("notes", "event"),
}


def open_readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def digest(path):
    with path.open("rb") as data:
        return file_digest(data, "sha256").hexdigest()


def verify(path, name, event):
    table, event_column = (PILOT if name in PILOT else JOURNALS)[name]
    with closing(open_readonly(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"{name} failed SQLite integrity check")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError(f"{name} failed SQLite foreign-key check")
        if name == "notes.sqlite3":
            # The guest may have a daily message but no private recordings.
            db.execute("SELECT event, owner, clip, sealed FROM notes LIMIT 0")
            db.execute("SELECT event, owner, day, sealed FROM test_mail LIMIT 0")
            return
        if name == "voice.sqlite3" and not db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone():
            return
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


def verify_owners(root):
    with (closing(open_readonly(root / "venue.sqlite3")) as venue,
          closing(open_readonly(root / "notes.sqlite3")) as notes):
        for event, owner in notes.execute("SELECT event,owner FROM notes UNION SELECT event,owner FROM test_mail"):
            if not venue.execute("SELECT 1 FROM assignments WHERE event_id=? AND assignment_id=?",
                                 (event, owner)).fetchone():
                raise ValueError("Private notebook does not match venue assignments")


def take_snapshot(venue, voice, destination, event):
    """Original two-journal rehearsal. Pause writes until the manifest is complete."""
    _snapshot(dict(zip(JOURNALS, (venue, voice), strict=True)), destination, event, 1)


def take_pilot_snapshot(source, destination, event):
    """Pause all pilot writers, including collectors, before copying the three journals."""
    _snapshot({name: source / name for name in PILOT}, destination, event, 2)


def _snapshot(files, destination, event, version):
    destination.mkdir(mode=0o700, exist_ok=False)
    fingerprints = {}
    for name, source in files.items():
        copy = destination / name
        backup(source, copy)
        verify(copy, name, event)
        fingerprints[name] = digest(copy)
    if version == 2:
        verify_owners(destination)
    manifest = destination / "manifest.json"
    manifest.write_text(json.dumps({"version": version, "event": event, "sha256": fingerprints}),
                        encoding="utf-8")


def restore_snapshot(source, destination, event, *, pilot=False):
    """Require explicit pilot format so a legacy snapshot cannot silently drop private notes."""
    files, version = (PILOT, 2) if pilot else (JOURNALS, 1)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("version") != version or manifest.get("event") != event:
        raise ValueError("snapshot does not match the expected event or format")
    fingerprints = manifest.get("sha256")
    if not isinstance(fingerprints, dict) or fingerprints.keys() != files.keys():
        raise ValueError("snapshot manifest has incomplete checksums")
    for name in files:
        copy = source / name
        if not copy.is_file() or copy.is_symlink():
            raise ValueError(f"{name} must be a local snapshot file")
        if any(copy.with_name(copy.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError(f"{name} snapshot must be a standalone SQLite file")
        if digest(copy) != fingerprints[name]:
            raise ValueError(f"{name} checksum mismatch")
        verify(copy, name, event)

    if pilot:
        verify_owners(source)
    destination.mkdir(mode=0o700, exist_ok=False)
    for name in files:
        copy = destination / name
        backup(source / name, copy)
        verify(copy, name, event)
