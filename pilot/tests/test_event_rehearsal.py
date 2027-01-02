
"""One 500-identity event through the badge protocol. No network or audio devices."""
import asyncio
from types import SimpleNamespace
import time

from pilot import programme_import
from pilot.stage_service import StageService
from test_programme import SAMPLE, START, DAY, NAMES
from test_stage import Output, packet


def test_one_room_late_speaker_and_500_badges(tmp_path):
    async def go():
        now = [START + 12*60]
        store = SimpleNamespace(clock=lambda: now[0])
        service = StageService(SimpleNamespace(database_path=tmp_path/"venue.db"),
                               store, "synthetic", tmp_path, Output())
        plan, r = service.programme, service.room
        r.reader = lambda _: "When can we test it?"
        service.eligible = True
        names = list(NAMES.values()) + list(range(498))
        logs = {user: [] for user in names}
        for user in names:
            r.attach(user, logs[user].append)
        plan.replace(DAY, 480, programme_import.preview(SAMPLE, NAMES)["rows"], NAMES)
        service.distribute(now[0])
        assert sum(any(m.startswith("UP ") for m in v) for v in logs.values()) == 1
        r.receive("Nathan Hor", b"BEGIN 1")
        assert plan.running
        now[0] += 1800
        service.seen = time.monotonic()
        r.receive("Nathan Hor", b"QA 2")
        assert plan.current["kind"] == "qa" and plan.seconds_left(now[0]) == 300
        assert r.open and r.snapshot()["connected"] == 500
        assert all("LIVEONLY" in v for v in logs.values())
        service.distribute(now[0])
        assert logs["Nathan Hor"][-1] == "TIMER 3 300"
        for i in range(478):
            r.receive(i, b"JOIN 1")
        assert r.live == (0, 1) and len(r.waiting) == 477
        for i in range(478, 498):
            r.receive(i, b"ANON 1")
            for _ in range(12):
                r.receive(i, packet(b"A"))
            r.receive(i, b"POST 1")
        await asyncio.gather(*(task for task, _ in r.jobs.values()))
        assert not r.snapshot()["cards"] and not r.clips
        assert not r.output.frames
        r.receive(0, packet())
        r.receive(0, b"LEAVE 1")
        r.receive("Nathan Hor", b"NEXT 3")
        assert r.called == (1, 1)
        r.receive(1, b"TALK 1")
        now[0] += 281
        service.sync_intake(now[0])
        assert r.held and not r.waiting
        r.receive(1, packet())
        assert len(r.output.frames) == 1
        r.receive(1, b"LEAVE 1")
        r.receive(2, b"JOIN 2")
        assert not r.live and logs[2][-1] == "CLOSE" and not r.snapshot()["cards"]
        plan.act("extend", 3, now[0])
        service.sync_intake(now[0])
        assert not r.held and logs[2][-1] == "LIVEONLY"
        assert r.control("close", 0)
        r.names = {user: f"Guest {user}" for user in names}
        assert service.control("choose_board", r.revision)
        service.seen = time.monotonic()
        r.receive("Nathan Hor", b"QA 4")
        assert r.open and r.mode == "board"
        assert all("BOARDONLY" in v for v in logs.values())
        for i in range(478, 498):
            r.receive(i, b"BOARD 3")
            for _ in range(12):
                r.receive(i, packet(b"B", 3))
            r.receive(i, b"POST 3")
        r.receive("Nathan Hor", b"FINISH 4")
        assert r.open and logs["Nathan Hor"][-1] == "RETRY"
        await asyncio.gather(*(task for task, _ in r.jobs.values()))
        card, = r.snapshot()["cards"]
        assert card["count"] == 20 and set(card["names"]) == {r.names[i] for i in range(478,498)}
        assert card["text"] == "When can we test it?"
        assert all("POSTED 3" in logs[i] for i in range(478,498))
        r.receive("Nathan Hor", b"FINISH 3")
        assert r.open  # stale button must not close the extended session
        r.receive("Nathan Hor", b"FINISH 4")
        assert not r.open and not r.snapshot()["cards"] and plan.current["kind"] == "break"
        plan.act("begin", 5, now[0])
        now[0] += 600
        plan.act("finish", 6, now[0])
        service.distribute(now[0])
        assert logs["Daniel Lim"][-1].startswith("UP 7 ")
        r.receive("Daniel Lim", b"BEGIN 7")
        assert plan.running and plan.current["owner"] == "Daniel Lim"
        await service.shutdown()
    asyncio.run(go())


def test_early_qa_keeps_unused_time_and_original_end(tmp_path):
    from pilot.programme import Programme
    p = Programme(tmp_path/"agenda.db", "demo")
    p.replace(DAY, 480, programme_import.preview(SAMPLE, NAMES)["rows"], NAMES)
    p.act("begin", 1, START)
    assert p.qa_handoff(START + 1200)
    assert p.seconds_left(START + 1200) == 25*60
    assert not p.qa_handoff(START + 1201)
    assert p.cue(START + 1201, "Nathan Hor") == "TIMER 3 1499"
