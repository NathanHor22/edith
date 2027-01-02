"""Real local TCP sockets, synthetic badge identities and audio. No Wi-Fi assumptions."""
import asyncio
from collections import Counter
import os
import secrets
from types import SimpleNamespace

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest

from pilot import questions, wireless
from pilot.discovery import Discovery
from pilot.stage import Room, serve_badge
from test_stage import Output, packet


@pytest.mark.parametrize("size", [6, 30, 50, pytest.param(500, marks=pytest.mark.skipif(
    os.getenv("EDITH_LOOPBACK_500") != "1", reason="requires 1,000 local TCP sockets"))])
def test_from_break_to_live_to_board(size, monkeypatch):
    async def exercise():
        # A shared throwaway enrolment key lets the single test listener accept
        # any fixture. StageLink still issues independent keys on every socket.
        key = secrets.token_bytes(32)
        link = SimpleNamespace(address="127.0.0.1", expires=0, seed=secrets.token_hex(16))
        identities = [f"{n:032x}" for n in range(size)]
        radios = [questions.Radio(link, uid, key) for uid in identities]
        now = [1.]
        room = Room(Output(), lambda _: "Where is the demo?", clock=lambda: now[0])
        room.names = {uid: f"Guest {i}" for i, uid in enumerate(identities)}
        room.worker = asyncio.Semaphore(8)
        scout = room.discovery = Discovery(room, None)
        writers, tasks, clients, errors, events = {}, {}, set(), [], Counter()

        async def badge(reader, writer):
            clients.add(asyncio.current_task())
            try:
                challenge = secrets.token_bytes(16)
                writer.write(challenge)
                msg = await reader.readexactly(220)
                def cipher(label):
                    return AESGCM(wireless.derived(key, label, link.seed))
                start = cipher("voice-in").decrypt(msg[:12], msg[12:], challenge).rstrip(b"\0").decode()
                uid, command, up, down = start.split()
                assert command == "STAGE" and uid in room.names
                writer.write((21).to_bytes(4, "big") + cipher("voice-out").encrypt(challenge[:12], b"READY", msg))
                tx, rx = AESGCM(bytes.fromhex(up)), AESGCM(bytes.fromhex(down))
                outbound = inbound = 0

                def send(body):
                    nonlocal outbound
                    header = len(body).to_bytes(2, "big")
                    writer.write(header + tx.encrypt(outbound.to_bytes(12, "big"), body, header))
                    outbound += 1

                writers[uid] = send
                while True:
                    header = await reader.readexactly(2)
                    data = await reader.readexactly(int.from_bytes(header, "big")+16)
                    reply = rx.decrypt(inbound.to_bytes(12, "big"), data, header)
                    inbound += 1
                    if reply == b"PING":
                        send(b"PING")
                    elif reply == b"LIVEONLY":
                        for _ in range(3):
                            send(b"JOIN 1")
                    elif reply == b"GRANT 1":
                        send(packet())
                    elif reply == b"BOARDONLY":
                        send(b"BOARD 2")
                        for _ in range(10):
                            send(packet(b"B", 2))
                        send(b"POST 2")
                    events[reply.split()[0]] += 1
                    await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            except Exception as exc:
                errors.append(exc)
            finally:
                writer.close()
                clients.discard(asyncio.current_task())

        async def until(predicate):
            async with asyncio.timeout(15):
                while not predicate():
                    if errors:
                        raise errors[0]
                    for task in tasks.values():
                        if task.done():
                            task.result()
                            raise AssertionError("Unexpected stage disconnect")
                    await asyncio.sleep(.005)

        async with await asyncio.start_server(badge, "127.0.0.1", 0, backlog=512) as server:
            monkeypatch.setattr(questions, "PORT", server.sockets[0].getsockname()[1])
            try:
                for i in range(0, size, 40):
                    for radio in radios[i:i+40]:
                        tasks[radio.assignment] = asyncio.create_task(serve_badge(room, radio))
                    await until(lambda: len(room.peers) == len(tasks))
                for _ in range(7):
                    scout.sync(set(identities))
                    for i, user in enumerate(identities):
                        writers[user](b"NEAR"+scout.tokens[user]+scout.tokens[identities[i ^ 1]])
                    await until(lambda: len(scout.observed) == size and
                                all(at == now[0] for _, at in scout.observed.values()))
                    now[0] += 5
                assert len(scout.pending) == size // 2
                assert room.control("open_live", room.revision)
                await until(lambda: len(room.waiting) == size-1 and len(room.output.frames) == 1)
                await until(lambda: events[b"REST"] == size)
                assert events[b"GRANT"] == 1 and not scout.tokens
                lost = room.live[0]
                dropped = tasks.pop(lost)
                dropped.cancel()
                await asyncio.gather(dropped, return_exceptions=True)
                assert not room.live and not room.output.frames and lost not in room.peers
                assert room.control("close", 0)
                tasks[lost] = asyncio.create_task(serve_badge(room, radios[int(lost, 16)]))
                await until(lambda: len(room.peers) == size)
                assert room.control("open_board", room.revision)
                await until(lambda: events[b"POSTED"] == size)
                card, = room.snapshot()["cards"]
                assert card["count"] == size and set(card["names"]) == set(room.names.values())
                assert not room.output.frames and not room.live and not room.waiting
                assert not errors
            finally:
                room.control("close", 0)
                for task in tasks.values():
                    task.cancel()
                await asyncio.gather(*tasks.values(), return_exceptions=True)
                await asyncio.gather(*clients, return_exceptions=True)
        assert not room.peers and not room.cards
    asyncio.run(exercise())
