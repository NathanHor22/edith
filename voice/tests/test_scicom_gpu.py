"""Exercise the benchmark without a GPU, model downloads or attendee recordings."""
import argparse
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from edith_voice.worker import model_arguments


@pytest.fixture(autouse=True)
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))


def test_gpu_reader_is_explicit_and_exclusive(monkeypatch):
    import asr_trial
    import scicom_gpu

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    flags = ["--model", "v8", "--trial-scicom-gpu", "--device", "cuda",
             "--workers", "16", "--batch-size", "8"]
    loader = Mock()
    monkeypatch.setattr(scicom_gpu, "ScicomGPU", loader)
    for extra in [["--device", "cpu"], ["--device-index", "1"], ["--workers", "4"],
                  ["--batch-size", "1"], ["--trial-scicom", "ctc"], ["--trial-guided", "tiny"],
                  ["--trial-cascade", "0"], ["--trial-beam-size", "1"], ["--progressive"],
                  ["--transducer", "second"], ["--trial-offload", "other"]]:
        with pytest.raises(SystemExit):
            asr_trial.trial_model(parser, parser.parse_args(flags + extra), None)
    loader.assert_not_called()
    reader = asr_trial.trial_model(parser, parser.parse_args(flags), None)
    loader.assert_called_once_with("v8", 8)
    reader.close()
    loader.return_value.close.assert_called_once()


def test_refuse_mismatched_checkpoint_before_loading_runtime(tmp_path):
    from scicom_gpu import bundle

    (tmp_path / "encoder.int8.onnx").write_bytes(b"other revision")
    with pytest.raises(ValueError, match="encoder"):
        bundle(tmp_path)


def test_short_pair_selection_uses_speech_not_padding_or_queue_depth(monkeypatch):
    import asr_trial
    import scicom_gpu
    from edith_voice import speech
    from edith_voice.rojak import Drafts

    short = speech.Speech(b"short", None, [{"start": 0, "end": 32000}, {"start": 240000, "end": 300000}])
    long = speech.Speech(b"long", None, [{"start": 0, "end": 128000}])
    clips = {c.audio: c for c in (short, long)}
    monkeypatch.setattr(speech, "prepare", clips.__getitem__)
    monkeypatch.setattr(asr_trial, "prepare", clips.__getitem__)
    monkeypatch.setattr(scicom_gpu, "features", lambda c: c.audio + b"-features")
    original = Drafts("primary", "alternate")
    gpu, pair = Mock(return_value="long draft"), Mock(return_value=original)
    reader = asr_trial.LengthReader(gpu, pair, 2)
    assert reader.warm(b"long") == original
    assert reader.short == reader.long == 0
    gpu.reset_mock()
    pair.reset_mock()
    assert reader(b"short") is original
    gpu.assert_not_called()
    pair.assert_called_once_with(short)
    assert reader(b"long") == "long draft"
    gpu.assert_called_once_with(b"long-features")
    gpu.return_value = "..."
    assert reader(b"long") is original
    pair.assert_called_with(long)
    assert (reader.short, reader.long, reader.retries) == (1, 2, 1)
    reader.close()
    gpu.close.assert_called_once()
    pair.close.assert_called_once()


def test_pair_requires_gpu_and_closes_batch_on_load_error(monkeypatch):
    import asr_trial
    import scicom_gpu
    from edith_voice import worker

    parser = argparse.ArgumentParser()
    model_arguments(parser)
    asr_trial.trial_arguments(parser)
    flags = ["--model", "v8", "--device", "cuda", "--workers", "24", "--batch-size", "16",
             "--trial-short-pair", "large", "v6"]
    gpu = Mock()
    monkeypatch.setattr(scicom_gpu, "ScicomGPU", gpu)
    for extra in [[], ["--trial-scicom-gpu", "--workers", "16"], ["--trial-scicom-gpu", "--cpu-slots", "2"]]:
        with pytest.raises(SystemExit):
            asr_trial.trial_model(parser, parser.parse_args(flags + extra), None)
    gpu.assert_not_called()
    monkeypatch.setattr(worker, "local_model", Mock(side_effect=ValueError("missing pair")))
    with pytest.raises(ValueError, match="missing pair"):
        asr_trial.trial_model(parser, parser.parse_args(flags + ["--trial-scicom-gpu"]), None)
    gpu.return_value.close.assert_called_once()


def test_no_silent_gpu_fallback(monkeypatch):
    import sys
    from scicom_gpu import session

    runtime = Mock()
    runtime.InferenceSession.return_value.get_providers.return_value = ["CPUExecutionProvider"]
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    with pytest.raises(RuntimeError, match="CUDA"):
        session(b"unused", gpu=True)


def test_expand_joiner_applies_zero_point_and_scale_before_choosing_token():
    np = pytest.importorskip("numpy")
    pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    from onnx import TensorProto, helper, numpy_helper
    from scicom_gpu import expand_weights, session

    op = helper.make_node
    nodes = [
        op("DynamicQuantizeLinear", ["x"], ["qx", "sx", "zx"]),
        op("Mul", ["sx", "sw"], ["scale"]),
        op("MatMulInteger", ["qx", "w", "zx", "zw"], ["product"]),
        op("Cast", ["product"], ["fp"], to=TensorProto.FLOAT),
        op("Mul", ["fp", "scale"], ["linear"]),
        op("Add", ["linear", "bias"], ["logit"]),
    ]
    params = [
        numpy_helper.from_array(np.array([[129, 127], [131, 125]], np.uint8), name="w"),
        numpy_helper.from_array(np.array(128, np.uint8), name="zw"),
        numpy_helper.from_array(np.array(0.25, np.float32), name="sw"),
        numpy_helper.from_array(np.array([0, 1], np.float32), name="bias"),
    ]
    info = helper.make_tensor_value_info
    graph = helper.make_graph(nodes, "test", [info("x", TensorProto.FLOAT, ["N", 2])],
                              [info("logit", TensorProto.FLOAT, ["N", 2])], params)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 14)], ir_version=8)
    data = model.SerializeToString()
    decoder = session(expand_weights(data, joiner=True), gpu=False)
    results, = decoder.run(None, {"x": np.array([[1, 1], [0, 1], [1, 0], [-1, 0]], np.float32)})
    assert results.tolist() == [0, 0, 1, 1]
    with pytest.raises(ValueError, match="graph"):
        expand_weights(data)


def test_context_stays_with_each_badge_and_stops_at_its_length():
    np = pytest.importorskip("numpy")
    from scicom_gpu import ScicomGPU

    reader = ScicomGPU.__new__(ScicomGPU)
    reader.tokens = ["<blk>", "<sos/eos>", "<unk>", "▁tak", "▁boleh", "没", "有"]
    reader.predictor = Mock()
    reader.predictor.run.side_effect = lambda _, feeds: [feeds["y"].copy()]
    states = []

    def join(_, feeds):
        states.append(feeds["decoder_out"][::6].copy().tolist())
        return [feeds["encoder_out"][:, 0].astype(np.int64)]

    reader.joiner = Mock()
    reader.joiner.run.side_effect = join
    encoded = np.array([[3, 0, 4, 4], [0, 5, 6, 3], [2, 1, 0, 0]])[:, :, None]
    assert reader.greedy(encoded, np.array([4, 3, 4])) == ["tak boleh boleh", "没有", ""]
    assert states[0] == [[-1, 0]] * 3
    assert states[1] == [[0, 3], [0, 5], [-1, 0]]
    assert states[2] == [[3, 4], [5, 6], [-1, 0]]
    assert reader.greedy(encoded[:1], np.array([1])) == ["tak"]
    assert states[-1] == [[-1, 0]]
    with pytest.raises(ValueError, match="length"):
        reader.greedy(encoded, np.array([4, 5, 4]))
    assert reader(None) == ""


def test_rescore_after_first_token_even_if_window_predicted_more_words():
    np = pytest.importorskip("numpy")
    from scicom_gpu import ScicomGPU

    reader = ScicomGPU.__new__(ScicomGPU)
    reader.tokens = ["", "", "", "▁fifteen", "▁fifty", "▁ringgit"]
    reader.predictor = Mock()
    reader.predictor.run.side_effect = lambda _, feeds: [feeds["y"].copy()]

    def join(_, feeds):
        # The old context incorrectly suggests "fifty" after "fifteen".
        t = feeds["encoder_out"][:, 0]
        last = feeds["decoder_out"][:, 1]
        return [np.where(t == 7, 3, np.where(t == 8, np.where(last == 3, 5, 4), 0))]

    reader.joiner = Mock()
    reader.joiner.run.side_effect = join
    assert reader.greedy(np.arange(10)[None, :, None], np.array([10])) == ["fifteen ringgit"]


def test_encoder_pairs_use_real_lengths_and_drop_unpaired_padding():
    np = pytest.importorskip("numpy")
    from scicom_gpu import ScicomGPU

    reader = ScicomGPU.__new__(ScicomGPU)
    reader.encoder = Mock()
    reader.encoder.run.side_effect = lambda _, feeds: [feeds["x"], feeds["x_lens"]]
    reader.greedy = lambda data, lengths: (data[:, 0, 0].tolist(), lengths.tolist())
    rows = [np.full((n, 80), i) for i, n in enumerate((85, 2000, 500))]
    assert reader.decode(rows) == ([0, 1, 2], [85, 2000, 500])
    assert reader.encoder.run.call_count == 2
    for call in reader.encoder.run.call_args_list:
        assert call.args[1]["x"].shape == (2, 2000, 80)
    with pytest.raises(ValueError, match="20 seconds"):
        reader.decode([np.zeros((2001, 80))])


def test_window_matches_frame_at_a_time_with_mixed_lengths():
    np = pytest.importorskip("numpy")
    from scicom_gpu import ScicomGPU

    reader = ScicomGPU.__new__(ScicomGPU)
    reader.tokens = ["", "", "", "a", "b", "c", "d"]
    reader.predictor = Mock()
    reader.predictor.run.side_effect = lambda _, feeds: [feeds["y"].copy()]

    def token(frame, previous, last):
        return (frame + 2 * previous + 3 * last) % len(reader.tokens)

    def sequential(frames):
        previous, last = -1, 0
        text = ""
        for frame in frames:
            current = token(frame, previous, last)
            if current > 2:
                text += reader.tokens[current]
                previous, last = last, current
        return text

    reader.joiner = Mock()
    reader.joiner.run.side_effect = lambda _, f: [token(f["encoder_out"][:, 0], *f["decoder_out"].T)]
    values = np.random.default_rng(7).integers(0, 7, (16, 500))
    lengths = np.array([0, 1, 2, 5, 6, 7, 11, 12, 13, 31, 94, 120, 399, 498, 499, 500])
    assert reader.greedy(values[:, :, None], lengths) == [
        sequential(row[:length]) for row, length in zip(values, lengths)
    ]


def test_mixed_load_preserves_reference_and_phrase_alignment(tmp_path):
    from mixed_load import mixed
    from score import burst_references

    short, long, out = (tmp_path / name for name in ("short", "long", "out"))
    short.mkdir()
    long.mkdir()
    labels = [{"reference": f"short {i}", "targets": [str(i)]} for i in range(48)]
    (short / "labels.json").write_text(json.dumps(labels), encoding="utf8")
    (long / "refs.txt").write_text("".join(f"long {i}\n" for i in range(24)), encoding="utf8")
    for folder, count in [(short, 48), (long, 24)]:
        for i in range(count):
            (folder / f"{i}.wav").write_bytes(f"{folder.name} {i}".encode())
    mixed(long, short, out)
    refs = burst_references(out, out / "refs.txt", 500)
    for i, line in enumerate(refs):
        assert (out / f"{i}.wav").read_bytes().decode() == line.split("\t")[0]
        assert ("\t" in line) == (i % 5 == 4)
    assert refs[244] == refs[4] == "short 0\t0"
    assert refs[-1] == "short 3\t3"
    with pytest.raises(FileExistsError):
        mixed(long, short, out)
    single = tmp_path / "only-short"
    mixed(None, short, single)
    assert burst_references(single, single / "refs.txt", 500) == [
        f"short {i % 48}\t{i % 48}" for i in range(500)
    ]
