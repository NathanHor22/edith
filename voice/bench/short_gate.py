"""Short speech only. Keep the full paired reader available on this PC."""
from collections import Counter
from dataclasses import replace
import math
import re
from threading import Lock

from cascade import Reading
from edith_voice.batching import BatchedWhisper
from edith_voice.rojak import Drafts, RojakWhisper, candidate, key
from edith_voice.worker import LocalWhisper


FRAMES = 1000
TOKEN_LIMIT = 72
CUTOFF = -0.15
# Phase 9. Even two matching drafts can miss the same name.
STRICT_CUTOFF = -0.05
MIXED_CUTOFF = -0.10
HAN = re.compile(r"[\u3400-\u9fff]")
LATIN = re.compile(r"[A-Za-z]+")
SENSITIVE = re.compile(
    r"\d|[$€£%]|n['’]t\b|\b(?:only|without|no|not|cannot|never|tak|bukan|tidak|tanpa|"
    r"sahaja|jangan|belum)\b", re.I)


def decide(cpu, student, cutoff=CUTOFF, *, agreement=False):
    """No labels, request IDs, queue depth or language metadata in this decision."""
    if not any(c.isalnum() for c in cpu):
        return "missing"
    if HAN.search(cpu):
        return "han"
    if student is None:
        return "student"
    if (student.needs_review(cutoff) or student.score > 0
            or not any(c.isalnum() for c in student.text)):
        return "uncertain"
    if agreement and key(cpu) != key(student.text):
        return "disagree"
    return "accepted"


def preserve(cpu, student):
    """Read both fast drafts. Prefer a complete language switch to a translation."""
    has_han = bool(HAN.search(cpu))
    fallback = "han" if has_han else "uncertain"
    text = student.text
    if (student.needs_review(MIXED_CUTOFF) or student.score > 0
            or not any(c.isalnum() for c in text)):
        return fallback
    # Require evidence on both sides of a switch. A single initial or
    # isolated character is not enough. Keep the other draft for inspection.
    words = len(LATIN.findall(text))
    if words >= 2 and len(HAN.findall(text)) >= 2 and not SENSITIVE.search(cpu):
        previous = len(LATIN.findall(cpu))
        if not has_han or previous < 2 or (student.score >= STRICT_CUTOFF and words > previous):
            return "mixed"
    if has_han:
        return "han"
    if student.score < STRICT_CUTOFF or HAN.search(text):
        return "uncertain"
    if SENSITIVE.search(cpu) or SENSITIVE.search(text):
        return "sensitive"
    # Permit a missing prefix or suffix, never a substitution inside a word.
    other = re.findall(r"\w+", cpu.casefold())
    tokens = re.findall(r"\w+", text.casefold())
    if not other:
        return "missing"
    if any(tokens[i:i + len(other)] == other for i in range(len(tokens) - len(other) + 1)):
        return "accepted"
    return "disagree"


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


def lost_clause(student, large):
    """Flag a Latin-script clause that shares no complete words with Large."""
    heard = set(LATIN.findall(large.casefold()))
    for clause in re.split(r"[?!.。？！]", student.casefold()):
        words = LATIN.findall(clause)
        if len(words) >= 3 and not heard.intersection(words):
            return True
    return False


class ShortGate:
    def __init__(self, pair, student, *, agreement=False, cutoff=CUTOFF, preserve_switches=False,
                 skip_redundant=False, reference=None):
        self.pair, self.student = pair, student
        self.agreement = agreement
        self.cutoff = cutoff
        self.preserve_switches = preserve_switches
        self.skip_redundant = skip_redundant
        self.reference = reference
        self.lock = Lock()
        self.counts = Counter()

    def __call__(self, clip):
        cpu = candidate(self.pair.alternate, clip)
        reading = None
        if self.preserve_switches and self.skip_redundant and SENSITIVE.search(cpu):
            # A CPU cue blocks both mixed and accepted in preserve(). A Han
            # reading wins unconditionally, otherwise Large must run.
            choice = "skip_han" if HAN.search(cpu) else "skip_large"
        elif self.preserve_switches:
            reading = self.student(clip)
            choice = preserve(cpu, reading)
        else:
            choice = decide(cpu, None)
            if choice == "student":
                reading = self.student(clip)
                choice = decide(cpu, reading, self.cutoff, agreement=self.agreement)
        with self.lock:
            self.counts[choice] += 1
        if choice in ("han", "skip_han"):
            return cpu
        if choice == "mixed":
            return Drafts(reading.text, cpu or None, missing=None if cpu else "alternate")
        if choice == "accepted":
            return combine(lambda _: reading.text, cpu, clip)
        draft = combine(self.pair.primary, cpu, clip)
        if self.reference is not None and reading and lost_clause(reading.text, draft.text):
            with self.lock:
                self.counts["retry"] += 1
            text = candidate(self.reference, clip)
            if any(c.isalnum() for c in text):
                return combine(lambda _: text, cpu, clip)
        return draft

    def close(self):
        self.student.close()
        print("Short speech routes", dict(self.counts), flush=True)
