"""No badge, network, model, real guest or cloud account required."""
import asyncio
from contextlib import closing
import hashlib
import secrets
import time
from types import SimpleNamespace

import pytest

from edith_venue import db
from edith_venue.errors import ApiError
from edith_venue.export import compute_export
from pilot import notes
from pilot.note_store import Notebook, Person, resolve
from test_pilot import checked, clip, new_event, rig


PEOPLE = [
    Person("a", "Daniel Lim", "ABC Electronics", True, False),
    Person("b", "Daniel Tan", "Beacon", True, False),
    Person("c", "Sarah Lim", "Bright Robotics", True, False),
]


@pytest.mark.parametrize("text,key", [
    ("Just spoke to Daniel Lim. Send him the prototype.", "a"),
    ("I met Daniel from A.B.C. Electronics.", "a"),
    ("Daniel from Beacon, send the drawing.", "b"),
    ("Tadi saya jumpa Daniel dari Beacon. Hantar demo esok.", "b"),
    ("Saya berbual dengan Sarah. Follow up next week.", "c"),
    ("DR. SARAH LIM — send the notes", "c"),
    ("I just met Daniel. Send an email.", None),
    ("Spoke to Daniel Liu at Beacon", None),
    ("I met Daniel Tan from ABC Electronics", None),
    ("I met Daniel Lim and Sarah Lim", None),
    ("I met Daniel from Beacon and Sarah Lim", None),
    ("I met Daniel Lim and I promised a demo", "a"),
    ("I just met Sarah. I promised a demo", "c"),
    ("I met Daniel Lim, then spoke to Sarah Lim", None),
    ("Send the report to Daniel Lim", None),
    ("I did not meet Daniel Tan", None),
    ("I met Sarahson", None),
    ("Met Sarah Jones", None),
    ("Met Sarah from Unknown", None),
    ("Reminder to buy batteries", None),
    ("", None),
])
def test_directory_decisions(text, key):
    person = resolve(text, PEOPLE)
    assert (person.key if person else None) == key


@pytest.mark.parametrize("text,key", [
    ("Tadi saya borak dengan Encik Muhammad Amir bin Ismail. Send demo esok.", "amir"),
    ("I just met Mohd Amir bin Ismail from Maju Tech. Hantar pricing.", "amir"),
    ("Sembang dengan Puan Nur dari Cahaya. Follow up minggu depan.", "nur"),
    ("I jumpa Nur dekat Maju Tech", None),
    ("Jumpa Nur tadi", None),
    ("Saya jumpa dengan Dr. Lim Wei Jian dari Maju Tech Sdn. Bhd.", "lim"),
    ("我刚和陈伟聊了十分钟。明天联系。", "chen"),
    ("刚认识了来自星辰科技的陈伟。Send demo tomorrow.", "chen"),
    ("我刚见到陈伟先生。", "chen"),
    ("认识了陈伟和李梅。", None),
    ("我刚认识了陈威。", None),
    ("I met Chen Wei", None),
])
def test_local_names_and_switches(text, key):
    people = [Person("amir", "Mohd Amir bin Ismail", "Maju Tech Sdn Bhd", True, False),
              Person("nur", "Nur Aina binti Salleh", "Cahaya Sendirian Berhad", True, False),
              Person("other", "Nur Aliya", "Damai", True, False),
              Person("lim", "Lim Wei Jian", "Maju Tech", True, False),
              Person("chen", "陈伟", "星辰科技", True, False)]
    person = resolve(text, people)
    assert (person.key if person else None) == key


def test_name_normalisation_cannot_force_a_match():
    people = [Person("1", "Muhammad Amir", "Daya", True, False),
              Person("2", "Mohd Amir", "Daya Sdn Bhd", True, False)]
    assert resolve("Saya jumpa Muhammad Amir dari Daya", people) is None


@pytest.fixture
def notebook(rig, tmp_path):
    client, admin, clock = rig
    auth, badge = new_event(client, admin, "notes", "ed33-" + "b" * 24)
    base = "/venue/v1/events/notes"
    checked(client.post(base + "/roster/import", headers=auth, json={
        "operation_id": "directory", "csv": (
            "external_id,name,company,delivery_email,networking_opt_in\n"
            "guest,Synthetic Guest,My company,pilot@example.test,true\n"
            "dan,Daniel Lim,ABC Electronics,dan@example.test,true\n"
            "tan,Daniel Tan,Beacon,tan@example.test,true\n"
            "no,Sarah Lim,Other,optout@example.test,false\n"
        )
    }))
    peer = checked(client.post(base + "/assignments", headers=auth, json={
        "operation_id": "second-badge", "registrant_id": "dan", "device_id": "unit-2",
    }), 201)["package"]["assignment_id"]
    with closing(db.connect(str(tmp_path / "venue.sqlite3"))) as conn:
        book = Notebook(conn, tmp_path / "notes.sqlite3", secrets.token_bytes(32),
                        auth["Authorization"].split()[1], "notes", badge["assignment_id"],
                        clock=lambda: clock[0])
        yield book, peer, clock


def test_local_only_scoped_and_no_retarget(notebook, tmp_path):
    book, peer, _ = notebook
    text = "I met Daniel Lim. Send confidential drawings."
    book.save("one", "hash", text)
    book.save("one", "hash", text)
    with pytest.raises(ValueError):
        book.save("one", "different", text)
    for i, words in enumerate(["I met Daniel", "I met Sarah Lim", "I met Synthetic Guest"]):
        book.save(str(i), "hash", words)
    first, *rest = book.preview()
    assert first == dict(text=text, name="Daniel Lim", company="ABC Electronics",
                         highlights=[dict(kind="follow_up", words="Send confidential drawings.")])
    assert all(set(note) == {"text"} for note in rest)
    assert compute_export(book.conn, "notes", 1)["recipients"] == []
    assert book.conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0
    assert not book.conn.execute("SELECT * FROM test_inbox").fetchall()
    assert b"confidential" not in (tmp_path / "notes.sqlite3").read_bytes()
    assert b"Daniel" not in (tmp_path / "notes.sqlite3").read_bytes()
    book.conn.execute("UPDATE registrants SET networking_opt_in=0 WHERE registrant_id='dan'")
    assert book.preview()[0] == {"text": text, "highlights": first["highlights"]}
    book.save("ambiguous", "hash", "Met Daniel")
    assert book.preview()[-1] == {"text": "Met Daniel"}
    book.conn.execute("UPDATE notebook.notes SET owner=? WHERE clip='one'", (peer,))
    assert len(book.preview()) == 4
    book.clear()
    assert book.preview() == []
    assert book.conn.execute("SELECT owner FROM notebook.notes").fetchone()[0] == peer


def test_only_confirmed_encounters_can_break_a_tie(notebook):
    book, peer, _ = notebook
    conn = book.conn
    conn.execute("INSERT INTO encounters(event_id,encounter_id,party_low,party_high,created_at)"
                 " VALUES('notes','meeting',?,?,1000)", (book.assignment, peer))

    def receipt(sender, other, kind="approve"):
        conn.execute("INSERT INTO receipts VALUES('notes',?,'meeting',?,?,?,1,'','','',"
                     "'accepted','desk',1000)", (sender + kind, sender, other, kind))

    receipt(book.assignment, peer)
    book.save("pending", "hash", "I met Daniel")
    assert "name" not in book.preview()[0]
    receipt(peer, book.assignment)
    book.save("both", "hash", "I met Daniel")
    assert book.preview() == [dict(text="I met Daniel"),
                              dict(text="I met Daniel", name="Daniel Lim", company="ABC Electronics")]
    receipt(peer, book.assignment, "revoke")
    assert all("name" not in note for note in book.preview())


class Badge:
    def __init__(self, book):
        self.assignment = book.assignment
        self.link = SimpleNamespace(expires=0)
        self.assignment_expires = time.time() + 3600
        self.audio = clip()
        self.digest = hashlib.sha256(self.audio).hexdigest()
        self.gets = self.acks = 0
        self.lose_ack = False

    async def request(self, operation, size=None):
        command = operation() if callable(operation) else operation
        purpose, action, sid, *fields = command.split()
        assert purpose == "NOTE"
        cid = "a" * 32
        if action == "OPEN":
            return f"CLIP {sid} {cid} {self.digest} {len(self.audio)} 1000".encode()
        if action == "GET":
            self.gets += 1
            assert fields == [cid] and size == len(self.audio)
            return self.audio
        assert action == "ACK" and fields == [cid, self.digest]
        self.acks += 1
        if self.lose_ack and self.acks == 1:
            raise OSError("simulated interruption")
        return b"SAVED"


def test_retry_commits_one_encrypted_note_without_disclosing_words(notebook):
    book, _, _ = notebook
    radio = Badge(book)
    radio.lose_ack = True
    logs = []
    text = "Met Daniel from Beacon. Call tomorrow."
    assert asyncio.run(notes.listen(book, radio, lambda _: text, 60, logs.append, repeat=False))
    assert radio.acks == 2 and radio.gets == 1 and text not in str(logs)
    assert book.preview() == [dict(text=text, name="Daniel Tan", company="Beacon",
                                   highlights=[dict(kind="follow_up", words="Call tomorrow.", when="tomorrow")])]


def test_next_note_has_a_new_id_without_extending_the_window(notebook, monkeypatch):
    book, _, _ = notebook
    radio = Badge(book)
    current = [time.time()]
    monkeypatch.setattr(notes, "time", SimpleNamespace(time=lambda: current[0]))
    monkeypatch.setattr(notes.questions, "time", notes.time)
    remaining = {}

    async def advance(delay):
        current[0] += delay

    async def request(operation, size=None):
        command = operation() if callable(operation) else operation
        purpose, action, sid, *fields = command.split()
        assert purpose == "NOTE"
        cid = hashlib.sha256(sid.encode()).hexdigest()[:32]
        if action == "OPEN":
            remaining[sid] = int(fields[0])
            return f"CLIP {sid} {cid} {radio.digest} {len(radio.audio)} 1000".encode()
        if action == "GET":
            assert fields == [cid]
            return radio.audio
        assert action == "ACK" and fields == [cid, radio.digest]
        return b"SAVED"

    radio.request = request
    monkeypatch.setattr(notes.asyncio, "sleep", advance)
    words = iter(["I met Daniel Lim", "I met Daniel"])
    assert asyncio.run(notes.listen(book, radio, lambda _: next(words), 7)) == 2
    assert list(remaining.values()) == [7000, 3750]
    assert len(book.preview()) == 2


def test_unheard_is_never_acknowledged(notebook):
    book, _, _ = notebook
    radio = Badge(book)
    request = radio.request

    async def unheard(command, size=None):
        if command.startswith("NOTE EMPTY "):
            return b"UNHEARD"
        return await request(command, size)

    radio.request = unheard
    sid = "s" * 24
    match = notes.questions.CLIP.fullmatch(asyncio.run(request("NOTE OPEN " + sid)).decode())
    assert not asyncio.run(notes.collect(book, radio, lambda _: "", sid, match))
    assert radio.gets == 1 and not radio.acks and not book.preview()


@pytest.mark.parametrize("case", ["digest", "peer", "expired", "returned", "operator"])
def test_never_ack_bad_or_unowned_notes(notebook, case):
    book, peer, clock = notebook
    radio = Badge(book)
    if case == "digest":
        radio.digest = "b" * 64
    if case == "peer":
        radio.assignment = peer
    if case == "operator":
        book.operator = "invalid"

    def reader(_):
        if case == "expired":
            clock[0] += 100
        if case == "returned":
            book.conn.execute("UPDATE assignments SET status='returned'")
        return "I met Daniel Lim"

    with pytest.raises((ValueError, ApiError)):
        asyncio.run(notes.listen(book, radio, reader, 60))
    assert not radio.acks
    assert not book.conn.execute("SELECT * FROM notebook.notes").fetchall()


def test_offline_sync_survives_interruption_without_repeating_whisper(notebook):
    book, _, _ = notebook
    radio = Badge(book)
    queue = ["a" * 32, "b" * 32]
    reads = []

    async def request(command, size=None):
        if command == "NOTE NEXT":
            return (f"NOTE {queue[0]} {radio.digest} {len(radio.audio)}".encode() if queue else b"EMPTY")
        if command.startswith("NOTE FETCH "):
            assert command == "NOTE FETCH " + queue[0] and size == len(radio.audio)
            reads.append(queue[0])
            return radio.audio
        assert command == f"NOTE COMMIT {queue[0]} {radio.digest}"
        assert book.received(queue[0], radio.digest)
        radio.acks += 1
        if radio.acks == 1:
            raise OSError("interrupted before commit")
        queue.pop(0)
        return b"SAVED"

    radio.request = request
    asyncio.run(notes.sync(book, radio, lambda _: "I met Daniel from Beacon"))
    assert reads == ["a" * 32, "b" * 32] and radio.acks == 3
    assert len(book.preview()) == 2 and not queue


def test_unreadable_card_never_consumes_note(notebook):
    book, _, _ = notebook
    radio = Badge(book)

    async def missing(command):
        assert command == "NOTE NEXT"
        return b"MISSING"

    radio.request = missing
    with pytest.raises(ValueError, match="original card"):
        asyncio.run(notes.sync(book, radio, None))
    assert not book.preview()
