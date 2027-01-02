import asyncio

from pilot.stage import Room
from test_stage import Output, packet


class NoSpeaker(Output):
    def start(self):
        raise AssertionError("The board cannot start the PA")

    def play(self, frame):
        raise AssertionError("The board cannot play a frame")


def test_board_only_500_distinct_wearers_no_pa_or_anonymous_upgrade():
    async def run():
        room = Room(NoSpeaker(), lambda _: "Where is lunch?", lambda: 1)
        room.worker = asyncio.Semaphore(8)
        log = [[] for _ in range(500)]
        for i in range(500):
            room.attach(i, log[i].append)
            room.names[i] = f"Guest {i}"
        assert room.control("open_board", 0)
        assert not room.control("open_live", room.revision)
        assert room.snapshot()["mode"] == "board"
        for i in range(500):
            assert log[i] == ["BOARDONLY"]
            room.receive(i, b"JOIN 1")
            room.receive(i, b"ANON 1")
            assert i not in room.clips
            room.receive(i, b"BOARD 1")
            room.receive(i, b"BOARD 1")
            room.receive(i, packet(b"L"))
            room.receive(i, packet(b"A"))
            assert not room.clips[i][2]
            for _ in range(10):
                room.receive(i, packet(b"B"))
            room.receive(i, b"POST 1")
            room.receive(i, b"POST 1")
            assert log[i][-1].startswith("QUEUED")
        assert not room.live and not room.waiting and not room.cards
        await asyncio.gather(*(job for job, _ in room.jobs.values()))
        card, = room.snapshot()["cards"]
        assert card["count"] == 500 and set(card["names"]) == set(room.names.values())
        assert all(messages.count("POSTED 1") == 1 for messages in log)
        assert room.control("close", 0)
        assert not room.authors and not room.cards and not room.jobs
    asyncio.run(run())


def test_live_is_available_without_model_and_rejects_recording():
    room = Room(Output())
    log = []
    room.attach("a", log.append)
    assert not room.control("open_board", 0)
    assert room.control("open_live", 0)
    assert log == ["LIVEONLY"]
    room.receive("a", b"BOARD 1")
    room.receive("a", b"ANON 1")
    assert not room.clips
    room.receive("a", b"JOIN 1")
    assert room.live == ("a", 1)
    room.receive("a", packet(b"B"))
    assert not room.output.frames


def test_board_preserves_meaning_deduplicates_authors_and_refuses_unknown_identity():
    async def run():
        texts = iter(["How much is 1 unit?", "Can you tell us how much is 1 unit?",
                      "How much is 1 unit!", "How much is 2 units?", "How much is not included?"])
        room = Room(NoSpeaker(), lambda _: next(texts))
        room.names = {"a": "First", "b": "Second"}
        for user in ("a", "b", "missing"):
            room.attach(user, lambda _: None)
        assert room.control("open_board", 0)
        room.receive("missing", b"BOARD 1")
        assert not room.clips
        for n, user in enumerate(["a", "b", "a", "a", "b"], 1):
            room.receive(user, f"BOARD {n}".encode())
            for _ in range(10):
                room.receive(user, packet(b"B", n))
            room.receive(user, f"POST {n}".encode())
            await room.jobs[user][0]
        assert len(room.cards) == 3
        assert room.snapshot()["cards"][0] == dict(text="How much is 1 unit?", count=2, names=["First", "Second"])
    asyncio.run(run())


def test_finish_board_does_not_drop_the_last_people_or_accept_late_arrivals():
    async def run():
        room = Room(NoSpeaker(), lambda _: "Where is lunch?")
        room.names = {"a": "A", "b": "B", "late": "C"}
        log = {user: [] for user in room.names}
        for user, messages in log.items():
            room.attach(user, messages.append)
        assert room.control("open_board", 0)
        original = room.revision
        for user in ("a", "b"):
            room.receive(user, b"BOARD 1")
            for _ in range(10):
                room.receive(user, packet(b"B"))
        room.receive("a", b"POST 1")
        assert room.control("end_board", original)
        assert room.wrapping and room.held and room.open
        assert not room.control("end_board", original)
        assert room.snapshot()["recording"] == room.snapshot()["processing"] == 1
        room.intake(False)  # an agenda update must not let new requests in
        room.receive("late", b"BOARD 1")
        assert log["late"][-1] == "CLOSE" and "late" not in room.clips
        room.receive("b", b"POST 1")
        await asyncio.gather(*(task for task, _ in room.jobs.values()))
        assert not room.pending_board and room.open
        assert log["a"][-1] == log["b"][-1] == "POSTED 1"
        assert room.snapshot()["cards"][0]["names"] == ["A", "B"]
        assert room.control("end_board", room.revision)
        assert not room.open and not room.cards and not room.wrapping
        room.output = Output()
        assert room.control("open_live", room.revision)
        assert not room.control("end_board", room.revision)
        assert not room.held and room.open
    asyncio.run(run())


def test_display_wakes_on_coauthor_without_invalidating_host_controls():
    async def run():
        room = Room(NoSpeaker(), lambda _: "")
        room.names = {"a": "A", "b": "B"}
        assert room.control("open_board", 0)
        revision = room.revision
        room.post_card("a", "What?", "what")
        cursor = room.cursor()
        poll = asyncio.create_task(room.wait_for_change(cursor))
        await asyncio.sleep(.04)
        assert not poll.done()
        room.post_card("b", "What?", "what")
        await asyncio.wait_for(poll, .3)
        assert room.cursor() != cursor and len(room.cards) == 1
        assert room.control("end_board", revision)
        assert not room.cursor()
    asyncio.run(run())
