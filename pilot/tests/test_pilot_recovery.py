"""Crash disposable collectors and recover locally. No hardware or running pilot."""
import asyncio
from contextlib import closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import sys
from types import SimpleNamespace

from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient
import pytest

from edith_venue import db
from edith_venue.config import Settings
from integration.journal_snapshot import restore_snapshot, take_pilot_snapshot
from pilot import handbook, notes
from pilot.launcher import create_app
from test_conference_day import DayBadge, ask_question, check_in
from test_notes import notebook, rig


# Runs only in a new Python interpreter against the test's temporary databases.
# No close(), destructors or finally blocks. Supply ephemeral secrets via stdin.
CRASH = """
import json, os, sys
from edith_venue import db
from pilot.note_store import Notebook
args = json.load(sys.stdin)
conn = db.connect(args['venue'])
book = Notebook(conn, args['notes'], bytes.fromhex(args['secret']), args['operator'],
                'day', args['owner'], clock=lambda: 1000)
if args['before']:
    conn.create_function('power_loss', 0, lambda: os._exit(71))
    conn.execute('CREATE TEMP TRIGGER fail AFTER INSERT ON notebook.notes BEGIN SELECT power_loss(); END')
book.save(args['clip'], args['digest'], 'I met Daniel Lim. Send a sample on Monday.')
os._exit(72)
"""


@pytest.mark.parametrize("before", [True, False])
def test_collector_crash_and_standby(tmp_path, before):
    primary, snapshot, standby = (tmp_path / part for part in ("primary", "snapshot", "standby"))
    primary.mkdir()
    cfg = Settings(str(primary / "venue.sqlite3"), secrets.token_bytes(32), secrets.token_urlsafe(32))
    def now():
        return 1000

    with TestClient(create_app(cfg, primary / "voice.sqlite3", clock=now)) as client:
        auth, package = check_in(client, cfg)
        path, question = ask_question(client, auth, package)
        badge = DayBadge(package["assignment_id"])
        badge.record(1)
        key, audio = next(iter(badge.queue.items()))
        operator = auth["Authorization"].split()[1]
        args = dict(venue=cfg.database_path, notes=str(primary / "notes.sqlite3"),
                    secret=cfg.master_secret.hex(), operator=operator, owner=badge.assignment,
                    before=before, clip=key, digest=hashlib.sha256(audio).hexdigest())
        child = subprocess.run([sys.executable, "-B", "-c", CRASH], text=True, input=json.dumps(args),
                               cwd=Path(__file__).resolve().parents[2], timeout=30, capture_output=True)
        assert child.returncode == (71 if before else 72)
        # Neither exit acknowledged the badge. On restart resolve any pending
        # SQLite transaction before taking a snapshot with writes paused.
        with closing(db.connect(cfg.database_path)) as conn:
            book = notes.Notebook(conn, primary / "notes.sqlite3", cfg.master_secret,
                                  operator, "day", badge.assignment, clock=now)
            assert len(book.preview()) == (0 if before else 1)
            assert handbook.mailbox(book) == "created"
            assert badge.queue and (primary / "venue.sqlite3-wal").exists()
            take_pilot_snapshot(primary, snapshot, "day")

    with pytest.raises(ValueError):
        restore_snapshot(snapshot, standby, "wrong-event", pilot=True)
    with pytest.raises(ValueError):
        restore_snapshot(snapshot, standby, "day")
    assert not standby.exists()
    restore_snapshot(snapshot, standby, "day", pilot=True)
    cfg = replace(cfg, database_path=str(standby / "venue.sqlite3"))
    with (TestClient(create_app(cfg, standby / "voice.sqlite3", clock=now)) as client,
          closing(db.connect(cfg.database_path)) as conn):
        book = notes.Notebook(conn, standby / "notes.sqlite3", cfg.master_secret,
                              operator, "day", badge.assignment, clock=now)
        assert handbook.mailbox(book, read=True)["To"] == "pilot@example.test"
        reads = []

        def reader(data):
            reads.append(data)
            return "I met Daniel Lim. Send a sample on Monday."

        asyncio.run(notes.sync(book, badge, reader))
        assert not badge.queue and reads == ([audio] if before else [])
        assert len(book.preview()) == 1
        assert handbook.mailbox(book) == ("updated" if before else "unchanged")
        assert handbook.mailbox(book, read=True).get_content().count("Send a sample on Monday.") == 1
        assert conn.execute("SELECT count(*) FROM notebook.test_mail").fetchone()[0] == 1
        assert client.get(path + "/dashboard", headers=auth).json() == {
            "groups": [{"text": question, "count": 1}]}
        with pytest.raises(FileExistsError):
            restore_snapshot(snapshot, standby, "day", pilot=True)

    with closing(db.connect(cfg.database_path)) as conn:
        wrong = notes.Notebook(conn, standby / "notes.sqlite3", secrets.token_bytes(32),
                               operator, "day", badge.assignment, clock=now)
        with pytest.raises(InvalidTag):
            wrong.preview()
    with (snapshot / "notes.sqlite3").open("ab") as damaged:
        damaged.write(b"damaged")
    with pytest.raises(ValueError, match="checksum"):
        restore_snapshot(snapshot, tmp_path / "damaged", "day", pilot=True)
    assert not (tmp_path / "damaged").exists()


def test_reject_mixed_pilot_directories_before_manifest(notebook, tmp_path):
    book, _, _ = notebook
    book.save("one", "hash", "I met Daniel Lim")
    book.conn.execute("UPDATE notebook.notes SET owner='someone-else'")
    backup = tmp_path / "mixed"
    with pytest.raises(ValueError, match="does not match venue assignments"):
        take_pilot_snapshot(tmp_path, backup, "notes")
    assert not (backup / "manifest.json").exists()


@pytest.mark.parametrize("step", ["before-read", "during-fetch", "before-ack", "after-ack"])
def test_wifi_fails_and_recovers_across_two_notes(notebook, monkeypatch, step):
    book, _, _ = notebook
    badge = DayBadge(book.assignment)
    badge.record(1)
    badge.record(2)
    recovered, reads, delays = False, [], []
    normal = badge.request

    async def flaky(command, size=None):
        nonlocal recovered
        if not recovered:
            if step == "before-read" or (step == "during-fetch" and "FETCH" in command):
                recovered = True
                raise asyncio.IncompleteReadError(b"", 16)
            if "COMMIT" in command:
                recovered = True
                if step == "after-ack":
                    await normal(command, size)
                raise ConnectionResetError()
        return await normal(command, size)

    async def backoff(seconds):
        delays.append(seconds)

    def reader(data):
        reads.append(data[-2])
        return "I met Daniel Lim" if data[-2] == 1 else "I met Daniel Tan"

    monkeypatch.setattr(notes, "asyncio", SimpleNamespace(
        sleep=backoff, IncompleteReadError=asyncio.IncompleteReadError))
    badge.request = flaky
    asyncio.run(notes.sync(book, badge, reader))
    assert recovered and delays == [1] and reads == [1, 2] and not badge.queue
    assert [n["name"] for n in book.preview()] == ["Daniel Lim", "Daniel Tan"]
