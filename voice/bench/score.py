"""Compare local ASR drafts with reference text. Never print speech or call a provider."""
import argparse
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path

from edith_voice.rojak import Drafts
from edith_voice.worker import load_model, model_arguments


def units(text):
    # Count Han characters separately even when written without spaces.
    normalized = unicodedata.normalize("NFKC", text).casefold()
    spaced = re.sub(r"([\u3400-\u9fff])", r" \1 ", normalized)
    return re.findall(r"[+\-−]?\d+(?:[.,]\d+)*|[^\W_]+", spaced)


def distance(ref, draft):
    previous = list(range(len(draft) + 1))
    for i, expected in enumerate(ref, 1):
        current = [i]
        for j, actual in enumerate(draft, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + int(expected != actual)))
        previous = current
    return previous[-1]


def evaluate(references, readings):
    total = errors = correct = missing = 0
    for expected, result in zip(references, readings, strict=True):
        reference = units(expected)
        if not reference:
            raise ValueError("each line needs a nonempty reference")
        candidate = units(result.text if isinstance(result, Drafts) else result or "")
        edits = distance(reference, candidate)
        missing += int(not candidate)
        correct += int(edits == 0)
        total += len(reference)
        errors += edits
    return {"clips": len(references), "exact": correct, "empty": missing,
            "edits": errors, "units": total, "mixed_error_percent": round(100 * errors / total, 2)}


def main():
    from burst import encode

    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser)
    parser.add_argument("--clips", type=Path, required=True)
    parser.add_argument("--wav", action="store_true", help="score the original PCM WAV as the badge sends it")
    parser.add_argument("--references", type=Path, required=True,
                        help="UTF-8, one line per numbered WAV starting at 0.wav")
    args = parser.parse_args()
    lines = args.references.read_text(encoding="utf-8-sig").splitlines()
    if not lines or any(not units(line) for line in lines):
        parser.error("expected one nonempty reference per clip")
    if any(not (args.clips / f"{i}.wav").is_file() for i in range(len(lines))):
        parser.error("each reference needs its own numbered WAV file")
    model = load_model(args)

    def transcribe(i):
        data, _ = encode(args.clips / f"{i}.wav", raw=args.wav)
        try:
            return model(data)
        except ValueError as error:
            if str(error) == "no usable local transcription":
                return ""
            raise

    with closing(model) if hasattr(model, "close") else nullcontext(), ThreadPoolExecutor(args.workers) as pool:
        print(evaluate(lines, pool.map(transcribe, range(len(lines)))))


if __name__ == "__main__":
    main()
