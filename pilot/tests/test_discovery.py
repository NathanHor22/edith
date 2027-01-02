import asyncio
import hashlib
import sqlite3
from types import SimpleNamespace
import time

import pytest

from pilot.discovery import Discovery, History
from pilot.stage import Room
from pilot.stage_service import StageService
from test_stage import Output


def badges(tmp_path, count=4):
    t = [0.0]
    room = Room(Output(), None, lambda: t[0])
    logs = {str(i): [] for i in range(count)}
    for wearer, messages in logs.items():
        room.attach(wearer, messages.append)
    history = History(tmp_path / "main", bytes(32), "test", room.clock)
    room.discovery = Discovery(room, history)
    room.discovery.sync(logs.keys())
    return room, t, logs


def observe(room, a, b):
    tokens = room.discovery.tokens
    return b"NEAR" + tokens[a] + tokens[b]


def tick(room, t, *pairs):
    room.discovery.sync(set(room.peers))
    for a, b in pairs:
        msg = observe(room, a, b)
        for _ in range(3):
            room.receive(a, msg)
    t[0] += 5


def test_500_automatic_sightings_persist_once_after_restart(tmp_path):
    r, t, logs = badges(tmp_path, 500)
    pairs = [(str(i), str(i ^ 1)) for i in range(500)]
    assert len(r.discovery.users) == len(set(r.discovery.tokens.values())) == 500
    assert all(len(messages[0]) == 22 for messages in logs.values())
    for _ in range(6):
        tick(r, t, *pairs)
        assert not r.discovery.pending
    for _ in range(2):
        tick(r, t, *pairs)
        assert len(r.discovery.pending) == 250
        asyncio.run(r.discovery.flush(logs))
    assert not r.discovery.pending
    hints = [s[5:] for s in logs["0"] if s.startswith("HINT ")]
    assert len(hints) == 1
    assert hints[0][16:] == hashlib.sha256((hints[0][:16]+"1").encode()).hexdigest()[:32]
    history = History(tmp_path / "main", bytes(32), "test", r.clock)
    names = {"0": "Zero", "1": "One", "2": "Two"}
    assert history.read("0", names) == [dict(name="One", first=35, last=40)]
    assert history.read("0", {"0": "Zero"}) == []
    assert History(tmp_path / "main", bytes(32), "other", r.clock).read("0", names) == []
    history.withdraw("0")
    assert history.read("1", names) == []
    t[0] += 8 * 86400
    assert not history.read("2", {"2": "Two", "3": "Three"})


def test_simultaneous_loss_replays_walkby_and_switching(tmp_path):
    r, t, logs = badges(tmp_path)
    d = r.discovery
    stale = observe(r, "0", "1")
    for _ in range(8):
        tick(r, t, ("0", "1"), ("2", "2"))
    assert not d.pending
    for _ in range(4):
        tick(r, t, ("0", "1"), ("1", "0"))
    for _ in range(4):
        tick(r, t, ("0", "3"), ("3", "0"))
    assert not d.pending
    r.detach("3")
    r.attach("3", logs["3"].append)
    for _ in range(4):
        tick(r, t, ("0", "3"), ("3", "0"))
    assert not d.pending
    t[0] = 121
    d.sync(logs.keys())
    r.receive("0", stale)
    r.receive("1", observe(r, "0", "1"))
    assert not d.observed
    d.sync({"0", "1"})
    assert logs["3"][-1] == "REST"
    assert r.control("open", 0)
    assert not d.tokens and not d.observed
    assert logs["0"][-2:] == ["REST", "LIVEONLY"]
    assert not r.output.frames and not r.cards


def test_ambiguity_and_storage_outage(tmp_path, monkeypatch):
    r, t, logs = badges(tmp_path)
    d = r.discovery
    for _ in range(8):
        tick(r, t, ("0", "1"), ("1", "2"), ("2", "0"))
    assert not d.pending
    for _ in range(8):
        tick(r, t, ("0", "1"), ("1", "0"))
    with monkeypatch.context() as m:
        def locked(pairs):
            raise sqlite3.OperationalError()
        m.setattr(d.history, "save", locked)
        with pytest.raises(sqlite3.Error):
            asyncio.run(d.flush(logs))
    assert d.pending == {("0", "1")}
    asyncio.run(d.flush({"0"}))
    assert not d.history.read("0", logs)


def test_only_live_networking_breaks(tmp_path):
    s = StageService(None, SimpleNamespace(clock=lambda: 0), "event", tmp_path, Output())
    s.seen = time.monotonic()
    s.programme = SimpleNamespace(running=True, current=dict(kind="break", title="Networking"),
                                  seconds_left=lambda now: 42)
    assert s.networking()
    s.programme.current["title"] = "Registration"
    assert not s.networking()
    s.programme.current.update(title="Talk", kind="talk")
    assert not s.networking()
    s.programme.current.update(title="Coffee", kind="break")
    s.seen -= 10
    assert not s.networking()
