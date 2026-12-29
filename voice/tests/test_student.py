"""The experiment's controls should run without CUDA, speech files or PyTorch."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest

from edith_voice.rojak import Drafts
from edith_voice.worker import model_arguments


BENCH = Path(__file__).parents[1] / "bench"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.syspath_prepend(str(BENCH))


def test_distinct_scripts_and_targets_in_all_groups():
    from score import parse_reference
    from student_corpus import DEV, recipes

    test = (BENCH / "student-check.tsv").read_text(encoding="utf8").splitlines()
    train = list(recipes())
    assert (len(train), len(DEV), len(test)) == (210, 24, 48)
    seen, groups = set(), Counter()
    for i, line in enumerate(train + DEV + test):
        script, *targets = line.split("\t")
        parts = script.split("|")
        assert all(len(p) > 1 and p[0] in "emz" for p in parts)
        ref = " ".join(p[1:] for p in parts)
        tokens, phrases = parse_reference(i, "\t".join([ref, *targets]))
        assert tuple(tokens) not in seen
        seen.add(tuple(tokens))
        if i >= len(train) + len(DEV):
            assert phrases
            groups["mixed" if len(parts) > 1 else script[0]] += 1
    assert groups == {"mixed": 12, "m": 12, "e": 12, "z": 12}


def test_teacher_filter_preserves_negations_numbers_and_han():
    from label_student import acceptable

    assert acceptable("RM 15 boleh?", "rm 15 boleh.")
    assert not acceptable("RM 15 boleh?", "RM 50 boleh?")
    assert not acceptable("Why not now?", "Why now?")
    assert not acceptable("不能用", "能用")
    assert not acceptable("", " ... ")


def test_confidence_checks_and_compulsory_review():
    from cascade import Reading

    assert not Reading("what time", -0.2).needs_review(-0.2)
    assert Reading("what time", -0.21).needs_review(-0.2)
    for score in (float("nan"), float("-inf"), float("inf")):
        assert Reading("text", score).needs_review(-1)
    assert Reading("  ", -0.05).needs_review(-1)
    assert Reading("text " * 100, -0.05).needs_review(-1)


def test_gate_budget_ties_and_no_reference_at_inference():
    from cascade import Reading
    from evaluate_student import route, select_cutoff

    first = [Reading("bad", score) for score in (-0.8, -0.6, -0.3, -0.3)]
    refs = ["yes"] * 4
    second = [Drafts("yes", "no")] * 4
    with pytest.raises(ValueError, match="development"):
        select_cutoff([], [], [])
    with pytest.raises(ValueError, match="development"):
        select_cutoff(refs, first, second[:-1])
    cutoff = select_cutoff(refs, first, second)
    actual, count = route(first, second, cutoff)
    assert count == 2
    assert actual == second[:2] + ["bad", "bad"]
    assert route(first, second, select_cutoff(["bad"] * 4, first, second))[1] == 0
    # Never require an empty or looping fast draft to satisfy a budget.
    forced = [Reading("", -0.1)] * 4
    assert route(forced, second, select_cutoff(refs, forced, second))[1] == 4


def test_report_counts_non_words_and_never_credits_the_alternative():
    from cascade import Reading
    from evaluate_student import report

    refs = ["no refund\tno", "tomorrow\ttomorrow"]
    drafts = [Reading("no refund", -0.9), Reading("", -0.9)]
    full = [Drafts("refund", "no refund"), ""]
    result = report(refs, ["en", "mixed"], {"base": drafts, "student": drafts},
                    full, {"base": -0.3, "student": -0.3})
    score = result["student_cascade"]
    assert (score["hits"], score["edits"], score["empty"], score["second_pass"]) == (0, 2, 1, 2)
    assert score["vs_base"] == {"worse": 1, "improved": 0, "unchanged": 1}
    assert score["groups"]["en"]["exact"] == 0


def test_live_gate_uses_same_audio_and_preserves_alternative():
    from cascade import Cascade, Reading

    first = Mock(side_effect=lambda data: Reading("quick", -0.9 if data == b"hard" else -0.1))
    second = Mock(return_value=Drafts("reviewed", "other"))
    gate = Cascade(first, second, -0.3)
    gate.warm(b"warm")
    assert gate.calls == gate.reviews == 0
    second.reset_mock()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(gate, [b"hard", b"easy"] * 24))
    assert results == [second.return_value, "quick"] * 24
    assert (gate.calls, gate.reviews) == (48, 24)
    assert all(call.args == (b"hard",) for call in second.call_args_list)
    second.side_effect = RuntimeError("teacher unavailable")
    with pytest.raises(RuntimeError, match="unavailable"):
        gate(b"hard")
    gate.close()
    second.close.assert_called_once()
    first.close.assert_called_once()


def test_cascade_flags_fail_closed_without_models(monkeypatch):
    import asr_trial
    import cascade

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    common = ["--model", "student", "--workers", "32", "--batch-size", "24", "--device", "cuda"]
    paths = ["--trial-teacher", "large", "--trial-checker", "check"]
    cutoff = ["--trial-cascade", "-0.2"]
    for flags in [paths, cutoff, [*paths, "--trial-cascade", "nan"],
                  [*paths, *cutoff, "--trial-beam-size", "5"],
                  [*paths, *cutoff, "--progressive"], [*paths, *cutoff, "--device", "cpu"]]:
        with pytest.raises(SystemExit):
            asr_trial.trial_model(parser, parser.parse_args(common + flags), None)
    reader = Mock()
    monkeypatch.setattr(cascade, "ScoredWhisper", Mock(return_value=reader))
    monkeypatch.setattr(cascade, "teacher_model", Mock(side_effect=ValueError("missing")))
    with pytest.raises(ValueError, match="missing"):
        asr_trial.trial_model(parser, parser.parse_args(common + paths + cutoff), None)
    reader.close.assert_called_once()
