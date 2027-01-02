
import secrets
import sqlite3

import pytest
from cryptography.exceptions import InvalidTag
from pilot.followups import FollowUps, handbook, spreadsheet
from pilot.memory_service import MemoryService
from pilot.stage_service import StageService
from test_pilot import bearer, checked, new_event, rig
from test_stage import Output


item = dict(kind="promise", words="I will send the prototype tomorrow.", when="tomorrow", owner="unknown")


def test_confirmed_items_sealed_scoped_and_revocable(tmp_path):
    now = [123]
    path = tmp_path / "items.db"
    secret = secrets.token_bytes(32)
    db = FollowUps(path, secret, "first", lambda: now[0])
    key = db.save("one", "two", 1, 0, item, "me")
    assert key == db.save("one", "two", 1, 0, item, "me")
    assert b"prototype" not in path.read_bytes()
    assert not db.read("two")
    assert not FollowUps(path, secret, "second", lambda: now[0]).read("one")
    db.delete("two", key)
    rows = db.read("one")
    assert len(rows) == 1 and rows[0]["owner"] == "me"
    assert not handbook(rows, {})["people"]
    assert "'=hidden" in spreadsheet(handbook(rows, {"two": "=hidden"}))
    db.withdraw("two")
    assert not db.read("one")
    db.save("one", "two", 1, 0, item, "them")
    now[0] += 7*86400
    assert not db.read("one")
    db.expire()
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    db.save("one", "two", 1, 0, item, "them")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE items SET expires=expires+1")
    with pytest.raises(InvalidTag):
        db.read("one")


def test_report_groups_by_local_confirmation_day_and_excludes_inactive_peers():
    def row(key, when, owner, kind, contact="one"):
        return dict(id=key, confirmed=when, owner=owner, kind=kind, contact=contact,
                    action="Send the demo.", deadline=None)
    first = row("1", 57599, "me", "promise")
    second = row("2", 57600, "unknown", "opportunity")
    book = handbook([first, first, second, row("3", 57600, "them", "offer", "gone")],
                    {"one": "Test"}, 480)
    assert book["days"] == [
        dict(day="1970-01-01", contacts=1, promises=1, opportunities=0, actions=1),
        dict(day="1970-01-02", contacts=1, promises=0, opportunities=1, actions=1)]
    assert book["people"][0]["next"] == first["action"]
    assert spreadsheet(book).count("Send the demo.") == 2


def test_optional_model_cannot_invent_or_assign():
    from types import SimpleNamespace
    from pilot.evidence import EvidenceFilter
    def review(content):
        model = SimpleNamespace(create_chat_completion=lambda **kw: {"choices": [{"message": {"content": content}}]})
        return EvidenceFilter(model)("I will send the prototype tomorrow. We need tools.")
    assert review('{"keep":[0]}') == [item]
    for value in ('{"keep":[0],"owner":"guest"}', '{"keep":[true]}', '{"keep":[3]}', 'bad'):
        assert not review(value)


@pytest.fixture
def private(monkeypatch, tmp_path):
    result = []
    def factory(settings, store):
        s = StageService(settings, store, "field", tmp_path, Output())
        s.room.reader = lambda _: "Speech"
        s.memory = MemoryService(s)
        result.append(s.memory)
        return s
    monkeypatch.setattr(StageService, "configured", staticmethod(factory))
    return result


def test_private_endpoint(private, rig):
    client, admin, clock = rig
    op, first = new_event(client, admin, "field", "test-first")
    base = "/venue/v1/events/field"
    checked(client.post(base + "/roster/import", headers=op, json={
        "operation_id": "add-peer", "csv": "external_id,name,delivery_email\n"
        "guest,Synthetic Guest,pilot@example.test\n"
        "peer,Synthetic Peer,peer@example.test\n"}))
    second = checked(client.post(base + "/assignments", headers=op, json={
        "operation_id": "issue-peer", "registrant_id": "peer", "device_id": "test-second"}), 201)["package"]
    x, y = [p["assignment_id"] for p in (first, second)]
    auth, other = [bearer(p["credentials"]["device_token"]) for p in (first, second)]
    def call(headers, action, code=200, **kw):
        res = client.post(base + "/memory", headers=headers, json=dict(action=action, **kw))
        if code == 200:
            assert res.headers["cache-control"] == "no-store"
        return checked(res, code)
    call(op, "enable", 403)
    assert not call(auth, "status")["enabled"]
    assert call(auth, "enable")["enabled"]
    assert call(other, "enable")["enabled"]
    m = private[0]
    m.live.drafts[710] = m.live.clock()+1800, (x, y), [item, dict(item, words="I will send an invoice.")]
    assert call(auth, "status")["suggestions"][0]["owner"] == "unknown"
    call(auth, "dismiss", meeting=710, position=1)
    call(auth, "confirm", 409, meeting=710, position=1)
    call(auth, "confirm", 409, meeting=900)
    result = call(auth, "confirm", meeting=710, owner="me")
    assert not result["suggestions"] and len(result["handbook"]["people"]) == 1
    assert not call(other, "status")["handbook"]["people"]
    assert "prototype" in call(auth, "export")["csv"] and "invoice" not in call(auth, "export")["csv"]
    call(other, "withdraw")
    assert not call(auth, "export")["handbook"]["people"] and not m.live.drafts
    clock[0] += 100
    call(auth, "status", 403)
