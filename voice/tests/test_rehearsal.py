"""The practice room must never read or write the real event."""
import io
import time
import wave
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from edith_voice import VoiceStore, create_app, rehearsal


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


def test_demo_shares_real_grouping_and_review_and_is_disposable(monkeypatch, tmp_path):
    real = tmp_path / "private.sqlite"
    monkeypatch.setenv("EDITH_VOICE_DB", str(real))
    monkeypatch.setenv("EDITH_VOICE_STAFF_TOKEN", "venue" * 8)
    with TestClient(rehearsal.app()) as client:
        assert client.get("/").url.path == "/rehearsal"
        response = client.post("/practice", json={"replay": False})
        assert response.headers["cache-control"] == "no-store"
        room = response.json()
        path = "/v1/sessions/" + room["id"]
        assert not room["audio"] and not room["inference"]
        assert client.get(path + "/dashboard", headers=auth("venue" * 8)).status_code == 401
        assert client.get(path + "/dashboard", headers=auth(room["screen"])).status_code == 401
        staff = auth(room["staff"])
        groups = client.get(path + "/dashboard", headers=staff).json()["groups"]
        assert [(g["text"], g["count"]) for g in groups] == [(rehearsal.BATTERY, 3), (rehearsal.WIFI, 2)]
        assert client.get(path + "/questions/badge-3/q3/suggestion", headers=staff).json()["suggestion"] is None
        result = client.post(path + "/questions/q6/review", headers=staff,
                             json={"operation": "one", "device": "badge-6", "decision": "approve"})
        assert result.is_success
        assert len(client.get(path + "/dashboard", headers=staff).json()["groups"]) == 3
        new = client.post("/practice", json={"replay": True}).json()
        assert new["id"] != room["id"]
        assert client.get("/v1/sessions/" + new["id"] + "/dashboard", headers=staff).json() == {"groups": []}
    assert not real.exists()


def test_local_replay_uses_seven_clips_and_keeps_results_private(tmp_path, monkeypatch):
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
        assert room["inference"] and room["audio"]
        staff = auth(room["staff"])
        path = "/v1/sessions/" + room["id"]
        until = time.monotonic() + 3
        while True:
            queue = client.get("/v1/events/sample/moderation", headers=staff).json()
            if all(q["state"] == "review" for q in queue):
                break
            assert time.monotonic() < until
            time.sleep(.02)
        assert calls == [audio.getvalue()] * 7
        assert [q["transcript"] for q in queue] == [f"Draft {i}" for i in range(1, 8)]
        assert client.get(path + "/dashboard", headers=staff).json() == {"groups": []}
        assert client.get(path + "/questions/badge-1/q1/audio", headers=staff).content == audio.getvalue()
