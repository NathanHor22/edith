"""Calibrate on development speech, freeze routing, then score unseen scripts locally."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from threading import Event

from asr_trial import PreparedReader
from cascade import ScoredWhisper, teacher_model
from edith_voice.cooling import Cooling
from score import evaluate


def select_cutoff(refs, readings, teacher):
    # Tied scores stay together. A tie on edit count goes to the cheaper gate.
    # The half-budget applies to development only. Never drop mandatory reviews.
    if not refs or len(refs) != len(readings) or len(refs) != len(teacher):
        raise ValueError("expected matching nonempty development sets")
    candidates = {-1.0} | {float(r.score) for r in readings if -1 <= r.score <= 0}
    best = None
    for value in sorted(candidates):
        selected, count = route(readings, teacher, value)
        if count * 2 > len(refs) and value != -1.0:
            continue
        score = evaluate(refs, selected)
        key = (score["edits"], count, value)
        if best is None or key < best:
            best = key
    return best[2]


def route(readings, teacher, cutoff):
    mask = [r.needs_review(cutoff) for r in readings]
    selected = [second if review else first.text
                for review, first, second in zip(mask, readings, teacher, strict=True)]
    return selected, sum(mask)


def metrics(refs, texts):
    score = evaluate(refs, texts)
    if "phrases_checked" in score:
        score["hits"] = score.pop("phrase_hits")
        score.pop("missed_clips")
        score.pop("alternative_only")
    return score


def compare(refs, before, after):
    # Paired by utterance. Count corrections and regressions independently.
    changes = [evaluate([ref], [b])["edits"] - evaluate([ref], [a])["edits"]
               for ref, a, b in zip(refs, before, after, strict=True)]
    return dict(improved=sum(x < 0 for x in changes), worse=sum(x > 0 for x in changes),
                unchanged=changes.count(0))


def report(refs, groups, primary, teacher, cutoffs):
    predictions = {"teacher": (teacher, len(refs))}
    for name, readings in primary.items():
        predictions[name] = ([r.text for r in readings], 0)
        predictions[name + "_cascade"] = route(readings, teacher, cutoffs[name])
    result = {}
    for name, (texts, count) in predictions.items():
        scores = metrics(refs, texts)
        scores["second_pass"] = count
        scores["vs_base"] = compare(refs, predictions["base"][0], texts)
        scores["vs_base_cascade"] = compare(refs, predictions["base_cascade"][0], texts)
        scores["groups"] = {}
        for group in sorted(set(groups)):
            indices = [i for i, g in enumerate(groups) if g == group]
            scores["groups"][group] = metrics([refs[i] for i in indices], [texts[i] for i in indices])
        result[name] = scores
        print(name, {k: v for k, v in scores.items() if k != "groups"}, flush=True)
    return result


def read_teacher(teacher, audio):
    try:
        return teacher(audio)
    except ValueError as exc:
        if str(exc) != "no usable local transcription":
            raise
        return ""


def run(args):
    from burst import encode
    args.out.mkdir(parents=True, exist_ok=False)
    cooling, stop = Cooling(0, 81, 70), Event()
    with closing(teacher_model(args.teacher, args.checker)) as teacher, \
            closing(PreparedReader(ScoredWhisper(args.base), 2)) as base, \
            closing(PreparedReader(ScoredWhisper(args.student), 2)) as student, \
            ThreadPoolExecutor(30) as pool:
        for split in ("dev", "test"):
            source = args.corpus / split
            rows = json.loads((source / "labels.json").read_text(encoding="utf8"))
            refs = ["\t".join([r["reference"], *r["targets"]]) for r in rows]
            groups = ["mixed" if r["mixed"] else r["language"] for r in rows]
            if not rows:
                raise ValueError(f"empty {split} split")
            with ThreadPoolExecutor(3) as encoders:
                audio = list(encoders.map(lambda i: encode(source / f"{i}.wav")[0], range(len(rows))))
            print(split, len(rows), flush=True)
            primary = {}
            for name, model in [("base", base), ("student", student)]:
                cooling.ready(stop)
                primary[name] = list(pool.map(model, audio))
            cooling.ready(stop)
            full = list(pool.map(lambda a: read_teacher(teacher, a), audio))
            if split == "dev":
                cutoffs = {k: select_cutoff(refs, readings, full) for k, readings in primary.items()}
                print("Fixed thresholds", cutoffs, flush=True)
                (args.out / "cutoffs.json").write_text(json.dumps(cutoffs, indent=2), encoding="utf8")
            scores = report(refs, groups, primary, full, cutoffs)
            (args.out / f"{split}.json").write_text(json.dumps(scores, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "base", "student", "teacher", "checker", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    run(parser.parse_args())
