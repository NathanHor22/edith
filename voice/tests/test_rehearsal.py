"""The practice room must never read or write the real event."""
import io
import time
import wave
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from edith_voice import VoiceStore, create_app, rehearsal
from edith_voice.live import snapshot


@pytest.fixture(autouse=True)
def no_personal_files(monkeypatch):
    monkeypatch.delenv("EDITH_REHEARSAL_CLIPS", raising=False)
    monkeypatch.delenv("EDITH_REHEARSAL_MODEL", raising=False)


def auth(key):
    return {"Authorization": "Bearer " + key}


def test_live_server_has_no_rehearsal_or_practice_tokens():
    with closing(VoiceStore(":memory:")) as store, TestClient(
        create_app(store, staff_token="venue" * 8)
    ) as client:
        assert client.get("/rehearsal").status_code == 404
        assert client.post("/practice", json={"replay": False}).status_code == 404


@pytest.fixture
def readings(monkeypatch):
    store = VoiceStore(":memory:")
    monkeypatch.setattr(rehearsal, "VoiceStore", lambda path: store)

    def current(room):
        with store.transaction() as db:
            return snapshot(db, room["id"], False, instant=True)

    return current


def test_demo_groups_all_seven_and_gives_out_only_screen_access(monkeypatch, tmp_path, readings):
    real = tmp_path / "private.sqlite"
    monkeypatch.setenv("EDITH_VOICE_DB", str(real))
    monkeypatch.setenv("EDITH_VOICE_STAFF_TOKEN", "venue" * 8)
    with TestClient(rehearsal.app()) as client:
        assert client.get("/").url.path == "/rehearsal"
        response = client.post("/practice", json={"replay": False})
        assert response.headers["cache-control"] == "no-store"
        room = response.json()
        path = "/v1/sessions/" + room["id"]
        assert set(room) == {"screen", "id", "inference"}
        assert not room["inference"]
        assert client.get(path + "/dashboard", headers=auth("venue" * 8)).status_code == 401
        assert client.get(path + "/dashboard", headers=auth(room["screen"])).status_code == 401
        assert client.get(path + "/questions/badge-1/q1/audio", headers=auth(room["screen"])).status_code == 401
        assert readings(room)["groups"] == [
            {"text": rehearsal.BATTERY, "count": 4},
            {"text": "Where are the recordings stored?", "count": 1},
            {"text": rehearsal.WIFI, "count": 2},
        ]
        new = client.post("/practice", json={"replay": True}).json()
        assert new["id"] != room["id"]
        assert readings(new)["groups"] == []
        assert readings(room)["published"] == 7
    assert not real.exists()


def test_local_replay_shows_each_result_without_approval(tmp_path, monkeypatch, readings):
    import edith_voice.worker as worker

    audio = io.BytesIO()
    with wave.open(audio, "wb") as mic:
        mic.setparams((1, 2, 16000, 0, "NONE", ""))
        mic.writeframes(bytes(32000))
    for i in range(1, 8):
        (tmp_path / f"badge-{i}.wav").write_bytes(audio.getvalue())
    calls = []

    def transcribe(clip):
        calls.append(clip)
        return f"Draft {len(calls)}"

    monkeypatch.setattr(worker, "LocalWhisper", lambda model, device: transcribe)
    monkeypatch.setenv("EDITH_REHEARSAL_CLIPS", str(tmp_path))
    monkeypatch.setenv("EDITH_REHEARSAL_MODEL", "fake-local-model")
    with TestClient(rehearsal.app()) as client:
        room = client.post("/practice", json={"replay": True}).json()
        assert room["inference"]
        until = time.monotonic() + 3
        while readings(room)["transcribing"]:
            assert time.monotonic() < until
            time.sleep(.02)
        assert calls == [audio.getvalue()] * 7
        assert readings(room)["groups"] == [
            {"text": f"Draft {i}", "count": 1} for i in range(7, 0, -1)]
