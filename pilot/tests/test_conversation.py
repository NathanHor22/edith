
import asyncio
import pytest
from pilot.conversation import Conversations, suggestions
from pilot.stage import Room, FRAME
from test_stage import Output, packet


a, b = "a"*32, "b"*32


def fixture(users=(a, b), capacity=2, reader=lambda _: "I'll send the prototype tomorrow."):
    now = [0.]
    room = Room(Output(), reader, lambda: now[0])
    memory = room.conversations = Conversations(room, capacity=capacity)
    log = {p: [] for p in users}
    for p in users:
        room.attach(p, log[p].append)
    return room, memory, log, now


def link(r, x=a, y=b, proof="f"*32):
    r.receive(x, f"PAIRED {y} {proof}".encode())
    r.receive(y, f"PAIRED {x} {proof}".encode())


def light(r, m, log, x=a, y=b):
    label = log[x][-1]
    assert label == log[y][-1] and label.startswith("LIGHT ")
    key = int(label.split()[1])
    r.receive(x, f"LIT {key}".encode())
    r.receive(x, packet(b"M", key))
    assert not m.by_user[x].active and not m.by_user[x].audio
    r.receive(y, f"LIT {key}".encode())
    assert log[min(x, y)][-1] == f"LISTEN {key}"
    return key


@pytest.mark.parametrize("first", [True, False, None])
@pytest.mark.parametrize("second", [True, False, None])
def test_choices(first, second):
    r, m, log, now = fixture()
    for p, answer in zip((a, b), (first, second)):
        if answer is not None:
            m.choice(p, answer)
    r.receive(a, f"PAIRED {b} {'2'*32}".encode())
    assert not m.sessions
    link(r)
    assert bool(m.sessions) == bool(first and second)
    if first and second:
        key = light(r, m, log)
        r.receive(b, packet(b"M", key))
        r.receive(a, packet(b"M", key-1))
        assert not m.by_user[a].audio
        r.receive(a, packet(b"M", key))
        assert len(m.by_user[a].audio) == FRAME
        assert not r.output.frames and not r.clips and not r.cards


@pytest.mark.parametrize("why", ["undo", "withdraw", "disconnect", "stale", "stage", "early_end"])
def test_stops_and_no_late_result(why):
    async def go():
        r, m, log, now = fixture()
        for p in (a, b):
            m.choice(p, True)
        link(r)
        key = light(r, m, log)
        s = m.by_user[a]
        for _ in range(20):
            r.receive(a, packet(b"M", key))
        for _ in range(25):
            r.receive(a, b"M" + key.to_bytes(4, "big") + bytes(FRAME))
        assert len(s.jobs) == 1 and not s.audio
        if why == "undo":
            r.receive(b, f"DROP {key}".encode())
        elif why == "withdraw":
            m.choice(b, False)
        elif why == "disconnect":
            r.detach(b)
            r.attach(b, log[b].append)
        elif why == "stale":
            now[0] += 2
            r.tick()
        elif why == "stage":
            r.control("open", 0)
            r.receive(a, packet(b"M", key))
            r.control("close", 0)
        else:
            r.receive(a, f"END {key}".encode())
        await asyncio.gather(*s.jobs)
        link(r)
        assert not (s.items or s.audio or m.sessions or m.by_user or m.drafts or r.output.frames)
    asyncio.run(go())


def test_stop_after_save_and_expiry():
    async def go():
        r, m, log, now = fixture()
        for p in (a, b):
            m.choice(p, True)
        link(r)
        key = light(r, m, log)
        s = m.by_user[a]
        for second in range(1, 32):
            now[0] = second
            for p in (a, b):
                r.receive(p, f"LIT {key}".encode())
            r.tick()
        for p in (a, b):
            r.receive(p, f"SAVED {key}".encode())
        for _ in range(18):
            r.receive(a, packet(b"M", key))
        r.receive(b, f"END {key}".encode())
        await asyncio.gather(*s.jobs)
        assert not r.output.frames and not m.by_user and not m.sessions
        assert not s.audio and not s.items
        assert m.drafts[key][2] == [dict(kind="promise", words="I'll send the prototype tomorrow.",
                                         when="tomorrow", owner="unknown")]
        now[0] += 1801
        r.tick()
        assert not m.drafts
    asyncio.run(go())


def test_cautious_extraction():
    assert not list(suggestions("He said I'll email tomorrow. Maybe I'll send it. I won't send it."))
    rows = list(suggestions("Saya akan hantar demo esok. 我会明天发送样品。 We need a PCB maker."))
    assert [x["kind"] for x in rows] == ["promise", "promise", "opportunity"]
    assert [x.get("when") for x in rows] == ["esok", "明天", None]
    assert all(x["owner"] == "unknown" for x in rows)


def test_250_pairs_and_admission():
    for limit in (2, 250):
        users = [f"{i:032x}" for i in range(500)]
        r, m, log, now = fixture(users, limit)
        for p in users:
            m.choice(p, True)
        for i in range(250):
            x, y = users[2*i:2*i+2]
            link(r, x, y, f"{i:032x}")
            if i < limit:
                key = light(r, m, log, x, y)
                r.receive(x, b"M" + key.to_bytes(4, "big") + bytes(FRAME))
                assert not m.sessions[key].audio
        assert len(m.sessions) == limit
        assert sum(any(msg.startswith("LISTEN ") for msg in stream) for stream in log.values()) == limit
        r.control("open", 0)
        assert not m.sessions and not r.output.frames
