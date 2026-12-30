"""Compare short-question policies using the same three independent local readings."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event

from edith_voice.batching import BatchedWhisper
from edith_voice.cooling import Cooling
from edith_voice.malaysian import MalaysianTransducer
from edith_voice.rojak import candidate
from edith_voice.worker import LocalWhisper
from evaluate_student import compare
from scicom_gpu import prepare_features
from score import evaluate, student_references
from short_gate import CUTOFF, STRICT_CUTOFF, ShortStudent, combine, decide, preserve


def route(items, cutoff=CUTOFF, *, agreement=False, preserve_switches=False):
    drafts, counts = [], Counter()
    for cpu, student, full in items:
        choice = preserve(cpu, student) if preserve_switches else decide(cpu, student, cutoff, agreement=agreement)
        counts[choice] += 1
        if choice == "han":
            drafts.append(cpu)
        elif choice in ("accepted", "mixed"):
            drafts.append(student.text)
        else:
            drafts.append(full)
    return drafts, counts


def calibrate(refs, items):
    """Use only development speech. Prefer fewer calls, then a stricter cutoff."""
    if not refs or len(refs) != len(items):
        raise ValueError("expected matching development recordings and references")
    options = []
    for step in range(21):
        cutoff = -step / 20
        drafts, counts = route(items, cutoff)
        reviews = counts["missing"] + counts["uncertain"]
        options.append((evaluate(refs, drafts)["edits"], reviews, -cutoff))
    return -min(options)[2]


def contrast_hits(metrics):
    """Each of four languages/mixes has four names, four numbers, four negatives."""
    if metrics.get("phrases_checked") != 48 or metrics["clips"] != 48:
        raise ValueError("expected 48 marked Phase 9 questions")
    hits = dict(names=16, numbers=16, negatives=16)
    for index in metrics["missed_clips"]:
        hits[("names", "numbers", "negatives")[index % 12 // 4]] -= 1
    return hits


def report(refs, items, *, contrast=False):
    original = [full for _, _, full in items]
    baseline = evaluate(refs, original)
    print("Original pair", baseline)
    if contrast:
        print("Phrase hits", contrast_hits(baseline))
    for name, options in [("Confidence", {}), ("Agreement", {"agreement": True}),
                          ("Strict", {"cutoff": STRICT_CUTOFF}), ("Preserve", {"preserve_switches": True})]:
        drafts, counts = route(items, **options)
        metrics = evaluate(refs, drafts)
        before = set(baseline.get("missed_clips", []))
        after = set(metrics.get("missed_clips", []))
        print(name, metrics, dict(counts), compare(refs, original, drafts),
              "Newly missed phrase indexes", sorted(after - before),
              "Recovered phrase indexes", sorted(before - after))
        if contrast:
            print("Phrase hits", contrast_hits(metrics))


def run(args):
    from burst import encode
    from edith_voice.speech import Speech

    folder = args.corpus / args.split
    refs = student_references(folder)
    cool, stop = Cooling(0, 81, 70), Event()

    def prepare(index):
        audio, _ = encode(folder / f"{index}.wav")
        clip = prepare_features(audio, route_short=True)
        if not isinstance(clip, Speech):
            raise ValueError("use the regular scorer for clips with eight seconds of speech or more")
        return clip

    with ThreadPoolExecutor(3) as pool:
        clips = list(pool.map(prepare, range(len(refs))))
    reader = MalaysianTransducer(args.checker, 3)
    with ThreadPoolExecutor(3) as pool:
        cpu = list(pool.map(lambda clip: candidate(reader, clip), clips))

    def read(model):
        results = []
        with closing(model), ThreadPoolExecutor(24) as pool:
            for start in range(0, len(clips), 24):
                cool.ready(stop)
                results.extend(pool.map(model, clips[start:start + 24]))
        return results

    fast = read(ShortStudent(args.student))
    large = read(BatchedWhisper(LocalWhisper(args.teacher, device="cuda"), 12))
    full = [combine(lambda _: text, other, None).text for text, other in zip(large, cpu, strict=True)]
    items = list(zip(cpu, fast, full, strict=True))
    if args.split == "dev":
        print("Development cutoff", calibrate(refs, items))
    report(refs, items, contrast=args.split in ("contrast", "final"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "teacher", "checker", "student"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--split", choices=("dev", "test", "challenge", "contrast", "final"), required=True)
    run(parser.parse_args())
