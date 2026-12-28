"""Two local readings of one question. Never splice or translate the speaker's words."""
import re
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import BoundedSemaphore, Lock


@dataclass(frozen=True)
class Drafts:
    text: str
    alternative: str | None
    missing: str | None = None


def candidate(model, audio):
    try:
        value = model(audio)
    except Exception:
        return ""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    raw = text.encode()
    # Repeated fillers can occupy an entire decoded sequence after a switch.
    # Use the other draft rather than displaying a long decoding loop.
    if len(raw) > 3 * len(zlib.compress(raw)):
        return ""
    return text


def key(text):
    # Preserve decimals, negatives, slash-separated alternatives and units.
    return " ".join(text.casefold().rstrip(" .!?。？！").split())


class RojakWhisper:
    """Both decoders receive the same bytes. Only private moderation sees disagreement."""

    def __init__(self, primary, alternate, *, parallel_slots=0, progressive=False):
        self.primary = primary
        self.alternate = alternate
        self.progressive = progressive
        # Avoid dozens of Opus decoders competing before the first pair
        # of clips can reach the readers. No slot is held during inference.
        self.preparing = BoundedSemaphore(2) if progressive else None
        self.pool = ThreadPoolExecutor(max_workers=parallel_slots) if parallel_slots else None

    def __call__(self, audio, *, preview=None):
        if self.preparing is not None:
            from .speech import prepare
            with self.preparing:
                audio = prepare(audio)
        # Only the first usable reading can preview. Always wait for both
        # before choosing the editable draft, regardless of completion order.
        lock = Lock()

        def read(model):
            nonlocal preview
            text = candidate(model, audio)
            if preview and re.search(r"\w", text):
                with lock:
                    notify, preview = preview, None
                if notify:
                    notify(text)
            return text

        pending = self.pool.submit(read, self.alternate) if self.pool else None
        first = read(self.primary)
        second = pending.result() if pending else read(self.alternate)
        if not re.search(r"\w", first):
            if re.search(r"\w", second):
                return Drafts(second, None, missing="primary")
            raise ValueError("no usable local transcription")
        if not re.search(r"\w", second):
            return Drafts(first, None, missing="alternate")
        if key(first) == key(second):
            return Drafts(first, None)
        # A Malaysian-tuned decoder sometimes translates Mandarin to English.
        # Prefer the reading that retained Chinese characters. Keep both editable.
        if re.search(r"[\u3400-\u9fff]", second) and not re.search(r"[\u3400-\u9fff]", first):
            first, second = second, first
        return Drafts(first, second)

    def close(self):
        if self.pool:
            self.pool.shutdown()
        for model in (self.primary, self.alternate):
            if hasattr(model, "close"):
                model.close()
