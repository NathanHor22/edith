"""A 12-hour day with a synthetic guest. No hardware, model or external service."""
import asyncio
from contextlib import closing
from datetime import datetime
import hashlib
import secrets
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from edith_venue import db
from edith_venue.config import Settings
from edith_venue.export import compute_export
from edith_venue.security import mac_hex, unit_key, wipe_message
from edith_voice.worker import work_one
from pilot import agenda, handbook, notes
from pilot.launcher import create_app
from test_pilot import assignment_path, bearer, checked, clip, new_event, provision, session


class DayBadge:
    """The card and command boundary. Only the wearer can add a note."""
    def __init__(self, assignment):
        self.assignment = assignment
        self.queue = {}
        self.plan = []
        self.connected = True
        self.reads = 0

    def record(self, number):
        # Distinct valid WAVs, with fixture transcripts supplied by the test.
        self.queue[f"{number:032x}"] = clip()[:-2] + number.to_bytes(2, "little")

    async def request(self, command, size=None):
        if not self.connected:
            raise OSError("venue Wi-Fi unavailable")
        if command.startswith("PLAN "):
            self.plan.append(command)
            return b"OK"
        if not self.queue:
            assert command == "NOTE NEXT"
            return b"EMPTY"
        key = next(iter(self.queue))
        audio = self.queue[key]
        digest = hashlib.sha256(audio).hexdigest()
        if command == "NOTE NEXT":
            return f"NOTE {key} {digest} {len(audio)}".encode()
        if command == f"NOTE FETCH {key}":
            assert size == len(audio)
            self.reads += 1
            return audio
        assert command == f"NOTE COMMIT {key} {digest}"
        del self.queue[key]
        return b"SAVED"


def check_in(client, settings):
    auth, package = new_event(client, bearer(settings.admin_token), "day", "ed33-" + "a" * 24)
    checked(client.post("/venue/v1/events/day/roster/import", headers=auth, json={
        "operation_id": "attendees",
        "csv": ("external_id,name,company,delivery_email,networking_opt_in\n"
                "guest,Synthetic Guest,Studio,pilot@example.test,true\n"
                "lim,Daniel Lim,Signal Labs,lim@example.test,true\n"
                "tan,Daniel Tan,Toolbox,tan@example.test,true\n")
    }))
    return auth, package


def ask_question(client, operator, package):
    voice = provision(client, operator, package)
    sid = session(client, "day", operator)
    prefix = f"/voice/v1/sessions/{sid}"
    permit = checked(client.post(prefix + "/permits", headers=voice, json={"question": "opening"}))
    data = clip()
    headers = {**voice, "X-Session": sid, "X-Permit": permit["token"],
               "X-SHA256": hashlib.sha256(data).hexdigest()}
    checked(client.put("/voice/v1/questions/opening/audio", headers=headers, content=data))
    text = "Where is the workshop?"
    assert work_one(client.app.state.voice_store, lambda _: text)
    assert checked(client.get(prefix + "/dashboard", headers=operator)) == {"groups": []}
    checked(client.post(prefix + "/questions/opening/review", headers=operator, json={
        "operation": "review-opening", "device": voice["X-Device"], "decision": "approve"}))
    return prefix, text


def test_conference_day(tmp_path, monkeypatch):
    start = int(datetime.fromisoformat("2026-12-29T08:00+08:00").timestamp())
    now = start
    settings = Settings(str(tmp_path / "venue.sqlite3"), secrets.token_bytes(32),
                        secrets.token_urlsafe(32), credential_ttl_seconds=13 * 3600)
    app = create_app(settings, tmp_path / "voice.sqlite3", clock=lambda: now)
    with TestClient(app) as client, closing(db.connect(settings.database_path)) as conn:
        auth, package = check_in(client, settings)
        badge = DayBadge(package["assignment_id"])
        book = notes.Notebook(conn, tmp_path / "notes.sqlite3", settings.master_secret,
                              auth["Authorization"].split()[1], "day", badge.assignment, clock=lambda: now)
        day = tmp_path / "day.csv"
        day.write_text("start,minutes,title,room\n"
                       "2026-12-29T09:00+08:00,60,Opening,Hall A\n"
                       "2026-12-29T12:00+08:00,60,Lunch,Level 1\n"
                       "2026-12-29T13:00+08:00,45,Workshop,Hall B\n")
        monkeypatch.setattr(agenda, "time", SimpleNamespace(time=lambda: now))
        assert asyncio.run(agenda.provision(book, badge, day)) == 3
        now = start + 90 * 60
        prefix, question = ask_question(client, auth, package)
        now = start + 4 * 3600
        badge.connected = False
        assert badge.plan[1].endswith("1200|Lunch|Level 1")
        badge.record(1)
        now += 3600
        assert badge.plan[2].endswith("1300|Workshop|Hall B")
        badge.record(2)
        assert not book.preview()
        now = start + 10 * 3600
        badge.connected = True
        phrases = {1: "I met Daniel from Signal Labs. Send drawings on Tuesday.",
                   2: "Saya jumpa Daniel. Hantar demo esok."}
        asyncio.run(notes.sync(book, badge, lambda data: phrases[data[-2]]))
        assert not badge.queue and badge.reads == 2
        matched, ambiguous = book.preview()
        assert matched["name"] == "Daniel Lim" and matched["highlights"][0]["when"] == "Tuesday"
        assert "name" not in ambiguous and ambiguous["text"] == phrases[2]
        assert checked(client.get(prefix + "/dashboard", headers=auth)) == {
            "groups": [{"text": question, "count": 1}]}
        assert not compute_export(conn, "day", 1)["recipients"]
        assert not conn.execute("SELECT * FROM test_inbox").fetchall()
        assert handbook.mailbox(book) == "created"
        message = handbook.mailbox(book, read=True)
        assert message["To"] == "pilot@example.test" and question not in message.get_content()
        assert "Daniel Lim" in message.get_content() and "Hantar demo esok." in message.get_content()
        now = start + 12 * 3600
        device = package["device_id"]
        key = unit_key(settings.master_secret, device)
        challenge, nonce = secrets.token_hex(16), secrets.token_hex(16)
        identity = "\n".join(("edith-id-v1", device, badge.assignment, challenge, nonce, "bound"))
        grant = checked(client.post(assignment_path(package) + "/badge", headers=auth, json={
            "action": "wipe", "inventory": [], "challenge": challenge, "nonce": nonce,
            "state": "bound", "proof": mac_hex(key, identity.encode())}))
        operation = grant["operation_id"]
        proof = mac_hex(key, wipe_message("day", badge.assignment, device, operation))
        result = checked(client.post(assignment_path(package) + "/return", headers=auth,
                                     json={"operation_id": operation, "wipe_proof": proof}))
        assert result["wipe_verified"]
        with pytest.raises(ValueError, match="current note owner"):
            book.preview()
        with pytest.raises(ValueError, match="current note owner"):
            handbook.mailbox(book, read=True)
        checked(client.post(assignment_path(package) + "/voice", headers=auth), 409)
