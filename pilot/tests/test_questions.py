"""Local pilot, simulated radio. Never record or connect to a real badge."""
import asyncio
from contextlib import suppress
import hashlib
import secrets
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx
import pytest
import uvicorn

from edith_venue.security import mac_hex, unit_key
from pilot import questions as q
from pilot.link import listener
from pilot.wireless import Link, derived
from test_pilot import assignment_path, checked, clip, new_event, provision, rig, session


def test_early_poll_budget_is_shared_and_bounded(monkeypatch):
    from types import SimpleNamespace
    now = [0.0]
    monkeypatch.setattr(q, "time", SimpleNamespace(monotonic=lambda: now[0]))
    budget = q.PollBudget()
    for status in ("idle", "open", "saved", "queued", "recovering", "cancelled", "too quiet"):
        assert budget.delay(status) == 1
    assert sum(budget.delay("recording") == .5 for _ in range(500)) == 25
    now[0] = .999
    assert budget.delay("waiting") == 1
    now[0] = 1.0
    assert budget.delay("waiting") == .5
    assert sum(budget.delay("recording") == .5 for _ in range(500)) == 24


def test_probe_never_arms_or_downloads_a_recording():
    # Firmware generates a PCM ramp after the same header as a 20 s clip.
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(range(256)) * 2500)
    pattern = buf.getvalue()
    calls = []

    class Badge:
        status = b"IDLE"
        payload = pattern

        async def request(self, command, size=None):
            calls.append(command)
            if command == "POLL":
                return self.status
            assert command == "PROBE" and size == len(pattern)
            return self.payload

    badge = Badge()
    assert asyncio.run(q.probe(badge)) >= 0
    assert calls == ["POLL", "PROBE", "POLL"]
    badge.payload = pattern[:-1] + b"\x00"
    with pytest.raises(ValueError):
        asyncio.run(q.probe(badge))
    badge.status = b"CLIP"
    calls.clear()
    with pytest.raises(ValueError):
        asyncio.run(q.probe(badge))
    assert calls == ["POLL"]


def test_boundaries_and_room_selection(monkeypatch):
    sid = secrets.token_urlsafe(18)
    window = dict(id=sid, opens=10, deadline=70, finish=115)
    for now, expected in ((9, "POLL"), (10, f"OPEN {sid} 60000 45000"),
                          (69, f"OPEN {sid} 1000 45000"), (70, "POLL")):
        monkeypatch.setattr(q.time, "time", lambda: now)
        assert q.offer(window) == expected
    assert q.offer(None) == "POLL"
    for body in (b"OPEN", b"CLIP bad", b"READY", b"\x00", b"OPEN wrong 3"):
        with pytest.raises(ValueError):
            q.state(body)


def test_encrypted_radio_framing_and_freshness(monkeypatch):
    async def run():
        key = secrets.token_bytes(32)
        link = Link("ed33-" + "1"*24, secrets.token_hex(16), "10.1.0.9", 0)
        radio = q.Radio(link, secrets.token_hex(16), key)
        challenge = secrets.token_bytes(16)
        seen = []

        async def respond(reader, writer):
            try:
                writer.write(challenge)
                request = await reader.readexactly(q.FRAME + 28)
                assert radio.assignment.encode() not in request
                decrypt = AESGCM(derived(key, "voice-in", link.seed))
                command = decrypt.decrypt(request[:12], request[12:], challenge).rstrip(b"\0")
                assert command == (radio.assignment + " POLL").encode()
                if not seen:
                    encrypt = AESGCM(derived(key, "voice-out", link.seed))
                    seen.append(encrypt.encrypt(challenge[:12], b"IDLE", request))
                # The second call replays a valid response from a different request.
                writer.write(len(seen[0]).to_bytes(4, "big") + seen[0])
                await writer.drain()
            finally:
                writer.close()

        connect = asyncio.open_connection
        async with await asyncio.start_server(respond, "127.0.0.1", 0) as server:
            monkeypatch.setattr(asyncio, "open_connection", lambda *_: connect(*server.sockets[0].getsockname()))
            assert await radio.request("POLL") == b"IDLE"
            with pytest.raises(InvalidTag):
                await radio.request("POLL")

    asyncio.run(run())


@pytest.mark.parametrize("wifi_end,assignment_end", [(1200, 3000), (3000, 1200)])
def test_expired_restart_link_never_sends_a_command(monkeypatch, wifi_end, assignment_end):
    from types import SimpleNamespace
    now = [1199]
    monkeypatch.setattr(q, "time", SimpleNamespace(time=lambda: now[0]))
    link = Link("ed33-" + "1"*24, secrets.token_hex(16), "10.1.0.9", 0, wifi_end)
    radio = q.Radio(link, secrets.token_hex(16), secrets.token_bytes(32), assignment_end)
    calls = []

    class Connection:
        async def readexactly(self, size):
            now[0] = 1200
            return secrets.token_bytes(size)

        def close(self):
            calls.append("closed")

    async def connect(*_):
        calls.append("connected")
        return Connection(), Connection()

    monkeypatch.setattr(q.asyncio, "open_connection", connect)
    with pytest.raises(q.LinkExpired):
        asyncio.run(radio.request("POLL"))
    with pytest.raises(q.LinkExpired):
        asyncio.run(radio.request("POLL"))
    assert calls == ["connected", "closed"]


def test_selected_radio_only_and_active_voice_presence(rig, tmp_path, monkeypatch):
    client, admin, clock = rig
    clock[0] = time.time() - 1
    device = "ed33-" + "b"*24
    operator, badge = new_event(client, admin, "conference", device)
    session(client, "conference", operator)
    venue = next(route.app for route in client.app.routes if getattr(route, "path", "") == "/venue")
    master = venue.state.ctx.settings.master_secret
    key = unit_key(master, device)
    name = "edith-" + mac_hex(key, b"edith-node-v1")[:20]
    link = Link(device, secrets.token_hex(16), "10.0.0.2", 0)
    (tmp_path / (name + ".wifi")).write_text(link.encode(key))
    actions = []

    async def mock_radio(self, operation, size=None):
        assert self.assignment == badge["assignment_id"]
        cmd = operation() if callable(operation) else operation
        actions.append(cmd.split()[0])
        if cmd.startswith("OPEN "):
            return ("OPEN " + cmd.split()[1] + " 1").encode()
        return b"IDLE"

    monkeypatch.setattr(q.Radio, "request", mock_radio)

    async def run(url):
        async with httpx.AsyncClient(base_url=url, trust_env=False) as http:
            selected = await q.targets(http, operator["Authorization"].split()[1], "conference", tmp_path, master)
            assert len(selected) == 1
            for room in ("overflow", "main"):
                states = asyncio.Queue()
                task = asyncio.create_task(q.watch_badge(http, *selected[0], "conference", room,
                                                          asyncio.Semaphore(1), states.put_nowait))
                try:
                    assert await asyncio.wait_for(states.get(), 5) == ("idle" if room == "overflow" else "open")
                    frame = checked(client.get("/venue/v1/events/conference/fleet", headers=operator))
                    assert frame["badges"][0]["voice"] == "online"
                    assert actions[-1] == ("POLL" if room == "overflow" else "OPEN")
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    config = uvicorn.Config(client.app, lifespan="off", proxy_headers=False, access_log=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port:
        asyncio.run(run(f"http://127.0.0.1:{port}"))


@pytest.mark.parametrize("media", ["audio/wav", "audio/ogg"])
def test_permit_before_bytes_receipt_recovery_and_room_binding(rig, media):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "conference", "physical-badge")
    voice = provision(client, operator, badge)
    sid = session(client, "conference", operator)
    data = clip()
    if media == "audio/ogg":
        import av
        import io
        buffer = io.BytesIO()
        with av.open(buffer, "w", format="ogg") as output:
            stream = output.add_stream("libopus", rate=16000)
            stream.codec_context.layout = "mono"
            frame = av.AudioFrame(format="s16", layout="mono", samples=1600)
            frame.sample_rate = 16000
            frame.planes[0].update(data[44:])
            for packet in stream.encode(frame) + stream.encode(None):
                output.mux(packet)
        data = buffer.getvalue()
    qid = secrets.token_hex(16)
    sha = hashlib.sha256(data).hexdigest()
    window = dict(id=sid, opens=clock[0], deadline=clock[0]+60)
    match = q.CLIP.fullmatch(f"CLIP {sid} {qid} {sha} {len(data)} 1500")
    calls = []

    class Badge:
        async def request(self, cmd, length=None):
            calls.append(cmd.split()[0])
            if length:
                with client.app.state.voice_store.transaction() as db:
                    assert db.execute("SELECT count(*) FROM leases").fetchone()[0] == 1
                assert cmd == f"GET {sid} {qid}" and length == len(data)
                return data
            assert cmd == f"ACK {sid} {qid} {sha}"
            if len(calls) == 2:
                raise TimeoutError("Lost confirmation")
            return b"SAVED"

    async def check_type(request):
        if request.method == "PUT":
            assert request.headers["Content-Type"] == media

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://pilot",
                                     event_hooks={"request": [check_type]}) as http:
            slots = asyncio.Semaphore(1)

            async def collect(selected=window):
                return await q.collect(http, Badge(), voice, selected, match, slots)

            with pytest.raises(ValueError):
                await collect(dict(window, id="another-room"))
            async with slots:
                assert await collect() == "queued"
            assert not calls
            clock[0] += 62  # recording began before close, permit during grace
            with pytest.raises(TimeoutError):
                await collect()
            assert await collect() == "saved"
            assert calls == ["GET", "ACK", "ACK"]
            with client.app.state.voice_store.transaction() as db:
                rows = db.execute("SELECT audio FROM questions").fetchall()
                assert len(rows) == 1 and rows[0]["audio"] == data
            path = f"/voice/v1/sessions/{sid}/questions/{badge['assignment_id']}/{qid}/audio"
            original = client.get(path, headers=operator).raise_for_status()
            assert original.headers["content-type"] == media and original.content == data
            checked(client.post(assignment_path(badge)+"/revoke", headers=operator,
                                json={"operation_id":"revoke-demo", "reason":"Synthetic"}))
            with pytest.raises(httpx.HTTPStatusError):
                await collect()
            assert len(calls) == 3

    from unittest.mock import patch
    with patch.object(q, "time") as timer:
        timer.time.side_effect = lambda: clock[0]
        asyncio.run(run())


@pytest.mark.parametrize("error,delays", [
    (TimeoutError, [0.75, 0.75, 2]),
    (ConnectionRefusedError, [0.75, 2, 2]),
    (InvalidTag, [2, 2, 2]),
])
def test_bounded_reconnect_delays(monkeypatch, error, delays):
    from types import SimpleNamespace
    sleeps, states = [], []

    async def pause(seconds):
        sleeps.append(seconds)

    async def request(command):
        assert command == "POLL"
        if len(sleeps) == 3:
            raise q.LinkExpired()
        raise error()

    monkeypatch.setattr(q, "asyncio", SimpleNamespace(sleep=pause, IncompleteReadError=asyncio.IncompleteReadError))
    monkeypatch.setattr(q, "secrets", SimpleNamespace(randbelow=lambda n: n - 1))
    http = SimpleNamespace(base_url=SimpleNamespace(port=1234))
    asyncio.run(q.watch_badge(http, SimpleNamespace(request=request), {}, "event", "room", None, states.append))
    assert sleeps == delays
    assert states == ["unavailable"] * 3 + ["badge link expired"]


@pytest.mark.parametrize("rebooted,still_open", [(False, False), (True, False), (True, True)])
def test_desk_reconnects_and_collects_once(rig, monkeypatch, rebooted, still_open):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "conference", "offline-badge")
    voice = provision(client, operator, badge)
    sid = session(client, "conference", operator)
    wav = clip()
    digest = hashlib.sha256(wav).hexdigest()
    qid = secrets.token_hex(16)
    attempts = []

    class Badge:
        async def request(self, operation, length=None):
            command = operation() if callable(operation) else operation
            attempts.append(command.split()[0])
            if len(attempts) == 1:
                # Reconnect either during the window or during upload grace.
                clock[0] += 0 if still_open else 3
                raise TimeoutError()
            if rebooted and command == "POLL" and "RESUME" not in attempts:
                return f"PENDING {sid} {qid} {digest} {len(wav)} 4000".encode()
            if command.startswith("RESUME "):
                assert command == f"RESUME {sid} {qid} {21000 if still_open else 18000}"
                with client.app.state.voice_store.transaction() as db:
                    assert db.execute("SELECT count(*) FROM leases").fetchone()[0] == 0
                return f"READING {sid} {qid} {digest} {len(wav)} 4000".encode()
            if command == "POLL":
                return f"CLIP {sid} {qid} {digest} {len(wav)} 4000".encode()
            if command == f"GET {sid} {qid}":
                assert length == len(wav)
                return wav
            assert command == f"ACK {sid} {qid} {digest}"
            return b"SAVED"

    async def run(port):
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http:
            states = asyncio.Queue()
            task = asyncio.create_task(q.watch_badge(http, Badge(), voice, "conference", "main",
                                                       asyncio.Semaphore(1), states.put_nowait))
            try:
                assert await asyncio.wait_for(states.get(), 5) == "unavailable"
                if rebooted:
                    assert await asyncio.wait_for(states.get(), 8) == "recovering"
                assert await asyncio.wait_for(states.get(), 8) == "saved"
                assert attempts == ["POLL", "POLL"] + (["RESUME", "POLL"] if rebooted else []) + ["GET", "ACK"]
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    clock[0] += 59
    from types import SimpleNamespace
    monkeypatch.setattr(q, "time", SimpleNamespace(time=lambda: clock[0]))
    config = uvicorn.Config(client.app, lifespan="off", proxy_headers=False, access_log=False, log_level="error")
    with listener(config, "127.0.0.1", 0) as port:
        asyncio.run(run(port))


def test_reboot_reconciles_receipt_after_expiry_without_card_or_second_upload(rig):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "conference", "rebooted-badge")
    voice = provision(client, operator, badge)
    sid = session(client, "conference", operator)
    data, qid = clip(), secrets.token_hex(16)
    digest = hashlib.sha256(data).hexdigest()
    metadata = f"{sid} {qid} {digest} {len(data)} 5000"
    calls = []
    window = dict(id=sid, opens=clock[0], deadline=clock[0]+60, finish=clock[0]+80)

    class Badge:
        async def request(self, cmd, size=None):
            calls.append(cmd)
            if cmd == f"GET {sid} {qid}":
                assert size == len(data)
                return data
            if cmd == f"ACK {sid} {qid} {digest}":
                if len(calls) == 2:
                    raise TimeoutError("Power loss before ACK")
                return b"SAVED"
            assert cmd == f"EXPIRE {sid} {'c'*32}"
            return b"IDLE"

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://pilot") as http:
            radio = Badge()

            async def recover(details=metadata, selected=window, room="main", credentials=voice):
                return await q.recover(http, radio, credentials, room, selected,
                                       q.PENDING.fullmatch(f"PENDING {details}"))

            assert await recover(room="overflow") == "waiting for original room"
            assert await recover(selected=None) == "waiting for original room"
            assert await recover(selected=dict(window, id="new")) == "waiting for original room"
            with pytest.raises(httpx.HTTPStatusError):
                await recover(credentials={**voice, "X-Device": "wrong"})
            with pytest.raises(httpx.HTTPStatusError):
                await recover(metadata.replace(sid, "x"*24))
            with pytest.raises(ValueError):
                await recover(metadata.rsplit(" ", 1)[0] + " 60001")
            assert not calls
            with pytest.raises(TimeoutError):
                await q.collect(http, radio, voice, window, q.CLIP.fullmatch("CLIP "+metadata),
                                asyncio.Semaphore(1))
            clock[0] += 81
            with pytest.raises(ValueError):
                await recover(metadata.replace(digest, "e"*64), None)
            assert len(calls) == 2
            assert await recover(selected=None) == "saved"
            assert calls[-1] == calls[1]
            assert await recover(metadata.replace(qid, "c"*32), None) == "expired"
            assert len(calls) == 4
            with client.app.state.voice_store.transaction() as db:
                assert db.execute("SELECT count(*) FROM questions").fetchone()[0] == 1
            result = await http.get(f"/voice/v1/sessions/{sid}/recovery/{qid}", headers=voice)
            assert result.headers["cache-control"] == "no-store"
            assert result.json()["expired"] is True
            assert result.json()["receipt"]["sha256"] == digest
            assert q.state(f"MISSING {metadata}".encode()) == "check original card"

    from unittest.mock import patch
    with patch.object(q, "time") as timer:
        timer.time.side_effect = lambda: clock[0]
        asyncio.run(run())


def test_no_ack_for_mismatch_or_overload():
    sid = secrets.token_urlsafe(18)
    qid = secrets.token_hex(16)
    digest = "f"*64
    match = q.CLIP.fullmatch(f"CLIP {sid} {qid} {digest} 100 500")
    schedule = dict(id=sid, opens=1, deadline=60)
    calls = []

    class Badge:
        async def request(self, cmd, length):
            assert cmd.startswith("GET ")
            calls.append(cmd)
            return bytes(length)

    async def run():
        for status, grant in [(429, {}), (200, {"receipt": {"session":sid, "id":qid, "sha256":"0"*64}}),
                              (200, {"token":"test", "expires":time.time()+9})]:
            def admit(request):
                assert request.method == "POST"
                return httpx.Response(status, json=grant)

            async with httpx.AsyncClient(transport=httpx.MockTransport(admit), base_url="http://pilot") as http:
                attempt = q.collect(http, Badge(), {}, schedule, match, asyncio.Semaphore(1))
                if status == 429:
                    assert await attempt == "queued"
                else:
                    with pytest.raises(ValueError):
                        await attempt
        assert calls == [f"GET {sid} {qid}"]

    asyncio.run(run())
