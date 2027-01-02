"""Optional batched GPU decoding of independent 20-second questions."""
import time
from concurrent.futures import Future
from queue import Empty, Queue
from threading import Lock, Thread

from .speech import badge_samples, for_reader


class BatchDecoder:
    """Coalesce independent requests. Never join waveforms or reuse prompts."""

    def __init__(self, decode, size, *, wait=None):
        if not 2 <= size <= 32:
            raise ValueError("choose a batch size from 2 to 32")
        self.decode, self.size, self.wait = decode, size, wait
        self.queue = Queue()
        self.lock = Lock()
        self.closed = False
        self.thread = Thread(target=self._run, name="edith-decode", daemon=True)
        self.thread.start()

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.queue.put(None)
        self.thread.join()

    def __call__(self, features):
        future = Future()
        with self.lock:
            if self.closed:
                raise RuntimeError("decoder closed")
            self.queue.put((features, future))
        return future.result()

    def submit_whisper(self, features):
        from faster_whisper.audio import pad_or_trim

        return self(pad_or_trim(features))

    def _run(self):
        last = 0.0
        while True:
            first = self.queue.get()
            if first is None:
                return
            group = [first]
            # Let the first two attendees through promptly after an idle spell.
            # Once the queue is moving, fill batches to their configured size.
            idle = time.monotonic() - last >= 0.5
            limit = 2 if idle else self.size
            delay = self.wait if self.wait is not None else (.008 if idle else .024)
            until = time.monotonic() + delay
            while len(group) < limit:
                try:
                    item = self.queue.get(timeout=max(0, until - time.monotonic()))
                except Empty:
                    break
                if item is None:
                    self.queue.put(None)
                    break
                group.append(item)
            try:
                texts = self.decode([features for features, _ in group])
                if len(texts) != len(group):
                    raise ValueError("mismatched model result count")
            except Exception as error:
                for _, future in group:
                    future.set_exception(error)
            else:
                for (_, future), text in zip(group, texts):
                    future.set_result(text)
            last = time.monotonic()


class BatchedWhisper:
    def __init__(self, local, size, *, decoder_factory=BatchDecoder):
        import numpy as np
        from faster_whisper import BatchedInferencePipeline
        from faster_whisper.tokenizer import Tokenizer

        self.local = local
        multilingual = local.model.model.is_multilingual
        self.multilingual = multilingual
        self.pipeline = BatchedInferencePipeline(local.model)
        self.tokenizer = Tokenizer(local.model.hf_tokenizer, multilingual, task="transcribe", language="en")
        # The initial token supplies the prompt shape. Faster-Whisper replaces
        # the language token independently for each item before generation.
        _, info = self.pipeline.transcribe(np.zeros(16000, dtype=np.float32), language="en",
                                           task="transcribe", multilingual=multilingual,
                                           vad_filter=False, without_timestamps=True)
        self.options = info.transcription_options
        self.decoder = decoder_factory(self._decode, size)

    def close(self):
        self.decoder.close()

    def transcribe_long(self, audio):
        """Decode a longer stage question without truncating it to one feature window."""
        return self.local(audio)

    def _decode(self, features):
        import numpy as np
        _, rows = self.pipeline.generate_segment_batched(np.stack(features), self.tokenizer, self.options)
        return [self.tokenizer.decode(row["tokens"]).strip()
                if row["avg_logprob"] >= -1 and row["no_speech_prob"] <= 0.6 else None
                for row in rows]

    def transcribe_pcm(self, pcm):
        from faster_whisper.vad import get_speech_timestamps

        samples = badge_samples(pcm)
        if len(samples) > 20 * 16000:
            return self.local.transcribe_samples(samples)
        return self._short(samples, get_speech_timestamps(samples),
                           lambda: self.local.transcribe_samples(samples))

    def __call__(self, audio):
        clip = for_reader(audio)
        return self._short(clip.samples, clip.regions, lambda: self.local(clip.audio))

    def _short(self, samples, regions, fallback):
        from faster_whisper.vad import collect_chunks

        if not regions:
            return ""
        chunks, _ = collect_chunks(samples, regions)
        if len(chunks) != 1:
            return fallback()
        features = self.local.model.feature_extractor(chunks[0])[..., :-1]
        try:
            text = self.decoder.submit_whisper(features)
        except Exception:
            # A collective decode failure must not trigger a batch of cloud uploads.
            text = None
        return text or fallback()
