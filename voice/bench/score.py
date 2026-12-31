"""Compare local ASR drafts with reference text. Never print speech or call a provider."""
import argparse
import hashlib
import json
import re
import unicodedata
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path

from edith_voice.rojak import Drafts
from edith_voice.worker import load_model, model_arguments
from asr_trial import trial_arguments, trial_model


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


def contains(tokens, phrase):
    return any(tokens[i:i + len(phrase)] == phrase for i in range(len(tokens) - len(phrase) + 1))


def parse_reference(index, line):
    reference, *phrases = map(units, line.split("\t"))
    if not reference:
        raise ValueError(f"missing reference at clip {index}")
    if phrases and (not all(phrases) or not contains(reference, phrases[0])):
        raise ValueError(f"invalid required phrase at clip {index}")
    return reference, phrases


def joined_references(clips, sources, lines, *, count=None):
    """Recover labels for the cyclic long stress fixtures only after checking the PCM."""
    def pcm(folder, index):
        with wave.open(str(folder / f"{index}.wav"), "rb") as wav:
            frames = wav.getnframes()
            if wav.getparams()[:3] != (1, 2, 16000) or not 0 < frames <= 320000:
                raise ValueError(f"invalid 16 kHz mono PCM fixture at index {index}")
            samples = wav.readframes(frames)
            if len(samples) != frames * 2:
                raise ValueError(f"truncated fixture at index {index}")
            return samples

    if any("\t" in line for line in lines):
        raise ValueError("use sentence references without phrase columns for joined recordings")
    parts = [pcm(sources, i) for i in range(len(lines))]
    joined = []
    for i in range(len(lines) if count is None else count):
        samples = pcm(clips, i)
        words = []
        for offset in range(len(lines)):
            j = (i + offset) % len(lines)
            if not samples.startswith(parts[j]):
                break
            words.append(lines[j])
            samples = samples[len(parts[j]):]
        if samples or len(words) < 2:
            raise ValueError(f"clip {i} does not match the cyclic source recordings")
        joined.append(" ".join(words))
    return joined


def evaluate(references, readings):
    total = errors = correct = missing = checked = 0
    missed = []
    alternative_hits = []
    for index, (line, result) in enumerate(zip(references, readings, strict=True)):
        reference, phrases = parse_reference(index, line)
        candidate = units(result.text if isinstance(result, Drafts) else result or "")
        if phrases:
            checked += 1
            if not any(contains(candidate, phrase) for phrase in phrases):
                missed.append(index)
                if isinstance(result, Drafts) and result.alternative:
                    other = units(result.alternative)
                    if any(contains(other, phrase) for phrase in phrases):
                        alternative_hits.append(index)
        edits = distance(reference, candidate)
        missing += int(not candidate)
        correct += int(edits == 0)
        total += len(reference)
        errors += edits
    scores = {"clips": len(references), "exact": correct, "empty": missing,
              "edits": errors, "units": total, "mixed_error_percent": round(100 * errors / total, 2)}
    if checked:
        scores.update(phrases_checked=checked, phrase_hits=checked - len(missed), missed_clips=missed,
                      alternative_only=alternative_hits)
    return scores


def student_references(clips):
    """The corpus builder assigns a numbered WAV to each row in file order."""
    rows = json.loads((clips / "labels.json").read_text(encoding="utf-8"))
    return ["\t".join([r["reference"], *r["targets"]]) for r in rows]


def burst_references(clips, source, count, joined_from=None):
    # A packed dataset ships its labels beside the audio. Accidentally
    # selecting another 500-file folder would still pass a count check.
    if joined_from is None and (source.parent / "0.wav").is_file() and not source.parent.samefile(clips):
        raise ValueError("the references belong to a different audio directory")
    lines = source.read_text(encoding="utf-8-sig").splitlines()
    if not lines:
        raise ValueError("empty reference file")
    for i, line in enumerate(lines):
        parse_reference(i, line)
    if joined_from is not None:
        return joined_references(clips, joined_from, lines, count=count)
    if len(lines) != count:
        raise ValueError("expected one reference per badge")
    return lines


def score_burst(references, rows):
    """Use the final private draft of badge N for fixture N, regardless of arrival order."""
    by_device = dict(rows)
    keys = [f"badge-{i}" for i in range(len(references))]
    if len(rows) != len(keys) or set(by_device) != set(keys):
        raise ValueError("missing, duplicate or unexpected draft")
    result = evaluate(references, [by_device[device] for device in keys])
    if "phrases_checked" in result:
        result.pop("missed_clips")
        result.pop("alternative_only")
    return result


def compare_wording(references, rows, *, save=None, compare=None):
    """Only for synthetic fixtures, after score_burst verified the device IDs."""
    def digest(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()

    by_device = dict(rows)
    scores = []
    for i, line in enumerate(references):
        draft = by_device[f"badge-{i}"]
        result = evaluate([line], [draft])
        scores.append([result["edits"], result.get("phrase_hits", 0), digest(units(draft))])
    control = {"references": digest(references), "scores": scores}
    if save is not None:
        with save.open("x", encoding="utf-8") as output:
            json.dump(control, output)
        return
    baseline = json.loads(compare.read_text(encoding="utf-8"))
    if baseline["references"] != control["references"]:
        raise ValueError("different synthetic references or badge order")
    changes = {"worse_edits": [], "lost_phrases": [], "changed_words": []}
    for i, (old, new) in enumerate(zip(baseline["scores"], scores, strict=True)):
        if new[0] > old[0]:
            changes["worse_edits"].append(i)
        if new[1] < old[1]:
            changes["lost_phrases"].append(i)
        if new[2] != old[2]:
            changes["changed_words"].append(i)
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser)
    trial_arguments(parser)
    parser.add_argument("--clips", type=Path, required=True)
    parser.add_argument("--joined-from", type=Path,
                        help="verify and score one long cyclic recording per original sentence WAV")
    parser.add_argument("--wav", action="store_true", help="score the original PCM WAV as the badge sends it")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--references", type=Path,
                        help="UTF-8, one line per WAV from 0.wav. Optional tab columns: required phrase, variants")
    source.add_argument("--student-labels", action="store_true",
                        help="read references and phrase variants from the synthetic split's labels.json")
    args = parser.parse_args()
    lines = (student_references(args.clips) if args.student_labels
             else args.references.read_text(encoding="utf-8-sig").splitlines())
    if not lines:
        parser.error("expected one nonempty reference per clip")
    try:
        for index, line in enumerate(lines):
            parse_reference(index, line)
        if args.joined_from:
            lines = joined_references(args.clips, args.joined_from, lines)
    except (ValueError, OSError, wave.Error, EOFError) as error:
        parser.error(str(error))
    if any(not (args.clips / f"{i}.wav").is_file() for i in range(len(lines))):
        parser.error("each reference needs its own numbered WAV file")
    from burst import encode

    model = trial_model(parser, args, load_model)
    previews = [""] * len(lines)

    def transcribe(i):
        def first(text):
            previews[i] = text

        data, _ = encode(args.clips / f"{i}.wav", raw=args.wav)
        try:
            if args.progressive:
                return model(data, preview=first)
            return model(data)
        except ValueError as error:
            if str(error) == "no usable local transcription":
                return ""
            raise

    with closing(model) if hasattr(model, "close") else nullcontext(), ThreadPoolExecutor(args.workers) as pool:
        results = pool.map(transcribe, range(len(lines)))
        if args.progressive:
            readings = list(results)
            completed = [result.text if isinstance(result, Drafts) else result for result in readings]
            final = evaluate(lines, readings)
            final["changed_since_preview"] = sum(
                1 for first, last in zip(previews, completed, strict=True)
                if first and units(first) != units(last)
            )
            print("First reading", evaluate(lines, previews))
            print("Completed draft", final)
        else:
            print(evaluate(lines, results))


if __name__ == "__main__":
    main()
