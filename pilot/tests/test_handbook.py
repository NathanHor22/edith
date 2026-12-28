"""Private handbooks never enter the contact outbox or a real mail service."""
from datetime import datetime
import json
import secrets

from cryptography.exceptions import InvalidTag
import pytest

from pilot.handbook import mailbox
from test_notes import notebook, rig


def approve(book, peer, at, *, reverse=False, kind="approve"):
    a, b = (peer, book.assignment) if reverse else (book.assignment, peer)
    book.conn.execute("INSERT OR IGNORE INTO encounters(event_id,encounter_id,party_low,party_high,created_at)"
                      " VALUES('notes','exchange',?,?,?)", (book.assignment, peer, at))
    book.conn.execute("INSERT INTO receipts VALUES('notes',?,'exchange',?,?,?,1,'email','','',"
                      "'accepted','desk',?)", (a + kind, a, b, kind, at))


def test_local_inbox_uses_only_confirmed_fields_and_current_consent(notebook, tmp_path):
    book, peer, _ = notebook
    book.conn.execute("UPDATE registrants SET share_email=1, contact_email='approved@example.test', "
                      "phone='+123456789', share_phone=1 WHERE registrant_id='dan'")
    book.save("a", "hash", "Met Daniel Lim. I promised a quote tomorrow.")
    approve(book, peer, 990)
    assert mailbox(book) == "created"
    first = mailbox(book, read=True)
    assert first["To"] == "pilot@example.test"
    assert "I promised a quote tomorrow." in first.get_content()
    assert "approved@example.test" not in first.get_content()
    assert mailbox(book) == "unchanged"
    approve(book, peer, 999, reverse=True)
    with pytest.raises(ValueError, match="Stale"):
        mailbox(book, read=True)
    assert mailbox(book) == "updated"
    body = mailbox(book, read=True).get_content()
    assert "approved@example.test" in body and "dan@example.test" not in body
    assert "+123456789" not in body and "optout" not in body
    assert "You promised" in body
    assert book.conn.execute("SELECT COUNT(*) FROM notebook.test_mail").fetchone()[0] == 1
    for table in ("test_inbox", "delivery_jobs", "cloud_exports"):
        assert not book.conn.execute("SELECT * FROM " + table).fetchall()
    for path in tmp_path.glob("notes.sqlite3*"):
        assert b"approved@example.test" not in path.read_bytes()
    approve(book, peer, 1000, kind="revoke")
    with pytest.raises(ValueError, match="Stale"):
        mailbox(book, read=True)
    assert mailbox(book) == "updated"
    assert "approved@example.test" not in mailbox(book, read=True).get_content()
    book.clear()
    with pytest.raises(ValueError, match="No handbook"):
        mailbox(book, read=True)


def test_midnight_sync_retry_and_confirmation_day(notebook):
    book, peer, clock = notebook
    clock[0] = datetime.fromisoformat("2026-12-29T23:59:59+08:00").timestamp()
    book.conn.execute("UPDATE assignments SET credential_expires_at=?", (clock[0] + 3600,))
    book.save("a", "one", "Met Daniel. Call on Monday.")
    approve(book, peer, clock[0])
    clock[0] += 1
    book.save("a", "one", "Met Daniel. Call on Monday.")
    book.save("b", "two", "Met Daniel Tan. Hantar esok.")
    approve(book, peer, clock[0], reverse=True)
    yesterday = "2026-12-29"
    mailbox(book, yesterday)
    mailbox(book)
    before = mailbox(book, yesterday, read=True).get_content()
    after = mailbox(book, read=True).get_content()
    assert "Monday" in before and "Hantar" not in before and "ABC Electronics" not in before
    assert "Monday" not in after and "Hantar" in after and "ABC Electronics" in after
    with pytest.raises(ValueError):
        mailbox(book, "2026-12-31")


def test_older_undated_notes_stay_in_full_preview_only(notebook):
    book, _, _ = notebook
    book.save("a", "one", "Met Daniel. Hantar demo.")
    raw = book.conn.execute("SELECT sealed FROM notebook.notes").fetchone()[0]
    note = book._open("a", raw)
    note.pop("synced_at")
    nonce = secrets.token_bytes(12)
    old = nonce + book.box.encrypt(nonce, json.dumps(note).encode(), b"a")
    book.conn.execute("UPDATE notebook.notes SET sealed=?", (old,))
    assert "Hantar" in book.preview()[0]["text"]
    mailbox(book)
    assert "Hantar" not in mailbox(book, read=True).get_content()


def test_unsafe_destination_and_damaged_mail_fail_closed(notebook):
    book, _, _ = notebook
    mailbox(book)
    book.conn.execute("UPDATE registrants SET delivery_email='example@example.com' WHERE registrant_id='guest'")
    with pytest.raises(ValueError, match="synthetic"):
        mailbox(book)
    book.conn.execute("UPDATE registrants SET delivery_email='pilot@example.test' WHERE registrant_id='guest'")
    book.conn.execute("UPDATE notebook.test_mail SET sealed=randomblob(60)")
    with pytest.raises(InvalidTag):
        mailbox(book, read=True)
