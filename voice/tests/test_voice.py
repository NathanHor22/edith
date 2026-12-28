import asyncio
from contextlib import contextmanager
import hashlib
import io
import os
import struct
import time
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from edith_voice import VoiceStore, create_app
from edith_voice.worker import work_one

STAFF_TOKEN = "test-staff-token-for-synthetic-data"
STAFF = {"Authorization": f"Bearer {STAFF_TOKEN}"}
EVENT = "synthetic"


def device_token(i):
    return f"test-device-for-synthetic-data-{i}"


def badge(i):
    return {"Authorization": f"Bearer {device_token(i)}", "X-Device": f"badge-{i}"}


def clip(i=0, channels=1, frames=16000):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((channels, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(struct.pack("<h", i) * frames * channels)
    return stream.getvalue()


def upload_headers(i, sid, permit, data):
    return {**badge(i), "X-Session": sid, "X-Permit": permit,
            "X-SHA256": hashlib.sha256(data).hexdigest()}


def session(client, operation="round-1", room="main"):
    response = client.post(f"/v1/events/{EVENT}/sessions", headers=STAFF,
                           json={"room": room, "operation": operation})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def rig(tmp_path):
    clock = [1000.0]
    store = VoiceStore(tmp_path / "voice.sqlite", clock=lambda: clock[0])
    for i in range(3):
        store.register_device(EVENT, f"badge-{i}", device_token(i), 9999)
    return store, clock, TestClient(create_app(store, staff_token=STAFF_TOKEN))


def test_presence_includes_heartbeat_committed_while_waiting_for_lock(rig, monkeypatch):
    store, clock, client = rig
    transaction = store.transaction

    @contextmanager
    def after_heartbeat(*, write=False):
        # The request is already authenticated when the last heartbeat
        # finishes, advancing the clock before the reader gets its lock.
        with transaction(write=True) as db:
            clock[0] += 0.01
            db.execute("UPDATE devices SET seen=? WHERE device='badge-0'", (clock[0],))
            db.execute("UPDATE devices SET seen=? WHERE device='badge-1'", (clock[0] - 15,))
            db.execute("UPDATE devices SET expires=? WHERE device='badge-2'", (clock[0],))
        with transaction(write=write) as db:
            yield db

    monkeypatch.setattr(store, "transaction", after_heartbeat)
    result = client.get(f"/v1/events/{EVENT}/presence", headers=STAFF).raise_for_status()
    assert result.json() == {"badge-0": "online", "badge-1": "offline"}


def test_permits_validation_and_reconnect(rig):
    store, clock, client = rig
    state = session(client)
    assert state == session(client)
    sid = state["id"]
    assert state["deadline"] - state["opens"] == 60
    with client.websocket_connect(f"/v1/events/{EVENT}/control", headers=badge(0)) as ws:
        control = ws.receive_json()
        assert control["sessions"][0]["id"] == sid
        ws.send_json({"type": "heartbeat", "sleep_seconds": 60})
        assert ws.receive_json()["cursor"] == control["cursor"]
    with client.websocket_connect(f"/v1/events/{EVENT}/control?cursor={control['cursor']}",
                                  headers=badge(0)) as ws:
        assert ws.receive_json()["cursor"] == control["cursor"]

    path = f"/v1/sessions/{sid}/permits"
    permit = client.post(path, headers=badge(0), json={"question": "q1"}).json()
    assert client.post(path, headers=badge(0), json={"question": "q1"}).json() == permit
    data = clip(channels=2)
    assert client.put("/v1/questions/q1/audio", content=data,
                      headers=upload_headers(0, sid, permit["token"], data)).status_code == 422
    data = clip()
    assert client.put("/v1/questions/q1/audio", content=data,
                      headers=upload_headers(1, sid, permit["token"], data)).status_code == 409
    clock[0] += 13
    assert client.put("/v1/questions/q1/audio", content=data,
                      headers=upload_headers(0, sid, permit["token"], data)).status_code == 409
    clock[0] += 69
    assert client.post(path, headers=badge(0), json={"question": "q1"}).status_code == 410
    fresh = session(client, "second-round")
    clock[0] = fresh["deadline"]
    fresh_path = f"/v1/sessions/{fresh['id']}/permits"
    assert client.post(fresh_path, headers=badge(0), json={"question": "q2"}).status_code == 410
    assert client.post(fresh_path, headers=badge(0),
                       json={"question": "q2", "started_at": fresh["deadline"] - 1}).status_code == 200
    store.revoke_device(EVENT, "badge-0")
    assert client.post(path, headers=badge(0), json={"question": "q1"}).status_code == 401


def test_late_upload_grace_never_extends_recording(rig):
    _, clock, client = rig
    url = f"/v1/events/{EVENT}/sessions"
    args = {"room": "main", "operation": "crowd", "upload_grace_seconds": 45}
    opened = client.post(url, headers=STAFF, json=args).json()
    assert opened["deadline"] - opened["opens"] == 60
    assert opened["finish"] - opened["deadline"] == 45
    assert client.post(url, headers=STAFF, json=args).json() == opened
    assert client.post(url, headers=STAFF, json={**args, "upload_grace_seconds": 20}).status_code == 409
    assert client.post(url, headers=STAFF, json={**args, "upload_grace_seconds": 121}).status_code == 422
    path = f"/v1/sessions/{opened['id']}/permits"
    clock[0] = opened["deadline"] + 26
    assert client.post(path, headers=badge(0), json={"question": "q1"}).status_code == 410
    late = {"question": "q1", "started_at": opened["deadline"]}
    assert client.post(path, headers=badge(0), json=late).status_code == 422
    valid = {"question": "q1", "started_at": opened["deadline"] - 20}
    assert client.post(path, headers=badge(0), json=valid).status_code == 200
    clock[0] = opened["finish"]
    assert client.post(path, headers=badge(0), json=valid).status_code == 410


@pytest.mark.parametrize("full_opus", [
    False,
    pytest.param(True, id="limit-20s-opus", marks=pytest.mark.skipif(
        os.environ.get("EDITH_VOICE_FULL_BURST") != "1", reason="opt-in full 20s Opus burst")),
])
def test_500_badges_offline_restart_and_progressive_moderation(tmp_path, full_opus):
    async def run():
        clock = [1000.0]
        path = tmp_path / "burst.sqlite"
        store = VoiceStore(path, clock=lambda: clock[0])
        for i in range(500):
            store.register_device(EVENT, f"badge-{i}", device_token(i), 9999)
        app = create_app(store, staff_token=STAFF_TOKEN)
        with TestClient(app) as control:
            sid = session(control)["id"]
            backup_sid = session(control, "round-2", "overflow")["id"]
        permit_path = f"/v1/sessions/{sid}/permits"
        if full_opus:
            fixtures = [opus_clip(320000, pitch) for pitch in (40, 50, 60, 70)]
            assert all(46000 <= len(clip_bytes) <= 60000 for clip_bytes in fixtures)
            audio = {i: fixtures[i % 4] for i in range(500)}
        else:
            audio = {i: clip(i) for i in range(500)}
        expected = {data: f"Question {i}" for i, data in audio.items() if not full_opus or i < 4}
        receipts = {}
        start = time.perf_counter()
        max_active = 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as client:
            initial = await asyncio.gather(*[
                client.post(permit_path, headers=badge(i), json={"question": f"q-{i}"})
                for i in range(500)
            ])
            admitted = [i for i, response in enumerate(initial) if response.status_code == 200]
            assert len(admitted) == 25
            assert sum(response.status_code == 429 for response in initial) == 475
            assert (await client.post(f"/v1/sessions/{backup_sid}/permits", headers=badge(0),
                                      json={"question": "across-rooms"})).status_code == 429
            clock[0] += 13  # First group disconnects before it uploads.
            for base in range(0, 500, 25):
                group = range(base, base + 25)
                permits = await asyncio.gather(*[
                    client.post(permit_path, headers=badge(i), json={"question": f"q-{i}"})
                    for i in group
                ])
                assert all(result.status_code == 200 for result in permits)
                with store.transaction() as db:
                    active = db.execute("SELECT COUNT(*) FROM leases").fetchone()[0]
                    assert active == 25
                    max_active = max(max_active, active)
                barrier = asyncio.Event()
                arrivals = 0

                async def stream(data):
                    nonlocal arrivals
                    arrivals += 1
                    if arrivals == 25:
                        barrier.set()
                    await asyncio.wait_for(barrier.wait(), 5)
                    yield data

                uploaded = await asyncio.gather(*[
                    client.put(f"/v1/questions/q-{i}/audio", content=stream(audio[i]),
                               headers=upload_headers(i, sid, permit.json()["token"], audio[i]))
                    for i, permit in zip(group, permits)
                ])
                assert arrivals == 25
                for i, response in zip(group, uploaded):
                    assert response.status_code == 200, response.text
                    receipts[i] = response.json()
        upload_elapsed = time.perf_counter() - start

        # Start a fresh app using only the journal. The device retains pending IDs.
        clock[0] += 100
        store = VoiceStore(path, clock=lambda: clock[0])
        app = create_app(store, staff_token=STAFF_TOKEN)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as client:
            for i in (0, 31, 499):
                result = await client.post(permit_path, headers=badge(i), json={"question": f"q-{i}"})
                assert result.json()["receipt"] == receipts[i]
                replay = await client.put(f"/v1/questions/q-{i}/audio", content=audio[i],
                                          headers=upload_headers(i, sid, "", audio[i]))
                assert replay.json() == receipts[i]
            conflict = await client.put("/v1/questions/q-0/audio", content=audio[1],
                                        headers=upload_headers(0, sid, "", audio[1]))
            assert conflict.status_code == 409

            work_start = time.perf_counter()
            for shard in range(5):
                while work_one(store, expected.__getitem__, shard):
                    pass
            process_elapsed = time.perf_counter() - work_start
            moderation = await client.get(f"/v1/events/{EVENT}/moderation", headers=STAFF)
            rows = moderation.json()
            assert len(rows) == len(receipts) == 500
            assert {row["transcript"] for row in rows} == set(expected.values())
            assert {item["shard"] for item in receipts.values()} == set(range(5))
            for i in (0, 1):
                payload = {"operation": f"review-{i}", "device": f"badge-{i}",
                           "decision": "approve", "group": "topic"}
                for _ in range(2):
                    reviewed = await client.post(f"/v1/sessions/{sid}/questions/q-{i}/review",
                                                 headers=STAFF, json=payload)
                    assert reviewed.json() == {"accepted": True}
                dashboard = await client.get(f"/v1/sessions/{sid}/dashboard", headers=STAFF)
                assert dashboard.json() == {"groups": [{"text": "Question 0", "count": i + 1}]}
            assert (await client.get(f"/v1/events/{EVENT}/moderation", headers=badge(0))).status_code == 401
        case = "20s Ogg Opus" if full_opus else "1s WAV"
        print(f"500 synthetic {case} clips ({sum(map(len, audio.values())):,} bytes), "
              f"peak {max_active} active uploads, initial 475 deferred, "
              f"ASGI ingest {upload_elapsed:.2f}s, stub transcription {process_elapsed:.2f}s")

    asyncio.run(run())


def opus_clip(samples, period=40):
    av = pytest.importorskip("av")
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="ogg") as output:
        stream = output.add_stream("libopus", rate=16000)
        stream.codec_context.layout = "mono"
        stream.codec_context.bit_rate = 20000
        stream.codec_context.options = {"vbr": "off"}
        frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
        frame.sample_rate = 16000
        cycle = struct.pack(f"<{period}h", *(5000 if i < period // 2 else -5000
                                            for i in range(period)))
        frame.planes[0].update((cycle * (samples // period + 1))[:samples * 2])
        for packet in stream.encode(frame):
            output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    return buffer.getvalue()


def test_optional_ogg_real_decoder():
    from edith_voice.api import validate_wav
    from edith_voice.opus import validate_opus

    validate_wav(clip(frames=320000))
    with pytest.raises(ValueError, match="size"):
        validate_wav(clip(frames=320001))
    data = opus_clip(320000)
    validate_opus(data)
    with pytest.raises(ValueError, match="exceeds 20 seconds"):
        validate_opus(opus_clip(320001))
    with pytest.raises(ValueError, match="checksum"):
        validate_opus(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(ValueError):
        validate_opus(data[:-1])


def test_expired_work_claim_and_audio_retention(rig):
    store, clock, client = rig
    sid = session(client)["id"]
    data = clip()
    permit = client.post(f"/v1/sessions/{sid}/permits", headers=badge(0),
                         json={"question": "q"}).json()
    put_headers = upload_headers(0, sid, permit["token"], data)
    response = client.put("/v1/questions/q/audio", headers=put_headers, content=data)
    assert response.status_code == 200, response.text
    shard = response.json()["shard"]
    with store.transaction(write=True) as db:
        db.execute("""UPDATE questions SET state='working',work_token='dead-worker',
                      work_until=?,attempts=1""", (clock[0] + 15,))
    assert not work_one(store, lambda audio: "Recovered question", shard)
    clock[0] += 16
    assert work_one(store, lambda audio: "Recovered question", shard)
    moderation = client.get(f"/v1/events/{EVENT}/moderation", headers=STAFF)
    assert moderation.json()[0]["transcript"] == "Recovered question"
    clock[0] += 30
    store.purge(audio_ttl=20, record_ttl=300)
    assert client.get(f"/v1/sessions/{sid}/questions/badge-0/q/audio",
                      headers=STAFF).status_code == 404
    assert client.put("/v1/questions/q/audio", headers=put_headers, content=data).json() == response.json()


@pytest.mark.parametrize("use_opus", [False, True], ids=["wav", "opus"])
def test_hosted_transcription_formats_and_event_opt_in(tmp_path, use_opus):
    from types import SimpleNamespace
    from edith_voice.hosted import HostedTranscriber

    calls = []

    def fake_create(*, model, file):
        assert model == "test-model"
        name, data, media_type = file
        assert name == "question.wav"
        assert media_type == "audio/wav"
        with wave.open(io.BytesIO(data)) as wav:
            assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (1, 16000, 2)
            assert 0 < wav.getnframes() <= 320000
        calls.append(data)
        return SimpleNamespace(text="Hosted interpretation")

    fake_client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=fake_create)))
    with pytest.raises(ValueError, match="opt-in"):
        HostedTranscriber(client=fake_client, opted_in_events=[])
    hosted = HostedTranscriber(client=fake_client, opted_in_events=[EVENT], model="test-model")
    with pytest.raises(PermissionError):
        hosted("private", clip())
    assert calls == []

    store = VoiceStore(tmp_path / "hosted.sqlite", clock=lambda: 1000)
    app = create_app(store, staff_token=STAFF_TOKEN)
    with TestClient(app) as client:
        for event in (EVENT, "private"):
            store.register_device(event, "badge-0", device_token(0), 9999)
            sid = client.post(f"/v1/events/{event}/sessions", headers=STAFF,
                              json={"room": "main", "operation": "open"}).json()["id"]
            data = opus_clip(16000) if use_opus else clip()
            permit = client.post(f"/v1/sessions/{sid}/permits", headers=badge(0),
                                 json={"question": "question"}).json()["token"]
            result = client.put("/v1/questions/question/audio",
                                headers=upload_headers(0, sid, permit, data), content=data)
            assert result.status_code == 200, result.text
        for shard in range(5):
            while work_one(store, lambda audio: "Local interpretation", shard, hosted=hosted):
                pass
        assert len(calls) == 1
        if not use_opus:
            assert calls[0] == clip()
        assert calls[0].startswith(b"RIFF")
        for event, expected in [(EVENT, "Hosted interpretation"), ("private", "Local interpretation")]:
            rows = client.get(f"/v1/events/{event}/moderation", headers=STAFF).json()
            assert {row["transcript"] for row in rows} == {expected}


@pytest.mark.parametrize("use_opus", [False, True], ids=["wav", "opus"])
@pytest.mark.parametrize("local_result", ["success", "error", "empty"])
def test_whisper_first_and_agora_event_isolation(rig, monkeypatch, use_opus, local_result):
    from edith_voice import agora

    store, _, client = rig
    data = opus_clip(320000) if use_opus else clip(frames=320000)
    online_calls = []
    offline_calls = []

    def online(config, audio):
        online_calls.append(audio)
        assert 639900 <= len(agora._pcm(audio)) <= 640000
        return "Online question"

    def local(audio):
        offline_calls.append(audio)
        if len(offline_calls) == 1:
            if local_result == "error":
                raise RuntimeError("local decoding failed")
            if local_result == "empty":
                return "   "
        return "Local question"

    monkeypatch.setattr(agora.AgoraConfig, "from_env", lambda: object())
    monkeypatch.setattr(agora, "recognize", online)
    provider = agora.AgoraTranscriber([EVENT], local)
    with pytest.raises(PermissionError):
        provider("private", data)
    for event in (EVENT, "private"):
        store.register_device(event, "badge-0", device_token(0), 9999)
        sid = client.post(f"/v1/events/{event}/sessions", headers=STAFF,
                          json={"room": "main", "operation": "open"}).json()["id"]
        token = client.post(f"/v1/sessions/{sid}/permits", headers=badge(0),
                            json={"question": "q"}).json()["token"]
        headers = upload_headers(0, sid, token, data)
        receipt = client.put("/v1/questions/q/audio", headers=headers, content=data).json()
        assert work_one(store, local, receipt["shard"], hosted=provider)
        assert client.put("/v1/questions/q/audio", headers=headers, content=data).json() == receipt
        assert not work_one(store, local, receipt["shard"], hosted=provider)
        rows = client.get(f"/v1/events/{event}/moderation", headers=STAFF).json()
        assert len(rows) == 1
        used_agora = local_result != "success" and event == EVENT
        assert rows[0]["transcript"] == ("Online question" if used_agora else "Local question")
    assert online_calls == ([] if local_result == "success" else [data])
    assert offline_calls == [data, data]


def test_semantic_suggestions_require_review_and_preserve_event_boundaries(tmp_path):
    from fastapi import WebSocketDisconnect

    other_token = "test-other-event-staff-bearer-secret"
    other_badge_token = "test-other-event-badge-bearer-secret"
    other_staff = {"Authorization": f"Bearer {other_token}"}
    other_badge = {"Authorization": f"Bearer {other_badge_token}", "X-Device": "badge-0"}
    by_sample = {0: "How can we extend the battery life?",
                 1: "How do we improve battery runtime?",
                 2: "Where should we place the wireless router?"}
    vectors = {by_sample[0]: (1, 0), by_sample[1]: (0.98, 0.07), by_sample[2]: (0, 1)}
    store = VoiceStore(tmp_path / "scoped.sqlite", clock=lambda: 1000)
    store.register_device(EVENT, "badge-0", device_token(0), 9999)
    store.register_device("other", "badge-0", other_badge_token, 9999)
    app = create_app(store, staff_token={EVENT: STAFF_TOKEN, "other": other_token},
                     embed=vectors.__getitem__)
    with TestClient(app) as client:
        sid = session(client)["id"]
        other = client.post("/v1/events/other/sessions", headers=other_staff,
                            json={"room": "main", "operation": "other-open"}).json()["id"]
        path = f"/v1/sessions/{sid}"
        assert client.post(f"{path}/permits", headers=other_badge,
                           json={"question": "q1"}).status_code == 401
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
                f"/v1/events/{EVENT}/control", headers=other_badge):
            pass
        for i in by_sample:
            data = clip(i)
            permit = client.post(f"{path}/permits", headers=badge(0),
                                 json={"question": f"q{i}"}).json()["token"]
            assert client.put(f"/v1/questions/q{i}/audio", content=data,
                              headers=upload_headers(0, sid, permit, data)).status_code == 200

        for shard in range(5):
            while work_one(store, lambda audio: by_sample[struct.unpack_from("<h", audio, 44)[0]],
                           shard):
                pass
        first = {"operation": "approve-zero", "device": "badge-0", "decision": "approve"}
        assert client.post(f"{path}/questions/q0/review", headers=other_staff, json=first).status_code == 401
        assert client.post(f"{path}/questions/q0/review", headers=STAFF, json=first).status_code == 200

        for endpoint in (f"/v1/events/{EVENT}/moderation", f"/v1/events/{EVENT}/presence",
                         f"{path}/dashboard", f"{path}/questions/badge-0/q0/audio",
                         f"{path}/questions/badge-0/q1/suggestion"):
            assert client.get(endpoint, headers=other_staff).status_code == 401
        assert client.get(f"/v1/sessions/{other}/dashboard", headers=other_staff).json() == {"groups": []}
        assert client.get("/v1/events/other/moderation", headers=other_staff).json() == []

        proposal = client.get(f"{path}/questions/badge-0/q1/suggestion", headers=STAFF).json()["suggestion"]
        assert proposal["representative"] == by_sample[0]
        assert 0.98 < proposal["similarity"] <= 1
        unrelated = client.get(f"{path}/questions/badge-0/q2/suggestion", headers=STAFF)
        assert unrelated.json() == {"suggestion": None}
        assert client.get(f"{path}/dashboard", headers=STAFF).json()["groups"][0]["count"] == 1

        second = {**first, "operation": "approve-one", "group": proposal["group"],
                  "representative": proposal["representative"]}
        assert client.post(f"{path}/questions/q1/review", headers=STAFF, json=second).status_code == 200
        groups = client.get(f"{path}/dashboard", headers=STAFF).json()["groups"]
        assert groups == [{"text": by_sample[0], "count": 2}]
        rows = client.get(f"/v1/events/{EVENT}/moderation", headers=STAFF).json()
        assert {row["transcript"] for row in rows} == set(by_sample.values())
        for i in by_sample:
            assert client.get(f"{path}/questions/badge-0/q{i}/audio", headers=STAFF).content == clip(i)


def test_staff_callback_replaces_fallback_and_checks_route_event(tmp_path):
    store = VoiceStore(tmp_path / "callback.sqlite", clock=lambda: 1000)
    calls = []

    def authorize(event, token):
        calls.append((event, token))
        return event == EVENT and token == "venue-issued-token"

    venue_headers = {"Authorization": "Bearer venue-issued-token"}
    with TestClient(create_app(store, staff_token=STAFF_TOKEN, staff_authorize=authorize)) as client:
        response = client.post(f"/v1/events/{EVENT}/sessions", headers=venue_headers,
                               json={"room": "main", "operation": "open"})
        assert response.status_code == 200
        sid = response.json()["id"]
        assert client.get(f"/v1/sessions/{sid}/dashboard", headers=venue_headers).status_code == 200
        assert client.get(f"/v1/sessions/{sid}/dashboard", headers=STAFF).status_code == 401
        assert client.get("/v1/events/unrelated/presence", headers=venue_headers).status_code == 401
        assert client.get(f"/v1/events/{EVENT}/presence").status_code == 401
    assert calls == [(EVENT, "venue-issued-token"), (EVENT, "venue-issued-token"),
                     (EVENT, STAFF_TOKEN), ("unrelated", "venue-issued-token")]
    assert create_app(store, staff_authorize=authorize)
