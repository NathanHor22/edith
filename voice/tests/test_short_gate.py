"""No GPU, audio or checkpoints required for short-question routing tests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from edith_voice.rojak import Drafts
from edith_voice.worker import model_arguments


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_challenge_sentences_are_new_and_each_checks_one_phrase():
    from score import parse_reference
    from student_corpus import scripts

    original = scripts()
    assert [(split, len(rows)) for split, rows in original] == [("train", 210), ("dev", 24), ("test", 48)]
    (split, extra), = scripts(challenge=True)
    assert (split, len(extra)) == ("challenge", 48)
    seen = set()
    groups = []
    for name, rows in original + [(split, extra)]:
        for i, row in enumerate(rows):
            script, *targets = row.split("\t")
            parts = script.split("|")
            reference = " ".join(p[1:] for p in parts)
            tokens, phrases = parse_reference(i, "\t".join([reference, *targets]))
            assert tuple(tokens) not in seen
            seen.add(tuple(tokens))
            if name == split:
                assert phrases and all(p[0] in "emz" for p in parts)
                groups.append("mixed" if len(parts) > 1 else script[0])
    assert {k: groups.count(k) for k in groups} == {"e": 12, "m": 12, "z": 12, "mixed": 12}


def test_confidence_boundary_and_unusable_inputs():
    from cascade import Reading
    from short_gate import CUTOFF, decide

    assert decide(" ...", None) == "missing"
    assert decide("No 可以", None) == "han"
    assert decide("boleh", None) == "student"
    assert decide("boleh", Reading("boleh", CUTOFF)) == "accepted"
    for score in [CUTOFF - .001, .1, float("inf"), float("-inf"), float("nan")]:
        assert decide("boleh", Reading("boleh", score)) == "uncertain"
    for text in ["", "!!!", "again " * 100]:
        assert decide("boleh", Reading(text, 0)) == "uncertain"
    for other in ["15", "50", "no 15", "15.50", "-15"]:
        choice = decide("15", Reading(other, -.05), agreement=True)
        assert choice == ("accepted" if other == "15" else "disagree")


def test_short_gate_skips_only_the_expected_readers():
    from cascade import Reading
    from short_gate import ShortGate

    pair = SimpleNamespace(primary=Mock(return_value="fifteen"), alternate=Mock(return_value="十五"))
    student = Mock(return_value=Reading("fifty", -.01))
    gate = ShortGate(pair, student, agreement=True)
    assert gate(1) == "十五"
    student.assert_not_called()
    pair.primary.assert_not_called()
    pair.alternate.return_value = ""
    assert gate(2).text == "fifteen"
    student.assert_not_called()
    pair.alternate.return_value = "15"
    assert gate(3) == Drafts("fifteen", "15")
    student.return_value = Reading("15", -.02)
    assert gate(4) == Drafts("15", None)
    student.return_value = Reading("15", -.7)
    assert gate(5).text == "fifteen"
    assert pair.primary.call_count == 3
    assert pair.alternate.call_count == 5
    assert gate.counts == dict(missing=1, han=1, accepted=1, disagree=1, uncertain=1)
    gate.close()
    student.close.assert_called_once()


def test_concurrent_disagreements_reuse_only_the_current_cpu_draft():
    from cascade import Reading
    from short_gate import ShortGate

    pair = SimpleNamespace(primary=lambda i: f"full {i}", alternate=lambda i: f"cpu {i}")
    gate = ShortGate(pair, lambda i: Reading(f"small {i}", -.02), agreement=True)
    with ThreadPoolExecutor(12) as pool:
        assert list(pool.map(gate, range(100))) == [Drafts(f"full {i}", f"cpu {i}") for i in range(100)]
    assert gate.counts == {"disagree": 100}


def test_replay_matches_live_choices_and_tie_break_prefers_fewer_large_calls():
    from cascade import Reading
    from evaluate_short import calibrate, route

    items = [("fee", Reading("fee", -.15), "fee"), ("late", Reading("late", -.3), "on time"),
             ("十", Reading("ten", -.01), "十"), ("", Reading("skip", 0), "yes")]
    refs = ["fee", "on time", "十", "yes"]
    assert calibrate(refs, items) == -.15
    drafts, counts = route(items, -.15)
    assert drafts == refs
    assert counts == dict(accepted=1, uncertain=1, han=1, missing=1)
    with pytest.raises(ValueError, match="development"):
        calibrate([], items)


def test_new_flags_require_the_short_pair_and_student():
    from asr_trial import trial_arguments, trial_model

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    trial_arguments(parser)
    for flags in [["--trial-short-agreement"], ["--trial-short-gate", "small"]]:
        with pytest.raises(SystemExit):
            trial_model(parser, parser.parse_args(["--model", "unused", *flags]), None)


def test_student_does_not_accept_silence_or_decode_limit():
    np = pytest.importorskip("numpy")
    from short_gate import ShortStudent, TOKEN_LIMIT, decide

    model = ShortStudent.__new__(ShortStudent)
    model.tokenizer = Mock()
    model.tokenizer.decode.return_value = "test"
    model.options = object()
    model.pipeline = Mock()
    rows = [dict(tokens=[1] * size, no_speech_prob=prob, avg_logprob=-.02)
            for size, prob in [(2, .1), (TOKEN_LIMIT, 0), (0, 0), (1, .65), (1, float("nan"))]]
    model.pipeline.generate_segment_batched.return_value = (None, rows)
    decisions = [decide("test", draft) for draft in model._decode([np.zeros(1)] * len(rows))]
    assert decisions == ["accepted"] + ["uncertain"] * 4


def test_long_retry_never_passes_through_short_student(monkeypatch):
    import asr_trial
    import scicom_gpu
    from edith_voice.speech import Speech

    clip = Speech(b"audio", None, [{"start": 0, "end": 200000}])
    monkeypatch.setattr(asr_trial, "prepare", lambda audio: clip)
    monkeypatch.setattr(scicom_gpu, "prepare_features", lambda audio, **kwargs: object())
    pair, gate = Mock(return_value="long"), Mock()
    reader = asr_trial.LengthReader(Mock(return_value=""), pair, 2, gate=gate)
    try:
        assert reader(b"audio") == "long"
        pair.assert_called_once_with(clip)
        gate.assert_not_called()
        assert reader.retries == 1
    finally:
        reader.close()
    gate.close.assert_called_once()
    pair.close.assert_called_once()


def test_short_only_rejects_long_input_and_never_loads_the_long_reader(monkeypatch):
    import asr_trial
    import scicom_gpu
    from edith_voice import worker
    from edith_voice.speech import Speech

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    flags = ["--model", "large", "--device", "cuda", "--workers", "24", "--batch-size", "16",
             "--trial-short-only", "--trial-short-pair", "large", "v6"]
    gpu = Mock()
    pair = Mock(return_value="words")
    monkeypatch.setattr(scicom_gpu, "ScicomGPU", gpu)
    monkeypatch.setattr(worker, "local_model", Mock(return_value=pair))
    monkeypatch.setattr(asr_trial, "prepare", lambda n: Speech(b"", None, [{"start": 100, "end": 100 + n}]))
    with pytest.raises(SystemExit):
        asr_trial.trial_model(parser, parser.parse_args(flags + ["--trial-scicom-gpu"]), None)
    reader = asr_trial.trial_model(parser, parser.parse_args(flags), None)
    try:
        assert reader(127999) == "words"
        with pytest.raises(ValueError, match="long question"):
            reader(128000)
        gpu.assert_not_called()
        pair.assert_called_once()
    finally:
        reader.close()
    pair.close.assert_called_once()
