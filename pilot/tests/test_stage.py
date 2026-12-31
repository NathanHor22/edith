import asyncio
import secrets
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from pilot.stage import FRAME, Room, serve_badge
from pilot import wireless, questions


class Output:
    def __init__(self):
        self.frames = []

    def start(self):
        pass

    def play(self, frame):
        self.frames.append(frame)

    def flush(self):
        self.frames.clear()

    close = flush


def setup(num=2, model=None):
    now = [0.]
    r = Room(Output(), model, lambda: now[0])
    log = [[] for _ in range(num)]
    for i in range(num):
        r.attach(i, log[i].append)
    assert r.control("open", 0)
    return r, log, now


def packet(mode=b"L", seq=1):
    return mode + seq.to_bytes(4, "big") + bytes([7]) * FRAME


def test_500_first_press_and_handover():
    r, log, now = setup(500)
    for i in range(500):
        r.receive(i, b"JOIN 1")
        r.receive(i, b"JOIN 1")
        r.receive(i, packet())
    assert r.live == (0, 1) and len(r.waiting) == 499
    assert len(r.output.frames) == 1
    assert sum("GRANT 1" in commands for commands in log) == 1
    r.receive(0, b"LEAVE 1")
    assert r.answering and r.live is None and r.called is None
    rev = r.revision
    assert r.control("next", rev) and not r.control("next", rev)
    assert r.called == (1, 1) and log[1][-1] == "CALL 1"
    r.receive(1, packet())
    assert not r.output.frames
    now[0] += 10
    r.tick()
    assert r.called == (2, 1)
    r.receive(1, b"TALK 1")
    assert r.live is None
    r.receive(2, b"TALK 1")
    r.receive(2, packet())
    assert len(r.output.frames) == 1
    r.control("mute", 0)
    r.receive(2, packet())
    assert not r.output.frames and r.live is None
    r.control("close", 0)
    assert not r.open and not r.waiting and all(row[-1] == "CLOSE" for row in log)
    r.control("open", r.revision)
    r.receive(0, b"JOIN 1")
    assert not r.live and not r.waiting  # repeated request from closed turn
    r.receive(0, b"JOIN 2")
    assert r.live == (0, 2)


def test_loss_reconnect_and_timeout():
    r, log, now = setup()
    r.receive(0, b"JOIN 1")
    r.receive(0, packet())
    now[0] = .36
    r.receive(0, packet())
    r.tick()
    assert r.answering and not r.live and not r.output.frames
    r.receive(1, b"JOIN 1")
    r.control("next", r.revision)
    r.detach(1)
    r.attach(1, log[1].append)
    r.receive(1, b"TALK 1")
    assert not r.live and not r.called
    r.receive(1, b"JOIN 2")
    r.receive(1, packet())
    assert not r.output.frames
    for j in range(1, 102):
        now[0] += .2
        r.receive(1, packet(seq=2))
        r.tick()
    assert not r.live and not r.output.frames


def test_anonymous_499_concurrent_with_pa():
    def reader(data):
        assert data.startswith(b"RIFF") and len(data) == FRAME * 10 + 44
        return "How long?"

    async def run():
        r, log, _ = setup(500, reader)
        r.receive(0, b"JOIN 1")
        r.receive(0, packet())
        for i in range(1, 500):
            r.receive(i, b"ANON 1")
            for _ in range(10):
                r.receive(i, packet(b"A"))
            r.receive(i, packet())
            r.receive(i, b"POST 1")
            r.receive(i, b"POST 1")
        await asyncio.gather(*(j[0] for j in r.jobs.values()))
        assert r.snapshot()["cards"] == [{"text": "How long?", "count": 499}]
        assert not r.clips and not r.jobs and len(r.output.frames) == 1
        assert all(row[-1] == "POSTED" for row in log[1:])
        r.control("close", 0)
        assert not r.snapshot()["cards"]
    asyncio.run(run())


def test_closed_room_rejects_late_text():
    async def run():
        r, _, _ = setup(2, lambda _: "must never publish")
        for i in (0, 1):
            r.receive(i, b"ANON 1")
            for _ in range(10):
                r.receive(i, packet(b"A"))
        r.receive(0, b"CANCEL 1")
        r.receive(1, b"POST 1")
        pending = r.jobs[1][0]
        r.control("close", 0)
        r.control("open", r.revision)
        assert not r.buffered
        await pending
        assert not (r.cards or r.clips or r.jobs or r.output.frames)
    asyncio.run(run())


def test_slow_reader_progress_cancel_and_expiry():
    async def run():
        r, log, now = setup(3, lambda _: "Can we join?")
        async with r.worker:
            for i in range(3):
                r.receive(i, b"ANON 1")
                for _ in range(10):
                    r.receive(i, packet(b"A"))
                r.receive(i, b"POST 1")
            assert log[2][-1] == "QUEUED 1 3"
            tasks = [j[0] for j in r.jobs.values()]
            r.receive(1, b"CANCEL 1")
            now[0] += 70
            r.tick()
            assert set(r.buffered) == {0, 2} and log[2][-1] == "QUEUED 1 2"
            now[0] += 226
            r.tick()
            assert not r.buffered and not r.jobs and log[0][-1] == "FAILED"
        await asyncio.gather(*tasks)
        assert not r.cards
    asyncio.run(run())


def test_encrypted_loopback(monkeypatch):
    async def run():
        radio = questions.Radio(SimpleNamespace(address="127.0.0.1", expires=0, seed="e"*32),
                                "d"*32, secrets.token_bytes(32))
        r, _, _ = setup(0)
        sent = asyncio.Event()

        async def badge(reader, writer):
            challenge = secrets.token_bytes(16)
            writer.write(challenge)
            msg = await reader.readexactly(220)
            def key(label):
                return AESGCM(wireless.derived(radio.key, label, radio.link.seed))
            raw = key("voice-in").decrypt(msg[:12], msg[12:], challenge).rstrip(b"\0").decode()
            owner, op, up, down = raw.split()
            assert owner == radio.assignment and op == "STAGE"
            writer.write((21).to_bytes(4, "big") + key("voice-out").encrypt(challenge[:12], b"READY", msg))
            seq = 0

            async def read():
                nonlocal seq
                h = await reader.readexactly(2)
                data = await reader.readexactly(int.from_bytes(h, "big") + 16)
                seq += 1
                return AESGCM(bytes.fromhex(down)).decrypt((seq-1).to_bytes(12, "big"), data, h)

            def send(i, body):
                h = len(body).to_bytes(2, "big")
                writer.write(h + AESGCM(bytes.fromhex(up)).encrypt(i.to_bytes(12, "big"), body, h))

            assert await read() == b"LIVEONLY"
            send(0, b"JOIN 1")
            while (response := await read()) == b"PING":
                pass
            assert response == b"GRANT 1"
            send(1, packet())
            await writer.drain()
            sent.set()
            await reader.read()
            writer.close()

        async with await asyncio.start_server(badge, "127.0.0.1", 0) as server:
            monkeypatch.setattr(questions, "PORT", server.sockets[0].getsockname()[1])
            t = asyncio.create_task(serve_badge(r, radio))
            try:
                await asyncio.wait_for(sent.wait(), 2)
                await asyncio.sleep(.02)
                assert r.live and len(r.output.frames) == 1
            finally:
                t.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await t
            assert not r.peers and not r.live and not r.output.frames
    asyncio.run(run())
