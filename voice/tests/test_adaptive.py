"""Scheduling and association tests with no model, GPU or badge."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from time import monotonic

import pytest

from edith_voice.worker import model_arguments


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_anchor_deadline_and_stable_neighbours():
    from adaptive import select_group

    pending = [((time, length, key), key) for key, (time, length) in
               enumerate([(0, 40), (.01, 500), (.1, 25), (.1, 38), (.1, 42), (.1, 39)])]
    first = select_group(pending, 4, .11, .09)
    assert [key for _, key in first] == [0, 1, 5, 3]
    assert [key for _, key in pending] == [2, 4]
    assert [key for _, key in select_group(pending, 2, .11, .09)] == [2, 4]
    assert not pending


def test_idle_request_immediate_then_drains_during_close():
    from adaptive import AdaptiveDecoder

    entered, release = Event(), Event()
    batches = []

    def decode(rows):
        batches.append(rows)
        if len(batches) == 1:
            entered.set()
            assert release.wait(4)
        return [x * 2 for x in rows]

    with closing(AdaptiveDecoder(decode, 4, wait=10)) as decoder, ThreadPoolExecutor(12) as pool:
        first = pool.submit(decoder, (monotonic(), 100, 0))
        try:
            assert entered.wait(2)
            # Queue real callers behind the first decode. Wait for all rows
            # to be submitted before inserting the FIFO shutdown sentinel.
            jobs = [pool.submit(decoder, (monotonic(), 5 * (i % 3), i)) for i in range(1, 11)]
            until = monotonic() + 2
            while decoder.queue.qsize() < 10 and monotonic() < until:
                release.wait(.005)
            assert decoder.queue.qsize() == 10
        finally:
            release.set()
        decoder.close()
        assert first.result() == 0
        assert [job.result() for job in jobs] == list(range(2, 22, 2))
        assert list(map(len, batches)) == [1, 4, 4, 2]
        with pytest.raises(RuntimeError, match="closed"):
            decoder((monotonic(), 1, 22))


def test_full_input_and_recovery_after_failed_batch():
    np = pytest.importorskip("numpy")
    pytest.importorskip("faster_whisper")
    from adaptive import AdaptiveDecoder

    calls = []

    def decode(rows):
        calls.append(rows[0])
        return [] if len(calls) == 1 else ["ok"]

    with closing(AdaptiveDecoder(decode, 2, wait=.001)) as decoder:
        with pytest.raises(ValueError, match="mismatched"):
            decoder.submit_whisper(np.ones((128, 300)))
        assert decoder.submit_whisper(np.ones((128, 203))) == "ok"
    assert calls[-1].shape == (128, 3000)
    assert calls[-1][:, :203].all() and not calls[-1][:, 203:].any()


def test_adaptive_and_other_decoders_share_a_device_lock():
    from adaptive import AdaptiveDecoder
    from large_engine import serialize_batches
    from types import SimpleNamespace

    other = SimpleNamespace(decode=lambda rows: rows)
    with closing(AdaptiveDecoder(lambda rows: rows, 8)) as decoder:
        serialize_batches(decoder, other)
        with ThreadPoolExecutor(1) as pool:
            with decoder.device:
                job = pool.submit(other.decode, [9])
                assert not job.done()
            assert job.result(timeout=2) == [9]
            assert decoder((monotonic(), 45, "ok")) == "ok"


def test_adaptive_requires_stable():
    from asr_trial import trial_arguments, trial_model

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    trial_arguments(parser)
    with pytest.raises(SystemExit):
        trial_model(parser, parser.parse_args(["--model", "unused", "--trial-adaptive"]), None)


def test_per_badge_scores_flag_swapped_errors_without_saving_words(tmp_path):
    from score import compare_wording

    path = tmp_path / "control.json"
    refs = ["meet sam\tsam", "meet sue\tsue", "how many"]
    rows = [("badge-2", "how much"), ("badge-0", "meet sam"), ("badge-1", "meet pat")]
    compare_wording(refs, rows, save=path)
    assert "meet" not in path.read_text()
    with pytest.raises(FileExistsError):
        compare_wording(refs, rows, save=path)
    with pytest.raises(ValueError, match="order"):
        compare_wording(refs[::-1], rows, compare=path)
    assert not any(compare_wording(refs, rows[::-1], compare=path).values())
    new = [("badge-0", "meet tom"), ("badge-1", "meet sue"), ("badge-2", "how soon")]
    assert compare_wording(refs, new, compare=path) == {
        "worse_edits": [0], "lost_phrases": [0], "changed_words": [0, 1, 2]}
