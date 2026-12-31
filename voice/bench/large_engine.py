"""Benchmark only. Keep Whisper's full input, prompts, beam and fallback."""

import copy
import hashlib
import struct
import tempfile
from collections import Counter
from pathlib import Path
from threading import Lock

from adaptive import AdaptiveDecoder
from edith_voice.batching import BatchDecoder, BatchedWhisper
from edith_voice.worker import LocalWhisper
from short_gate import HAN, LATIN, MIXED_CUTOFF, STRICT_CUTOFF


# Malaysian Large v3 Turbo, the exact local FP16 CTranslate2 export measured
# in Phase 9. Never interpret a different binary as this encoder layout.
MODEL_SHA256 = "11e43ff5cdca20f706fc5d891771f8b61ad64aee3041245c1d7c28f12fcb14c1"


def paired(decode, features):
    """Fix the row count for rare rechecks without repeating any attendee's data."""
    import numpy as np

    result = []
    for i in range(0, len(features), 2):
        group = features[i:i + 2]
        batch = group if len(group) == 2 else [group[0], np.zeros_like(group[0])]
        a, b = decode(batch)
        result.append(a)
        if len(group) == 2:
            result.append(b)
    return result


def stabilize(decode, features):
    """Recheck only mixed-script scores within 0.005 of a routing threshold."""
    rows = decode(features)
    if len(rows) != len(features):
        raise ValueError("mismatched student output")
    if len(features) == 2:
        return rows
    indexes = [i for i, row in enumerate(rows)
               if min(abs(row.score - c) for c in (MIXED_CUTOFF, STRICT_CUTOFF)) <= .005
               and len(HAN.findall(row.text)) >= 2 and len(LATIN.findall(row.text)) >= 2]
    if indexes:
        checked = paired(decode, [features[i] for i in indexes])
        for i, row in zip(indexes, checked, strict=True):
            rows[i] = row
    return rows


def serialize_batches(*decoders):
    """Allow CPU work and queue filling to overlap, with one GPU batch at a time."""
    lock = Lock()

    def guarded(decode):
        def run(batch):
            with lock:
                return decode(batch)
        return run

    for decoder in decoders:
        if isinstance(decoder, AdaptiveDecoder):
            decoder.device = lock
        elif decoder is not None:
            decoder.decode = guarded(decoder.decode)


def encoder_table(stream):
    """Index weights in place. Skip the decoder and never modify the source."""
    if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA256:
        raise ValueError("expected the Phase 9 Malaysian Large v3 Turbo model.bin")
    stream.seek(0)

    def number(fmt="I"):
        return struct.unpack("<" + fmt, stream.read(struct.calcsize(fmt)))[0]

    def string():
        return stream.read(number("H")).removesuffix(b"\0").decode()

    if (number(), string(), number()) != (6, "WhisperSpec", 3):
        raise ValueError("unexpected CTranslate2 Whisper revision")
    table = {}
    for _ in range(number()):
        name = string()
        shape = tuple(number() for _ in range(number("B")))
        dtype, length = number("B"), number()
        if name.startswith("encoder/") and dtype == 4:  # FP16
            table[name.removeprefix("encoder/")] = (shape, stream.tell())
        stream.seek(length, 1)
    return table


def export_encoder(source, folder):
    """Stream one tensor at a time into temporary ONNX external data."""
    import numpy as np
    import onnx

    with source.open("rb") as stream, (folder / "weights.bin").open("xb") as out:
        table = encoder_table(stream)
        weights = []

        def weight(name, transpose=False):
            shape, offset = table[name]
            values = np.memmap(stream, offset=offset, mode="r", shape=shape, dtype="<f2")
            if transpose:
                values = values.T
            tensor = onnx.TensorProto(name=name, data_type=onnx.TensorProto.FLOAT16, dims=values.shape,
                                      data_location=onnx.TensorProto.EXTERNAL)
            for key, value in (("location", "weights.bin"), ("offset", out.tell()), ("length", values.nbytes)):
                tensor.external_data.add(key=key, value=str(value))
            out.write(values.tobytes())
            weights.append(tensor)
            return name

        graph = encoder_graph(weight, weights)
    path = folder / "encoder.onnx"
    path.write_bytes(graph.SerializeToString())
    return path


def encoder_graph(weight, weights):
    """Full 30 s Whisper encoder. CT2 stores fused Q/K/V and output-first matrices."""
    from onnx import TensorProto, helper

    nodes = []

    def node(op, *inputs, domain="", **attrs):
        name = f"{op}_{len(nodes)}"
        nodes.append(helper.make_node(op, inputs, [name], name=name, domain=domain, **attrs))
        return name

    def norm(x, prefix):
        return node("LayerNormalization", x, weight(prefix + "layer_norm/gamma"),
                    weight(prefix + "layer_norm/beta"), epsilon=1e-5)

    def project(x, prefix):
        product = node("MatMul", x, weight(prefix + "weight", transpose=True))
        return node("Add", product, weight(prefix + "bias"))

    x = "audio"
    for conv, stride in (("conv1/", 1), ("conv2/", 2)):
        x = node("Conv", x, weight(conv + "weight"), weight(conv + "bias"), strides=[stride], pads=[1, 1])
        x = node("Gelu", x, domain="com.microsoft")
    x = node("Add", node("Transpose", x, perm=[0, 2, 1]), weight("position_encodings/encodings"))
    for i in range(32):
        attn = f"layer_{i}/self_attention/"
        z = node("Attention", norm(x, attn), weight(attn + "linear_0/weight", transpose=True),
                 weight(attn + "linear_0/bias"), domain="com.microsoft", num_heads=20)
        x = node("Add", x, project(z, attn + "linear_1/"))
        ffn = f"layer_{i}/ffn/"
        z = node("Gelu", project(norm(x, ffn), ffn + "linear_0/"), domain="com.microsoft")
        x = node("Add", x, project(z, ffn + "linear_1/"))
    result = norm(x, "")
    audio = helper.make_tensor_value_info("audio", TensorProto.FLOAT16, ["N", 128, 3000])
    output = helper.make_tensor_value_info(result, TensorProto.FLOAT16, ["N", 1500, 1280])
    graph = helper.make_graph(nodes, "whisper_encoder", [audio], [output], weights)
    opsets = [helper.make_opsetid("", 17), helper.make_opsetid("com.microsoft", 1)]
    return helper.make_model(graph, opset_imports=opsets, ir_version=9)


def cuda_session(source):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.enable_mem_pattern = False
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    config = {"device_id": "0", "cudnn_conv_algo_search": "HEURISTIC", "arena_extend_strategy": "kSameAsRequested"}
    with tempfile.TemporaryDirectory(prefix="edith-encoder-") as folder:
        path = export_encoder(source, Path(folder))
        session = ort.InferenceSession(str(path), options, providers=[("CUDAExecutionProvider", config)])
    if session.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("expected CUDA on device 0")
    session.disable_fallback()
    return session


class FusedEncoder:
    device_output = False

    def __init__(self, path):
        self.session = cuda_session(Path(path) / "model.bin")

    def __call__(self, features):
        import ctranslate2
        import numpy as np

        if features.ndim != 3 or features.shape[1:] != (128, 3000):
            raise ValueError("expected full Large input for each clip")
        if self.device_output:
            from device_output import encode_on_device

            return encode_on_device(self.session, features)
        encoded, = self.session.run(None, {"audio": features.astype(np.float16)})
        if encoded.shape != (len(features), 1500, 1280) or encoded.dtype != np.float16:
            raise ValueError("unexpected encoder output")
        return ctranslate2.StorageView.from_array(encoded).to_device(ctranslate2.Device.cuda)


class TrialLarge(BatchedWhisper):
    """Only the local batched pass uses the new encoder. Count even small batches."""

    def __init__(self, path, size, engine, *, adaptive=False, device_output=False):
        if engine not in ("fp16", "int8", "fused", "checked", "stable"):
            raise ValueError("unknown Large engine")
        precision = "int8_float16" if engine == "int8" else "float16"
        local = LocalWhisper(path, device="cuda", compute_type=precision)
        if not local.multilingual or local.model.model.compute_type != precision:
            raise ValueError("unexpected Large model or compute type")
        encoder = FusedEncoder(path) if engine in ("fused", "checked", "stable") else None
        self.engine = engine
        self.batches = Counter()
        self.failures = 0
        self.reference = None
        super().__init__(local, size, decoder_factory=AdaptiveDecoder if adaptive else BatchDecoder)
        try:
            if encoder:
                encoder.device_output = device_output
                # Never replace the original encoder on the shared model.
                self.pipeline.model = copy.copy(local.model)
                self.pipeline.model.encode = encoder
            if engine in ("checked", "stable"):
                self.reference = BatchedWhisper(local, size)
        except Exception:
            super().close()
            raise

    def share_device(self, student, long_reader):
        if self.engine == "stable":
            from functools import partial

            student.decoder.decode = partial(stabilize, student.decoder.decode)
            self.reference.decoder.decode = partial(paired, self.reference.decoder.decode)
        serialize_batches(self.decoder, student.decoder,
                          self.reference.decoder if self.reference else None,
                          long_reader.batch if long_reader else None)

    def _decode(self, features):
        self.batches[len(features)] += 1
        try:
            return super()._decode(features)
        except Exception:
            # The base reader can retry one clip at a time. Such a run cannot
            # count as a successful benchmark of this engine.
            self.failures += 1
            raise

    def close(self):
        super().close()
        if self.reference is not None:
            self.reference.close()
        print("Large engine", self.engine, "batch sizes including warmup", dict(self.batches), flush=True)
        if self.failures:
            raise RuntimeError(f"{self.failures} failed Large batches")
