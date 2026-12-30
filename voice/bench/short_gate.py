"""Short speech only. Keep the full paired reader available on this PC."""
from collections import Counter
from dataclasses import replace
import math
import re
from threading import Lock

from cascade import Reading
from edith_voice.batching import BatchedWhisper
from edith_voice.rojak import RojakWhisper, candidate, key
from edith_voice.worker import LocalWhisper


FRAMES = 1000
TOKEN_LIMIT = 72
CUTOFF = -0.15


def decide(cpu, student, cutoff=CUTOFF, *, agreement=False):
    """No labels, request IDs, queue depth or language metadata in this decision."""
    if not any(c.isalnum() for c in cpu):
        return "missing"
    if re.search(r"[\u3400-\u9fff]", cpu):
        return "han"
    if student is None:
        return "student"
    if (student.needs_review(cutoff) or student.score > 0
            or not any(c.isalnum() for c in student.text)):
        return "uncertain"
    if agreement and key(cpu) != key(student.text):
        return "disagree"
    return "accepted"


class ShortStudent(BatchedWhisper):
    """One bounded local decode. Any unusable result goes to the original pair."""

    def __init__(self, path):
        super().__init__(LocalWhisper(path, device="cuda"), 24)
        self.options = replace(self.options, beam_size=1, max_new_tokens=TOKEN_LIMIT)

    def _decode(self, features):
        import numpy as np

        _, rows = self.pipeline.generate_segment_batched(np.stack(features), self.tokenizer, self.options)
        results = []
        for row in rows:
            length = len(row["tokens"])
            if not 0 < length < TOKEN_LIMIT or not 0 <= row["no_speech_prob"] <= 0.6:
                results.append(Reading("", -math.inf))
            else:
                results.append(Reading(self.tokenizer.decode(row["tokens"]).strip(), row["avg_logprob"]))
        return results

    def __call__(self, clip):
        from faster_whisper.audio import pad_or_trim
        from faster_whisper.vad import collect_chunks

        chunks, _ = collect_chunks(clip.samples, clip.regions)
        if len(chunks) != 1 or not 0 < len(chunks[0]) <= FRAMES * 160:
            return Reading("", -math.inf)
        features = self.local.model.feature_extractor(chunks[0])[..., :-1]
        if features.shape[-1] > FRAMES:
            return Reading("", -math.inf)
        return self.decoder(pad_or_trim(features, length=FRAMES))


def combine(primary, cpu, clip):
    # Reuse this clip's CPU reading and the venue's alternative/selection policy.
    # The temporary wrapper owns no threads and must not close the shared reader.
    return RojakWhisper(primary, lambda _: cpu)(clip)


class ShortGate:
    def __init__(self, pair, student, *, agreement=False):
        self.pair, self.student = pair, student
        self.agreement = agreement
        self.lock = Lock()
        self.counts = Counter()

    def __call__(self, clip):
        cpu = candidate(self.pair.alternate, clip)
        choice = decide(cpu, None)
        if choice == "student":
            reading = self.student(clip)
            choice = decide(cpu, reading, agreement=self.agreement)
        with self.lock:
            self.counts[choice] += 1
        if choice == "han":
            return cpu
        if choice == "accepted":
            return combine(lambda _: reading.text, cpu, clip)
        return combine(self.pair.primary, cpu, clip)

    def close(self):
        self.student.close()
        print("Short speech routes", dict(self.counts), flush=True)
