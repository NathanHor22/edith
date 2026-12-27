"""Two local readings of one question. Never splice or translate the speaker's words."""
import re
import zlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Drafts:
    text: str
    alternative: str | None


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
    return " ".join(text.casefold().strip(" .!?。？！").split())


class RojakWhisper:
    """Both decoders receive the same bytes. Only private moderation sees disagreement."""

    def __init__(self, primary, alternate):
        self.primary = primary
        self.alternate = alternate

    def __call__(self, audio):
        first = candidate(self.primary, audio)
        second = candidate(self.alternate, audio)
        if not re.search(r"\w", first):
            first, second = second, ""
        if not re.search(r"\w", first):
            raise ValueError("no usable local transcription")
        if not re.search(r"\w", second) or key(first) == key(second):
            return Drafts(first, None)
        # A Malaysian-tuned decoder sometimes translates Mandarin to English.
        # Prefer the reading that retained Chinese characters. Keep both editable.
        if re.search(r"[\u3400-\u9fff]", second) and not re.search(r"[\u3400-\u9fff]", first):
            first, second = second, first
        return Drafts(first, second)

    def close(self):
        for model in (self.primary, self.alternate):
            if hasattr(model, "close"):
                model.close()
