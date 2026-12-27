"""Offline Malaysian transducer as a bounded CPU companion to GPU Whisper."""
import io
from pathlib import Path
from queue import SimpleQueue


class MalaysianTransducer:
    def __init__(self, directory, slots):
        if not 1 <= slots <= 8:
            raise ValueError("select one to eight CPU readers")
        root = Path(directory)
        paths = {name: str(root / f"{name}.int8.onnx") for name in ("encoder", "decoder", "joiner")}
        paths["tokens"] = str(root / "tokens.txt")
        if not all(Path(name).is_file() for name in paths.values()):
            raise ValueError("expected a local Tiny Malaysian STT Transducer bundle")
        try:
            from sherpa_onnx import OfflineRecognizer
        except ImportError as error:
            raise ValueError("install the malaysian extra to use --transducer") from error
        # Keep one session per slot so unrelated badge requests never share
        # recognition state. Model files are read only when loading the worker.
        self.available = SimpleQueue()
        for _ in range(slots):
            self.available.put(OfflineRecognizer.from_transducer(
                **paths, num_threads=1, feature_dim=80, sample_rate=16000))

    def __call__(self, audio):
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import get_speech_timestamps

        samples = decode_audio(io.BytesIO(audio), sampling_rate=16000)
        if len(samples) > 320000:
            raise ValueError("clip exceeds 20 seconds")
        speech = get_speech_timestamps(samples)
        if not speech:
            return ""
        # Keep pauses and language switches intact. Add 200 ms at both ends.
        signal = samples[max(0, speech[0]["start"] - 3200):speech[-1]["end"] + 3200]
        recognizer = self.available.get()
        try:
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, signal)
            recognizer.decode_stream(stream)
            return stream.result.text
        finally:
            self.available.put(recognizer)
