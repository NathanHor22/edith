"""Verify the local GPU benchmark without loading any actual speech models."""
import argparse
import hashlib
import io
from pathlib import Path
import struct
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from edith_voice.worker import model_arguments


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_cpu_shortcut_cannot_change_preserve_outcome():
    from cascade import Reading
    from short_gate import ShortGate

    for cpu in ("-12.5 percent", "Without a pass", "tak boleh", "15分钟", "不能 pay $15",
                "Bukan 明天", "RM50", "I can't go", "Can we pay 明天", "", "中文"):
        for text, score in [("New text 明天", -.01), ("New text", -.02), (cpu, 0), ("", -.01),
                            ("drop out", -.4), ("bad", float("nan"))]:
            pair = SimpleNamespace(primary=Mock(return_value="original"), alternate=lambda _: cpu)
            student = Mock(return_value=Reading(text, score))
            control = ShortGate(pair, student, preserve_switches=True)
            expected = control(1)
            original_calls = pair.primary.call_count
            pair.primary.reset_mock()
            student.reset_mock()
            trial = ShortGate(pair, student, preserve_switches=True, skip_redundant=True)
            assert trial(1) == expected
            assert original_calls == pair.primary.call_count
            assert student.call_count == int(cpu in ("Can we pay 明天", "", "中文"))
            assert sum(trial.counts.values()) == 1


def test_trial_engine_requires_preservation_and_gpu(monkeypatch):
    import asr_trial
    import large_engine
    import short_gate

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    flags = ["--model", "large", "--device", "cuda", "--workers", "24", "--batch-size", "16",
             "--trial-short-only", "--trial-short-pair", "large", "v6", "--trial-short-gate", "small"]
    engine = Mock()
    monkeypatch.setattr(large_engine, "TrialLarge", engine)
    monkeypatch.setattr(asr_trial, "MalaysianTransducer", Mock())
    monkeypatch.setattr(short_gate, "ShortStudent", Mock())
    select = ["--trial-short-preserve", "--trial-large-engine", "fused"]
    for extra in [["--trial-large-engine", "int8"], ["--trial-large-batch", "8"],
                  select + ["--device", "cpu"], select + ["--trial-large-batch", "32"]]:
        with pytest.raises(SystemExit):
            asr_trial.trial_model(parser, parser.parse_args(flags + extra), None)
    engine.assert_not_called()
    reader = asr_trial.trial_model(parser, parser.parse_args(flags + select + ["--trial-large-batch", "8"]), None)
    try:
        engine.assert_called_once_with("large", 8, "fused", adaptive=False, device_output=False)
        assert reader.gate.skip_redundant and reader.gate.preserve_switches
    finally:
        reader.close()
    engine.return_value.close.assert_called_once()


def test_reference_retry_uses_original_clip_and_never_splices():
    from cascade import Reading
    from edith_voice.rojak import Drafts
    from short_gate import ShortGate, lost_clause

    assert lost_clause("When is it? Boleh guna kad?", "When is it? Can I pay?")
    assert lost_clause("Is the lab open?", "Labs close early.")
    assert not lost_clause("Is it? Boleh guna kad?", "I have a KAD!")
    assert not lost_clause("今天可以吗？", "Can we?")
    pair = SimpleNamespace(primary=Mock(return_value="When is it? Can I pay?"),
                           alternate=Mock(return_value="When is it?"))
    student = Mock(return_value=Reading("When is it? Boleh guna kad?", -.2))
    reference = Mock(return_value="When is it? Boleh guna kad?")
    gate = ShortGate(pair, student, preserve_switches=True, skip_redundant=True, reference=reference)
    clip = object()
    assert gate(clip) == Drafts("When is it? Boleh guna kad?", "When is it?")
    reference.assert_called_once_with(clip)
    reference.return_value = ""
    assert gate(clip).text == "When is it? Can I pay?"
    pair.alternate.return_value = "5 tickets"
    assert gate(clip).text == "When is it? Can I pay?"
    assert gate.counts == {"uncertain": 2, "retry": 2, "skip_large": 1}
    assert student.call_count == reference.call_count == 2
    assert pair.alternate.call_count == pair.primary.call_count == 3


def test_require_pinned_encoder_before_parsing(monkeypatch):
    import large_engine

    def string(s):
        return struct.pack("<H", len(s) + 1) + s + b"\0"

    def tensor(name):
        return string(name) + struct.pack("<BIBI", 1, 2, 4, 4) + b"abcd"

    header = struct.pack("<I", 6) + string(b"WhisperSpec") + struct.pack("<II", 3, 2)
    blob = header + tensor(b"decoder/test") + tensor(b"encoder/test")
    with pytest.raises(ValueError, match="model.bin"):
        large_engine.encoder_table(io.BytesIO(blob))
    monkeypatch.setattr(large_engine, "MODEL_SHA256", hashlib.sha256(blob).hexdigest())
    assert large_engine.encoder_table(io.BytesIO(blob)) == {"test": ((2,), len(blob) - 4)}


def test_whisper_graph_preserves_per_clip_dimensions():
    pytest.importorskip("onnx")
    from large_engine import encoder_graph

    weights = {}

    def record(name, transpose=False):
        assert name not in weights
        weights[name] = transpose
        return name

    model = encoder_graph(record, [])
    graph = model.graph
    assert len(weights) == 391 and sum(weights.values()) == 128
    assert weights["layer_0/self_attention/linear_0/weight"]
    assert not weights["conv1/weight"]
    assert [d.dim_value for d in graph.input[0].type.tensor_type.shape.dim[1:]] == [128, 3000]
    assert [d.dim_value for d in graph.output[0].type.tensor_type.shape.dim[1:]] == [1500, 1280]
    attention = [n for n in graph.node if n.op_type == "Attention"]
    assert len(attention) == 32 and all(n.attribute[0].i == 20 for n in attention)
    assert all(n.op_type not in {"Concat", "Flatten", "Reshape"} for n in graph.node)


def test_fused_encoder_rejects_wrong_length_or_row_count():
    np = pytest.importorskip("numpy")
    pytest.importorskip("ctranslate2")
    from large_engine import FusedEncoder

    encoder = FusedEncoder.__new__(FusedEncoder)
    encoder.session = Mock()
    with pytest.raises(ValueError, match="input"):
        encoder(np.zeros((2, 128, 1000)))
    encoder.session.run.assert_not_called()
    encoder.session.run.return_value = [np.zeros((1, 1500, 1280), dtype=np.float16)]
    with pytest.raises(ValueError, match="output"):
        encoder(np.zeros((2, 128, 3000)))


def test_batch_failure_invalidates_trial(monkeypatch):
    from large_engine import BatchedWhisper, TrialLarge

    trial = TrialLarge.__new__(TrialLarge)
    trial.batches, trial.failures, trial.engine, trial.reference = Counter(), 0, "checked", Mock()
    trial.decoder = Mock()
    monkeypatch.setattr(BatchedWhisper, "_decode", Mock(side_effect=RuntimeError("GPU")))
    with pytest.raises(RuntimeError, match="GPU"):
        trial._decode([1, 2])
    assert trial.batches == {2: 1}
    with pytest.raises(RuntimeError, match="failed Large batches"):
        trial.close()
    trial.decoder.close.assert_called_once()
    trial.reference.close.assert_called_once()


def test_gpu_batches_are_serial_and_release_the_lock_on_failure():
    from large_engine import serialize_batches

    entered, release, waiting, other = (Event() for _ in range(4))

    def failing(rows):
        entered.set()
        assert release.wait(3)
        raise RuntimeError("first failed")

    first = SimpleNamespace(decode=failing)
    second = SimpleNamespace(decode=lambda rows: other.set() or rows)
    serialize_batches(first, None, second)

    def next_job():
        waiting.set()
        return second.decode(["own"])

    with ThreadPoolExecutor(2) as pool:
        bad = pool.submit(first.decode, ["bad"])
        assert entered.wait(3)
        good = pool.submit(next_job)
        try:
            assert waiting.wait(3)
            assert not other.wait(.05)
        finally:
            release.set()
        with pytest.raises(RuntimeError, match="first failed"):
            bad.result(timeout=3)
        assert good.result(timeout=3) == ["own"]


def test_fixed_pairs_keep_order_without_repeating_real_audio():
    np = pytest.importorskip("numpy")
    from large_engine import paired

    pairs = []

    def read(batch):
        pairs.append([int(row[0]) for row in batch])
        return [int(row[0]) * 10 for row in batch]

    clips = [np.array([i]) for i in (7, 3, 9)]
    assert paired(read, clips) == [70, 30, 90]
    assert pairs == [[7, 3], [9, 0]]
    assert [int(x[0]) for x in clips] == [7, 3, 9]
    with pytest.raises(ValueError):
        paired(lambda batch: ["incomplete"], clips)


def test_only_borderline_mixed_scores_are_recomputed():
    np = pytest.importorskip("numpy")
    from cascade import Reading
    from large_engine import stabilize

    rows = [Reading("what time 明天", -.101), Reading("what time is it", -.10),
            Reading("is it 明天", -.051), Reading("when can we 去玩", -.3),
            Reading("what time 明天", float("nan")), Reading("is it 明天", -.098)]
    clips = [np.array([i + 1]) for i in range(len(rows))]
    batches = []

    def decode(features):
        if len(features) == len(rows):
            return list(rows)
        ids = [int(f[0]) for f in features]
        batches.append(ids)
        return [Reading(str(i), 0.) for i in ids]

    output = stabilize(decode, clips)
    assert batches == [[1, 3], [6, 0]]
    assert [r.text for r in output] == ["1", rows[1].text, "3", rows[3].text, rows[4].text, "6"]
    assert stabilize(decode, clips[:2])[1].text == "2"
    assert batches[-1] == [1, 2]
    with pytest.raises(ValueError, match="mismatched"):
        stabilize(lambda batch: [], clips)
