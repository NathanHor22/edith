"""Check temperature-based admission with fake samples and a real queue."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from subprocess import TimeoutExpired
from threading import Event
from types import SimpleNamespace

import pytest

from edith_voice import VoiceStore, cooling
from edith_voice.worker import run_pool, work_one


def queued(store):
    with store.transaction(write=True) as db:
        db.execute("INSERT INTO sessions (id,event,room,opens,deadline,finish,operation) VALUES ('s','test','room',0,60,80,'op')")
        db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                      VALUES ('s','badge','q','test',?,5,0)""", (b"first",))


def test_pause_at_limit_and_resume_only_at_lower_threshold():
    samples = iter([65, 66, 65, 63, 62])
    now = [0.]
    reads = []

    def read(index):
        reads.append(index)
        return next(samples)

    def tick(seconds):
        now[0] += seconds

    gate = cooling.Cooling(2, 66, 62, read=read, clock=lambda: now[0])
    stop = SimpleNamespace(is_set=lambda: False, wait=tick)
    assert gate.ready(stop)
    now[0] = 0.99
    assert gate.ready(stop) and reads == [2]
    now[0] = 1
    assert gate.ready(stop)
    assert reads == [2] * 5 and gate.pauses == 1 and gate.wait_seconds == 3


@pytest.mark.parametrize("action", ["stop", "resume", "purge"])
def test_no_lease_or_writer_lock_during_cooling(tmp_path, action):
    with closing(VoiceStore(tmp_path / "demo.db", clock=lambda: 10)) as store:
        queued(store)
        stop, hot, resume = Event(), Event(), Event()
        calls = []

        def read(index):
            if not hot.is_set():
                hot.set()
                return 72
            assert resume.wait(3)
            return 60

        def transcribe(audio):
            calls.append(audio)
            stop.set()
            return "test"

        gate = cooling.Cooling(0, 70, 65, read=read)
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(run_pool, store, transcribe, cooling=gate, stop=stop, workers=1)
            try:
                assert hot.wait(3)
                with store.transaction(write=True) as db:
                    assert tuple(db.execute("SELECT state,attempts,work_token FROM questions").fetchone()) == (
                        "queued", 0, None)
                    db.execute("""INSERT INTO questions(session,device,id,digest,audio,received,shard)
                                  VALUES ('s','other','q','test',?,9,0)""", (b"second",))
                if action == "purge":
                    store.purge(audio_ttl=3)
                if action == "stop":
                    stop.set()
                resume.set()
                task.result(timeout=4)
            finally:
                stop.set()
                resume.set()
        assert calls == {"stop": [], "resume": [b"first"], "purge": [b"second"]}[action]


@pytest.mark.parametrize("output", ["N/A", "57\n63", "-1", "0", "200", None])
def test_unavailable_sensor_preserves_queued_work(monkeypatch, tmp_path, output):
    def run(args, **kwargs):
        assert args[1:3] == ["-i", "1"] and kwargs["timeout"] == 2
        if output is None:
            raise TimeoutExpired(args, 2)
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(cooling.subprocess, "run", run)
    with closing(VoiceStore(tmp_path / "demo.db")) as store:
        queued(store)
        with pytest.raises(RuntimeError, match="temperature"):
            run_pool(store, lambda _: pytest.fail("unexpected transcription"), cooling=cooling.Cooling(1, 70, 65))
        with store.transaction() as db:
            assert tuple(db.execute("SELECT state,attempts FROM questions").fetchone()) == ("queued", 0)
        assert work_one(store, lambda _: "recovered")


def test_cooling_is_opt_in_and_local_only():
    parser = argparse.ArgumentParser()
    cooling.add_cooling_argument(parser)
    assert cooling.cooling_from_args(parser, parser.parse_args([])) is None
    args = parser.parse_args(["--gpu-cooling", "0", "70", "65"])
    args.device = "cuda"
    assert cooling.cooling_from_args(parser, args).pause == 70
    for params in [(-1, 70, 65), (0, 65, 65), (0, 65, 70), (0, 60, 0)]:
        with pytest.raises(ValueError):
            cooling.Cooling(*params)
    args.device = "cpu"
    with pytest.raises(SystemExit):
        cooling.cooling_from_args(parser, args)
