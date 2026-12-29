"""Local-only inference experiment shared by the accuracy and load benchmarks."""
from dataclasses import dataclass, replace
import math
from threading import Lock
import zlib

from edith_voice.batching import BatchedWhisper
from edith_voice.worker import LocalWhisper, local_model


@dataclass(frozen=True)
class Reading:
    text: str
    score: float

    def needs_review(self, cutoff):
        raw = self.text.strip().encode()
        return (not raw or not math.isfinite(self.score) or self.score < cutoff
                or len(raw) > 3 * len(zlib.compress(raw)))


class ScoredWhisper(BatchedWhisper):
    """Keep the score already computed for each clip. Preserve the normal retry."""

    def __init__(self, path, size=24):
        super().__init__(LocalWhisper(path, device="cuda"), size)
        self.options = replace(self.options, beam_size=1)

    def _decode(self, features):
        import numpy as np
        _, rows = self.pipeline.generate_segment_batched(np.stack(features), self.tokenizer, self.options)
        results = []
        for row in rows:
            text = self.tokenizer.decode(row["tokens"]).strip()
            score = row["avg_logprob"]
            results.append(Reading(text, score) if text and score >= -1
                           and row["no_speech_prob"] <= 0.6 else None)
        return results

    def __call__(self, audio):
        result = super().__call__(audio)
        # Single-clip retries have no comparable batch confidence score.
        return result if isinstance(result, Reading) else Reading(result, -math.inf)


def teacher_model(model, transducer):
    return local_model(model, device="cuda", workers=30, batch_size=24,
                       transducer_path=transducer, cpu_slots=3, progressive=True)


class Cascade:
    def __init__(self, first, teacher, cutoff):
        if not math.isfinite(cutoff):
            raise ValueError("expected a finite confidence threshold")
        self.first, self.teacher, self.cutoff = first, teacher, cutoff
        self.lock = Lock()
        self.calls = self.reviews = 0

    def __call__(self, audio):
        draft = self.first(audio)
        review = draft.needs_review(self.cutoff)
        with self.lock:
            self.calls += 1
            self.reviews += int(review)
        return self.teacher(audio) if review else draft.text

    def warm(self, audio):
        self.first(audio)
        return self.teacher(audio)

    def close(self):
        try:
            self.first.close()
        finally:
            self.teacher.close()
        print(f"Second pass {self.reviews}/{self.calls}", flush=True)
