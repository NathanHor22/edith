"""No model weights, GPU or network needed."""
import argparse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from edith_voice.worker import model_arguments


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_hints_stay_with_their_clip_and_only_high_confidence_chinese_overrides():
    from guided import language_prompts

    original = [1, 2, 3, 4]
    languages = {"<|ms|>": 5, "<|zh|>": 6, "<|en|>": 2}
    primary = [[("<|ms|>", 0.8)]] * 5
    hints = [[("<|zh|>", p)] for p in (0.9, 0.89, float("nan"), 1.1)] + [[("<|en|>", 1)]]
    prompts = language_prompts(original, 1, primary, hints, languages.get)
    assert [p[1] for p in prompts] == [6, 5, 5, 5, 5]
    prompts[0][0] = 9
    assert original == [1, 2, 3, 4]
    assert prompts[1] == [1, 5, 3, 4]
    with pytest.raises(ValueError):
        language_prompts(original, 1, primary, hints[:-1], languages.get)
    with pytest.raises(ValueError, match="language token"):
        language_prompts(original, 1, primary, hints, {}.get)


def test_guided_only_runs_explicit_batched_trial(monkeypatch):
    import asr_trial
    import guided

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    path = ["--model", "primary", "--trial-guided", "tiny"]
    options = ["--device", "cuda", "--workers", "32", "--batch-size", "24"]
    loader = Mock()
    monkeypatch.setattr(guided, "GuidedWhisper", loader)
    for extra in [["--device", "cpu"], ["--batch-size", "1"], ["--workers", "8"],
                  ["--workers", "24", "--trial-offload", "cpu"],
                  ["--trial-beam-size", "5"], ["--trial-cascade", "0"], ["--trial-scicom", "ctc"],
                  ["--progressive"], ["--transducer", "other"], ["--device-index", "1"]]:
        with pytest.raises(SystemExit):
            asr_trial.trial_model(parser, parser.parse_args(path + options + extra), None)
    loader.assert_not_called()
    with pytest.raises(SystemExit):
        asr_trial.trial_model(parser, parser.parse_args(["--model", "x", "--trial-offload", "cpu"]), None)
    model = asr_trial.trial_model(parser, parser.parse_args(path + options), None)
    loader.assert_called_once_with("primary", "tiny", 24)
    model.close()
    loader.return_value.close.assert_called_once()


def test_guided_batch_retains_last_speech_and_retries_weak_readings():
    np = pytest.importorskip("numpy")
    from guided import GuidedWhisper

    reader = GuidedWhisper.__new__(GuidedWhisper)
    reader.local, reader.detector, reader.tokenizer = Mock(), Mock(), Mock()
    reader.options = Mock(length_penalty=1, temperatures=[0])
    reader.failures = 0
    primary = reader.local.model
    reader.tokenizer.language = 2
    reader.tokenizer.tokenizer.token_to_id.side_effect = {"<|ms|>": 5, "<|zh|>": 6}.get
    reader.tokenizer.decode.return_value = " text "
    primary.get_prompt.return_value = [1, 2, 3, 4]
    primary.model.detect_language.return_value = [[("<|ms|>", 0.8)]] * 3
    reader.detector.model.detect_language.return_value = [
        [("<|zh|>", 0.95)], [("<|ms|>", 0.9)], [("<|zh|>", 0.5)]]
    primary.model.generate.return_value = [
        SimpleNamespace(scores=[p], sequences_ids=[[42]], no_speech_prob=s)
        for p, s in [(-0.4, 0.05), (-3.0, 0.1), (-0.3, 0.9)]]
    features = np.zeros((3, 80, 3000), dtype=np.float32)
    features[:, 0, 1999] = [1, 2, 3]
    assert reader._decode(features) == ["text", None, None]
    for model in (primary, reader.detector):
        frames = model.encode.call_args.args[0]
        assert frames.shape == (3, 80, 2200)
        assert list(frames[:, 0, 1999]) == [1, 2, 3]
    assert [p[1] for p in primary.model.generate.call_args.args[1]] == [6, 5, 5]
    reader.detector.model.generate.assert_not_called()
    primary.model.generate.return_value = []
    with pytest.raises(ValueError, match="one reading"):
        reader._decode(features)
    reader.decoder = Mock()
    with pytest.raises(RuntimeError, match="1 guided"):
        reader.close()
    reader.decoder.close.assert_called_once()


def test_busy_cpu_never_holds_up_gpu_or_crosses_badge_results(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    import asr_trial

    entered, release = Event(), Event()

    def prepare(audio):
        # All files can have identical padded duration. Route on speech alone.
        length = 127999 if audio == "short" else 128000
        return SimpleNamespace(audio=audio, regions=[{"start": 0, "end": length}])

    def cpu(clip):
        if clip.audio == "first":
            entered.set()
            assert release.wait(5)
        if clip.audio == "failure":
            raise RuntimeError("cpu unavailable")
        return "..." if clip.audio == "empty" else "cpu " + clip.audio

    monkeypatch.setattr(asr_trial, "prepare", prepare)
    reader = asr_trial.SplitReader(lambda clip: "gpu " + clip.audio, cpu, 1, 1)
    assert reader.warm("warmup") == "gpu warmup"
    assert reader.calls == 0
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(reader, "first")
        try:
            assert entered.wait(3)
            assert pool.submit(reader, "second").result(timeout=2) == "gpu second"
        finally:
            release.set()
        assert first.result() == "cpu first"
    assert reader("short") == "gpu short"
    assert reader("empty") == "gpu empty"
    assert (reader.accepted, reader.calls, reader.retries) == (1, 4, 1)
    with pytest.raises(RuntimeError, match="cpu unavailable"):
        reader("failure")
    assert reader("again") == "cpu again"
    reader.close()
