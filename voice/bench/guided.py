"""Optional single transcription with a second, small language detector."""
import math
from dataclasses import replace

from edith_voice.batching import BatchedWhisper
from edith_voice.worker import LocalWhisper


def language_prompts(base, language_index, primary, hints, token_id):
    """Keep the primary language unless Tiny strongly indicates Chinese."""
    prompts = []
    for ranking, hint in zip(primary, hints, strict=True):
        label, probability = hint[0]
        use_hint = label == "<|zh|>" and math.isfinite(probability) and 0.90 <= probability <= 1
        language = token_id(label if use_hint else ranking[0][0])
        if language is None:
            raise ValueError("unrecognized language token")
        current = base.copy()
        current[language_index] = language
        prompts.append(current)
    return prompts


class GuidedWhisper(BatchedWhisper):
    """Same prompt and scoring conventions as Faster-Whisper, with per-row language hints."""

    def __init__(self, path, detector, size):
        self.detector = LocalWhisper(detector, device="cuda").model
        primary = LocalWhisper(path, device="cuda")
        for model in (primary.model, self.detector):
            if not model.model.is_multilingual or model.model.n_mels != 80:
                raise ValueError("use two multilingual Whisper models with 80 mel bins")
        super().__init__(primary, size)
        self.options = replace(self.options, beam_size=1, no_repeat_ngram_size=5)
        self.failures = 0

    def _decode(self, features):
        import numpy as np

        opts, tok = self.options, self.tokenizer
        model = self.local.model
        # Each accepted badge clip has <= 2,000 real 10 ms frames. Keep two
        # seconds of context beyond the cap. Never split or combine attendees.
        batch = np.stack([row[:, :2200] for row in features])
        try:
            hints = self.detector.model.detect_language(self.detector.encode(batch))
            encoded = model.encode(batch)
            primary = model.model.detect_language(encoded)
            base = model.get_prompt(tok, previous_tokens=[], without_timestamps=True)
            prompts = language_prompts(base, base.index(tok.language), primary, hints,
                                       tok.tokenizer.token_to_id)
            results = model.model.generate(
                encoded, prompts, beam_size=opts.beam_size, patience=opts.patience,
                length_penalty=opts.length_penalty, max_length=model.max_length,
                suppress_blank=opts.suppress_blank, suppress_tokens=opts.suppress_tokens,
                return_scores=True, return_no_speech_prob=True,
                sampling_temperature=opts.temperatures[0], repetition_penalty=opts.repetition_penalty,
                no_repeat_ngram_size=opts.no_repeat_ngram_size)
            if len(results) != len(features):
                raise ValueError("expected one reading per badge")
            texts = []
            for result in results:
                tokens = result.sequences_ids[0]
                n = len(tokens)
                score = result.scores[0] * (n ** opts.length_penalty) / (n + 1)
                texts.append(tok.decode(tokens).strip()
                             if score >= -1 and result.no_speech_prob <= 0.6 else None)
            return texts
        except Exception:
            # The parent retries failed batches one clip at a time. A failed
            # batch must still invalidate a benchmark of this specific path.
            self.failures += 1
            raise

    def close(self):
        super().close()
        if self.failures:
            raise RuntimeError(f"{self.failures} guided batches failed")
