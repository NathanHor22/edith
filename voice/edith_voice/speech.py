"""Prepare one already validated badge clip for both local readers."""
from __future__ import annotations

from dataclasses import dataclass
import io
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


@dataclass(frozen=True)
class Speech:
    audio: bytes
    samples: np.ndarray
    regions: list[dict[str, int]]


def for_reader(audio):
    """Keep the original decoder for callers without shared preparation."""
    if isinstance(audio, Speech):
        return audio
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import get_speech_timestamps

    samples = decode_audio(io.BytesIO(audio), sampling_rate=16000)
    if len(samples) > 320000:
        raise ValueError("clip exceeds 20 seconds")
    return Speech(audio, samples, get_speech_timestamps(samples))


def pcm(audio):
    """Match the existing mono PCM16 conversion without forcing process-wide GC."""
    import av
    import numpy as np

    with av.open(io.BytesIO(audio), "r") as source:
        fifo = av.AudioFifo()
        for frame in source.decode(audio=0):
            if frame.sample_rate not in (16000, 48000) or frame.layout.nb_channels != 1:
                raise ValueError("expected mono badge audio")
            if fifo.samples + frame.samples > frame.sample_rate * 20:
                raise ValueError("clip exceeds 20 seconds")
            frame.pts = None
            fifo.write(frame)
        if not fifo.samples:
            raise ValueError("empty badge audio")
        convert = av.AudioResampler(format="s16", layout="mono", rate=16000)
        frames = convert.resample(fifo.read()) + convert.resample(None)
        samples = np.concatenate([frame.to_ndarray().ravel() for frame in frames])
        return samples.astype(np.float32) / 32768.0


def prepare(audio):
    from faster_whisper.vad import get_speech_timestamps

    samples = pcm(audio)
    return Speech(audio, samples, get_speech_timestamps(samples))
