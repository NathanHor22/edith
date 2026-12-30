"""Local tests. No credentials or live network required."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event, Lock, Thread

import pytest

from edith_voice import VoiceStore, dispatch
from edith_voice.batching import BatchDecoder
from edith_voice.store import SHARDS, shard_for
from edith_voice.worker import run_pool, work_one


def test_standalone_server_works_without_redis(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from edith_voice.server import app

    monkeypatch.delenv("EDITH_REDIS_URL", raising=False)
    monkeypatch.setenv("EDITH_VOICE_STAFF_TOKEN", "s" * 32)
    monkeypatch.setenv("EDITH_VOICE_DB", str(tmp_path / "local.db"))
    with TestClient(app()) as client:
        response = client.post("/v1/events/demo/sessions", json={"room": "hall", "operation": "one"},
                               headers={"Authorization": "Bearer " + "s" * 32})
        assert response.status_code == 200
        assert response.json()["room"] == "hall"


def seed(store, count=1):
    with store.transaction(write=True) as db:
        db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('session','private','main',1,61,81,'open')")
        for i in range(count):
            badge = f"device-{i}"
            db.execute("""INSERT INTO questions (session,device,id,digest,audio,received,shard)
                          VALUES ('session',?,'same','digest',?,?,?)""",
                       (badge, f"clip-{i}".encode(), i, shard_for("private", "session", badge, "same")))


def test_idle_worker_does_not_need_the_venue_writer_lock(tmp_path):
    path = tmp_path / "idle.db"
    with closing(VoiceStore(path)) as store, closing(VoiceStore(path)) as worker:
        with worker.transaction() as db:
            db.execute("PRAGMA busy_timeout = 10")
        with store.transaction(write=True):
            assert not work_one(worker, lambda _: pytest.fail("no job expected"))


def test_one_idle_reader_wakes_and_drains_without_redis(tmp_path, monkeypatch):
    from edith_voice import worker

    with closing(VoiceStore(tmp_path / "idle.db")) as store:
        stop, wake = Event(), Event()
        polls = []
        claim = worker._claim

        def check(*args):
            polls.append(1)
            assert len(polls) <= 3
            return claim(*args)

        def on_idle(timeout):
            assert timeout == 0.05
            if len(polls) == 1:
                seed(store)
            else:
                assert stop.wait(3)

        def decode(audio):
            stop.set()
            return audio.decode()

        monkeypatch.setattr(worker, "_claim", check)
        monkeypatch.setattr(wake, "wait", on_idle)
        run_pool(store, decode, workers=30, stop=stop, wake=wake)
        assert 2 <= len(polls) <= 3
        with store.transaction() as db:
            assert db.execute("SELECT state FROM questions").fetchone()[0] == "review"


def test_pool_only_claims_free_slots_and_finishes_inflight_on_stop(tmp_path):
    with closing(VoiceStore(tmp_path / "pool.db")) as store:
        seed(store, 5)
        stop, full, release = Event(), Event(), Event()
        calls, lock = [], Lock()

        def decode(audio):
            with lock:
                calls.append(audio)
                if len(calls) == 2:
                    full.set()
            assert release.wait(5)
            return audio.decode()

        with ThreadPoolExecutor(1) as executor:
            pool = executor.submit(run_pool, store, decode, workers=2, stop=stop)
            try:
                assert full.wait(3)
                with store.transaction() as db:
                    attempts = db.execute("SELECT attempts FROM questions ORDER BY received")
                    assert [r[0] for r in attempts] == [1, 1, 0, 0, 0]
            finally:
                stop.set()
                release.set()
            pool.result(timeout=3)
        assert sorted(calls) == [b"clip-0", b"clip-1"]
        with store.transaction() as db:
            assert dict(db.execute("SELECT state,count(*) FROM questions GROUP BY state")) == {"review": 2, "queued": 3}


def test_pool_handles_same_question_ids_without_duplicate_work(tmp_path):
    with closing(VoiceStore(tmp_path / "local.db")) as store:
        seed(store, 500)
        shards = dispatch.pending(store)
        assert set(shards) == set(range(SHARDS))
        assert all(60 < len(refs) < 140 for refs in shards.values())
        assert len({ref for refs in shards.values() for ref in refs}) == 500
        assert "device" not in str(shards) and "session" not in str(shards)
        stop = Event()
        lock = Lock()
        calls = Counter()

        def decode(audio):
            with lock:
                calls[audio] += 1
                if len(calls) == 500:
                    stop.set()
            return audio.decode()

        pool = Thread(target=run_pool, args=(store, decode), kwargs={"stop": stop, "workers": 5})
        pool.start()
        pool.join(60)
        stop.set()
        pool.join(5)
        assert not pool.is_alive()
        assert len(calls) == 500 and set(calls.values()) == {1}
        with store.transaction() as db:
            rows = db.execute("SELECT device,state,transcript,attempts FROM questions").fetchall()
        assert all((state, text, attempts) == ("review", device.replace("device", "clip"), 1)
                   for device, state, text, attempts in rows)


def test_double_failure_and_private_events_never_publish_blank_text(tmp_path, monkeypatch):
    from edith_voice import agora

    def fail(*_):
        raise agora.AgoraError("offline")

    monkeypatch.setattr(agora.AgoraConfig, "from_env", fail)
    with closing(VoiceStore(tmp_path / "local.db")) as store:
        seed(store)
        for events in (["another"], ["private"], ["private"]):
            provider = agora.AgoraTranscriber(events, lambda _: "  ")
            assert work_one(store, lambda _: "", hosted=provider)
        with store.transaction() as db:
            row = db.execute("SELECT attempts,state,transcript FROM questions").fetchone()
        assert tuple(row) == (3, "failed", None)
        assert not work_one(store, lambda _: "late")


def test_local_success_requires_no_agora_configuration(tmp_path, monkeypatch):
    from edith_voice import agora
    monkeypatch.setattr(agora.AgoraConfig, "from_env", lambda: pytest.fail("unexpected cloud access"))
    provider = agora.AgoraTranscriber(["private"], lambda _: "Local")
    assert provider("private", b"sample") == "Local"
    assert provider.last_provider == "Local Whisper"


def test_agora_limits_parallel_browsers_and_releases_failed_slots(monkeypatch):
    from edith_voice import agora

    ready = Event()
    release = Event()
    lock = Lock()
    active = peak = 0

    def recognize(config, audio):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
            if active == 2:
                ready.set()
        try:
            assert release.wait(3)
            if not audio:
                raise agora.AgoraError("offline")
            return "cloud"
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(agora.AgoraConfig, "from_env", lambda: None)
    monkeypatch.setattr(agora, "recognize", recognize)
    provider = agora.AgoraTranscriber(["demo"], lambda _: "")
    with ThreadPoolExecutor(6) as pool:
        tasks = [pool.submit(provider, "demo", b"" if i < 2 else b"x") for i in range(6)]
        assert ready.wait(3)
        release.set()
        for task in tasks[:2]:
            with pytest.raises(agora.AgoraError, match="offline"):
                task.result(timeout=3)
        assert [task.result(timeout=3) for task in tasks[2:]] == ["cloud"] * 4
        assert peak == 2


def test_expired_claim_cannot_overwrite_replacement(tmp_path):
    now = [1]
    with closing(VoiceStore(tmp_path / "local.db", clock=lambda: now[0])) as store:
        seed(store)
        def slow(_):
            now[0] = 182
            assert work_one(store, lambda _: "new")
            return "stale"

        assert work_one(store, slow)
        with store.transaction() as db:
            assert db.execute("SELECT transcript FROM questions").fetchone()[0] == "new"


def test_batch_results_have_exactly_one_matching_owner():
    sizes = []

    def decode(values):
        sizes.append(len(values))
        return [f"answer {value}" for value in values]

    with closing(BatchDecoder(decode, 8, wait=0.05)) as decoder, ThreadPoolExecutor(12) as pool:
        assert list(pool.map(decoder, range(101))) == [f"answer {i}" for i in range(101)]
        assert 1 < max(sizes) <= 8
        assert decoder(102) == "answer 102"
    with pytest.raises(RuntimeError, match="closed"):
        decoder(103)


def test_partial_batch_never_assigns_someone_elses_answer():
    with closing(BatchDecoder(lambda values: ["wrong"] * (len(values) - 1), 4)) as decoder:
        with ThreadPoolExecutor(4) as pool:
            tasks = [pool.submit(decoder, i) for i in range(4)]
            for task in tasks:
                with pytest.raises(ValueError, match="mismatched"):
                    task.result(timeout=2)


def test_relay_and_listener_recover_independently(tmp_path, monkeypatch):
    redis = pytest.importorskip("redis")
    stop = Event()
    calls = []
    wake = Event()

    def publish(client, delta, prefix):
        calls.append(delta)
        if len(calls) == 1:
            raise redis.ConnectionError("offline")
        stop.set()

    monkeypatch.setattr(dispatch, "publish", publish)
    with closing(VoiceStore(tmp_path / "local.db")) as store:
        seed(store)
        dispatch.relay(store, None, stop)
        assert len(calls) == 2 and calls[0] == calls[1]
        stop.clear()

        class Listener:
            offline = True

            def xread(self, offsets, count):
                if self.offline:
                    self.offline = False
                    raise redis.ConnectionError("outage")
                stop.set()
                return [(next(iter(offsets)), [("1-0", {"ref": "untrusted"})])]

        dispatch.listen(Listener(), wake, stop, prefix="test")
        assert wake.is_set()
        assert work_one(store, lambda _: "Only durable job")
        assert not work_one(store, lambda _: "No extra job")


@pytest.mark.parametrize("url", ["redis://example.invalid", "http://localhost", "rediss://host?ssl_cert_reqs=none"])
def test_reject_insecure_redis(monkeypatch, url):
    pytest.importorskip("redis")
    monkeypatch.setenv("EDITH_REDIS_URL", url)
    with pytest.raises(ValueError):
        dispatch.redis_client()
