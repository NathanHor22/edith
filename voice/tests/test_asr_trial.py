import argparse
import json
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from edith_voice.rojak import RojakWhisper
from edith_voice.worker import model_arguments


@pytest.fixture
def trial(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    import asr_trial

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)

    def build(reader, *flags):
        args = parser.parse_args(["--model", "unused", *flags])
        return asr_trial.trial_model(parser, args, lambda _: reader)

    return asr_trial, build


GPU = ("--device", "cuda", "--workers", "8", "--batch-size", "8")


def test_scicom_alone_never_loads_whisper(trial, monkeypatch, tmp_path):
    module, build = trial
    with pytest.raises(ValueError, match="CTC bundle"):
        module.MalaysianCTC(tmp_path, 1)
    for kind, name in [("ctc", "MalaysianCTC"), ("transducer", "MalaysianTransducer")]:
        flags = ("--trial-scicom", kind)
        for invalid in (GPU, ("--trial-cascade", "0"), ("--transducer", "other"),
                        ("--progressive",), ("--trial-beam-size", "1")):
            with pytest.raises(SystemExit):
                build(None, *flags, *invalid)
        monkeypatch.setattr(module, name, lambda path, slots: lambda clip: (clip, path, slots))
        monkeypatch.setattr(module, "prepare", lambda data: data + b" prepared")
        model = build(None, *flags, "--cpu-slots", "4")
        assert model(b"audio") == (b"audio prepared", "unused", 4)
        model.close()


def test_synthetic_labels_keep_file_order_and_variants(trial, tmp_path):
    from score import evaluate, student_references

    rows = [{"reference": "fee is five", "targets": ["five", "5"], "language": "en"},
            {"reference": "boleh tak", "targets": ["tak"], "language": "ms"}]
    (tmp_path / "labels.json").write_text(json.dumps(rows), encoding="utf-8")
    refs = student_references(tmp_path)
    assert refs == ["fee is five\tfive\t5", "boleh tak\ttak"]
    assert evaluate(refs, ["fee is 5", "boleh"])["missed_clips"] == [1]


def test_defaults_unchanged_and_incompatible_trials_rejected(trial):
    _, build = trial
    ordinary = object()
    assert build(ordinary) is ordinary
    for flags in [("--trial-beam-size", "1"),
                  (*GPU, "--transducer", "second", "--trial-prep-slots", "2"),
                  (*GPU, "--rojak-model", "other", "--trial-beam-size", "2"),
                  (*GPU, "--trial-prep-slots", "1", "--trial-prep-processes", "2")]:
        with pytest.raises(SystemExit):
            build(None, *flags)


def test_beam_change_is_local_to_batched_reader(trial):
    _, build = trial

    @dataclass(frozen=True)
    class Options:
        beam_size: int = 5
        patience: float = 1.0

    original = Options()
    primary = SimpleNamespace(options=original)
    other = SimpleNamespace(options=original)
    reader = RojakWhisper(primary, other)
    assert build(reader, *GPU, "--transducer", "second", "--trial-beam-size", "1") is reader
    assert primary.options == Options(1)
    assert other.options == Options()


def test_preparation_releases_slot_before_inference_and_after_failure(trial, monkeypatch):
    module, build = trial
    arrived, release, closed = Event(), Event(), Event()

    class Reader:
        def __call__(self, data):
            if data == b"first":
                arrived.set()
                assert release.wait(5)
            return data

        def close(self):
            closed.set()

    def prepare(data):
        if not data:
            raise ValueError("empty")
        return data

    monkeypatch.setattr(module, "prepare", prepare)
    reader = build(Reader(), *GPU, "--trial-prep-slots", "1")
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(reader, b"first")
        try:
            assert arrived.wait(3)
            with pytest.raises(ValueError, match="empty"):
                pool.submit(reader, b"").result(timeout=2)
            assert pool.submit(reader, b"second").result(timeout=2) == b"second"
        finally:
            release.set()
        assert first.result() == b"first"
    reader.close()
    assert closed.is_set()


def test_joined_references_verify_all_audio_before_scoring(tmp_path, trial):
    from score import burst_references, joined_references

    def write(folder, i, samples):
        with wave.open(str(folder / f"{i}.wav"), "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", ""))
            out.writeframes(samples)

    short = tmp_path / "short"
    long = tmp_path / "long"
    short.mkdir()
    long.mkdir()
    parts = [b"aa", b"bb", b"cc"]
    lines = ["One", "Two", "Three"]
    for i, part in enumerate(parts):
        write(short, i, part)
        write(long, i, part + parts[(i + 1) % len(parts)])
    assert joined_references(long, short, lines) == ["One Two", "Two Three", "Three One"]
    source = tmp_path / "labels.txt"
    source.write_text("\n".join(lines), encoding="utf-8")
    assert burst_references(long, source, 3) == lines
    other = short / "refs.txt"
    other.write_text(source.read_text(), encoding="utf-8")
    with pytest.raises(ValueError, match="different audio"):
        burst_references(long, other, 3)
    with pytest.raises(ValueError, match="one reference"):
        burst_references(long, source, 4)
    write(long, 3, b"aabb")
    assert burst_references(long, source, 4, short)[3] == "One Two"
    write(long, 3, b"bbcc")
    with pytest.raises(ValueError, match="clip 3"):
        burst_references(long, source, 4, short)
    with pytest.raises(ValueError, match="phrase columns"):
        joined_references(long, short, ["x\tx"])
    for wrong in (b"ccaaXX", b"cc", b"bbcc"):
        write(long, 2, wrong)
        with pytest.raises(ValueError, match="clip 2"):
            joined_references(long, short, lines)


def test_burst_scoring_matches_badge_ids_and_counts_duplicate_wording(trial):
    from score import score_burst

    refs = ["one five\tfive\t5", "two\ttwo", "two\ttwo"]
    rows = [("badge-2", "two"), ("badge-0", "one 5"), ("badge-1", "three")]
    result = score_burst(refs, rows)
    assert (result["exact"], result["edits"], result["units"], result["phrase_hits"]) == (1, 2, 4, 2)
    assert "missed_clips" not in result
    for wrong in [rows[1:], rows + rows[:1], rows[:2] + [rows[0]], rows[:2] + [("badge-9", "two")]]:
        with pytest.raises(ValueError, match="draft"):
            score_burst(refs, wrong)


def test_separate_process_returns_prepared_clip_and_shuts_down(trial):
    from concurrent.futures import Future
    from unittest.mock import patch

    module, build = trial
    reader = SimpleNamespace(close=lambda: None)
    with patch.object(module, "ProcessPoolExecutor") as pool:
        model = build(reader, *GPU, "--trial-prep-processes", "3")
        assert pool.call_args.kwargs["max_workers"] == 3
        assert pool.call_args.kwargs["mp_context"].get_start_method() == "spawn"
        result = Future()
        result.set_result("speech")
        pool.return_value.submit.return_value = result
        with patch.object(model, "reader", return_value="draft") as decode:
            assert model(b"clip") == "draft"
            decode.assert_called_once_with("speech")
        pool.return_value.submit.assert_called_once_with(module.prepare, b"clip")
        model.close()
        pool.return_value.shutdown.assert_called_once_with()
