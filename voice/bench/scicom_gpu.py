"""Benchmark the offline Scicom v8 transducer in batches on one CUDA GPU."""
import gc
from hashlib import sha256
from pathlib import Path

from edith_voice.batching import BatchDecoder


# The graph rewrite below is specific to the root files at the revision in PRETRAINED.md.
FILES = {
    "encoder.int8.onnx": "495f97463267a8164428abec31d3a1586309224af189cf524a6c7fcfd981900f",
    "decoder.int8.onnx": "12fbd8698eb67826e445d6af595736a8d3c280a2db2941895a6d8302bfb1ec69",
    "joiner.int8.onnx": "66c5fd7b7be781e3d9bcff50723de50b871afca3781d3a0de9776ad44d1a8ecd",
    "tokens.txt": "7c10c5a4cb291dd6ebd65160973bcafd78daa69abc23ab0736c4fdaac20f4ee0",
}


def bundle(directory):
    result = {}
    for name, digest in FILES.items():
        data = (Path(directory) / name).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"expected offline Scicom Transducer v8 {name} from PRETRAINED.md")
        result[name] = data
    return result


def expand_weights(data, *, joiner=False):
    """Run the published quantized weights as float matrices without quantizing activations."""
    import numpy as np
    import onnx
    from onnx import helper, numpy_helper

    model = onnx.load_model_from_string(data)
    graph = model.graph
    source = {out: n for n in graph.node for out in n.output}
    initial = {w.name: w for w in graph.initializer}
    removed = set()
    replacements = {}
    for node in graph.node:
        if node.op_type != "Mul":
            continue
        cast, scales = (source.get(x) for x in node.input)
        if not cast or cast.op_type != "Cast" or not scales or scales.op_type != "Mul":
            continue
        product = source.get(cast.input[0])
        if not product or product.op_type != "MatMulInteger":
            continue
        x, weight, zero_x, zero_w = product.input
        quant = source[x]
        if quant.op_type != "DynamicQuantizeLinear" or list(quant.output) != [x, scales.input[0], zero_x]:
            raise ValueError("unexpected activation quantization")
        scale = scales.input[1]
        matrix = numpy_helper.to_array(initial[weight]).astype(np.float32)
        matrix -= numpy_helper.to_array(initial[zero_w])
        matrix *= numpy_helper.to_array(initial[scale])
        expanded = weight + "_fp32"
        initial[expanded] = numpy_helper.from_array(matrix, name=expanded)
        replacements[node.output[0]] = helper.make_node("MatMul", [quant.input[0], expanded], node.output)
        removed.update([quant.output[0], scales.output[0], product.output[0], cast.output[0],
                        weight, scale, zero_w])
    if len(replacements) != (1 if joiner else 236):
        raise ValueError("unexpected Scicom graph")
    nodes = [replacements.get(n.output[0], n) for n in graph.node if n.output[0] not in removed]
    del graph.node[:]
    graph.node.extend(nodes)
    del graph.initializer[:]
    graph.initializer.extend(w for name, w in initial.items() if name not in removed)
    if joiner:
        graph.node.append(helper.make_node("ArgMax", ["logit"], ["ids"], axis=1, keepdims=0))
        graph.output[0].CopyFrom(helper.make_tensor_value_info("ids", onnx.TensorProto.INT64, ["N"]))
    onnx.checker.check_model(model)
    return model.SerializeToString()


def session(data, *, gpu):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.log_severity_level = 3  # Mixed device placement is expected for shape operations.
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.enable_mem_pattern = False
    provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
    config = {"device_id": "0", "cudnn_conv_algo_search": "HEURISTIC",
              "gpu_mem_limit": str(1024 ** 3), "arena_extend_strategy": "kSameAsRequested"} if gpu else {}
    result = ort.InferenceSession(data, options, providers=[(provider, config)])
    if result.get_providers()[0] != provider:
        raise RuntimeError(f"could not start {provider}")
    result.disable_fallback()
    return result


def features(clip):
    """Match the CPU reader's 200 ms context and 80-bin Kaldi filterbank."""
    import kaldi_native_fbank as knf
    import numpy as np

    if not clip.regions:
        return None
    start = max(0, clip.regions[0]["start"] - 3200)
    end = clip.regions[-1]["end"] + 3200
    options = knf.FbankOptions()
    options.frame_opts.dither = 0
    options.frame_opts.snip_edges = False
    options.mel_opts.num_bins = 80
    options.mel_opts.high_freq = -400
    bank = knf.OnlineFbank(options)
    bank.accept_waveform(16000, clip.samples[start:end].tolist())
    bank.input_finished()
    return np.stack([bank.get_frame(i) for i in range(bank.num_frames_ready)])


def prepare_features(audio, *, route_short=False):
    from edith_voice.speech import prepare

    try:
        clip = prepare(audio)
        if route_short and sum(r["end"] - r["start"] for r in clip.regions) < 8 * 16000:
            return clip
        return features(clip)
    finally:
        # Release young PyAV cycles after each clip in the preparation worker.
        # Native audio buffers can fill RAM before Python's next collection.
        gc.collect(0)


class ScicomGPU:
    def __init__(self, directory, size):
        files = bundle(directory)
        self.tokens = [row.rsplit(maxsplit=1)[0] for row in files["tokens.txt"].decode().splitlines()]
        self.encoder = session(expand_weights(files["encoder.int8.onnx"]), gpu=True)
        self.predictor = session(files["decoder.int8.onnx"], gpu=False)
        self.joiner = session(expand_weights(files["joiner.int8.onnx"], joiner=True), gpu=True)
        self.batch = BatchDecoder(self.decode, size)

    def close(self):
        self.batch.close()

    def __call__(self, row):
        return self.batch(row) if row is not None else ""

    def decode(self, rows):
        import numpy as np

        # The encoder's attention matrices dominate peak memory. Reuse one
        # allocation shape for every pair, then decode all real rows together.
        pairs = []
        for start in range(0, len(rows), 2):
            pair = rows[start:start + 2]
            x = np.full((2, 2000, 80), np.log(1e-10), dtype=np.float32)
            lengths = np.full(2, 2000, dtype=np.int64)
            for i, row in enumerate(pair):
                if not 0 < len(row) <= 2000:
                    raise ValueError("expected at most 20 seconds of filterbank frames")
                x[i, :len(row)] = row
                lengths[i] = len(row)
            encoded, valid = self.encoder.run(None, {"x": x, "x_lens": lengths})
            pairs.append((encoded[:len(pair)], valid[:len(pair)]))
        return self.greedy(*(np.concatenate(part) for part in zip(*pairs)))

    def greedy(self, encoded, valid):
        """One two-token context per badge. A blank advances time without emitting text."""
        import numpy as np

        count, frames, _ = encoded.shape
        if valid.shape != (count,) or (valid < 0).any() or (valid > frames).any():
            raise ValueError("invalid encoder lengths")
        context = np.tile(np.array([-1, 0], dtype=np.int64), (count, 1))
        text = [[] for _ in range(count)]
        prediction, = self.predictor.run(None, {"y": context})
        # Score several frames with the same context. Only blanks preserve
        # it. At the first emitted token discard the rest and score again.
        offsets = np.arange(6)
        position = np.zeros(count, dtype=np.int64)
        while (position < valid).any():
            times = position[:, None] + offsets
            window = encoded[np.arange(count)[:, None], times.clip(max=frames - 1)]
            ids, = self.joiner.run(None, {"encoder_out": window.reshape(-1, encoded.shape[2]),
                                          "decoder_out": prediction.repeat(len(offsets), axis=0)})
            ids = ids.reshape(times.shape)
            emits = (ids > 2) & (times < valid[:, None])
            first = emits.argmax(axis=1)
            changed = np.flatnonzero(emits.any(axis=1))
            position += len(offsets)
            if changed.size:
                columns = first[changed]
                position[changed] = times[changed, columns] + 1
                tokens = ids[changed, columns]
                for i, token in zip(changed, tokens):
                    text[i].append(self.tokens[token])
                context[changed, 0] = context[changed, 1]
                context[changed, 1] = tokens
                prediction[changed], = self.predictor.run(None, {"y": context[changed]})
        return ["".join(parts).replace("▁", " ").strip() for parts in text]
