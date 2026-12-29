"""Make hard teacher labels and frozen input features for synthetic training audio only."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from threading import BoundedSemaphore

from cascade import teacher_model
from edith_voice.cooling import Cooling
from edith_voice.rojak import Drafts
from edith_voice.speech import prepare
from score import units


def acceptable(reference, draft):
    # Keep actual teacher text, including its punctuation. Reject even one
    # changed word, number or Han character instead of editing the transcript.
    return bool(units(reference)) and units(reference) == units(draft)


def label(root, model, transducer, output):
    from burst import encode
    import numpy as np
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.feature_extractor import FeatureExtractor
    from faster_whisper.vad import collect_chunks
    from threading import Event

    source = root / "train"
    rows = json.loads((source / "labels.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    frontend = FeatureExtractor(feature_size=80)
    prep = BoundedSemaphore(2)
    cooling, stop = Cooling(0, 81, 70), Event()
    accepted, counts = [], Counter()

    def read(idx):
        with prep:
            raw, _ = encode(source / f"{idx}.wav")
        try:
            prediction = teacher(raw)
        except ValueError as exc:
            if str(exc) != "no usable local transcription":
                raise
            return ""
        return prediction.text if isinstance(prediction, Drafts) else prediction

    with closing(teacher_model(model, transducer)) as teacher, ThreadPoolExecutor(30) as pool:
        for first in range(0, len(rows), 48):
            cooling.ready(stop)
            ids = range(first, min(first + 48, len(rows)))
            for idx, text in zip(ids, pool.map(read, ids), strict=True):
                row = rows[idx]
                if not acceptable(row["reference"], text):
                    continue
                clip = prepare(encode(source / f"{idx}.wav")[0])
                chunks, _ = collect_chunks(clip.samples, clip.regions)
                if len(chunks) != 1 or not clip.regions:
                    raise ValueError("unexpected speech regions in a labelled clip")
                features = pad_or_trim(frontend(chunks[0])[..., :-1])
                np.save(output / f"{idx}.npy", features.astype(np.float16), allow_pickle=False)
                accepted.append({"id": idx, "language": row["language"], "teacher": text})
                counts["mixed" if row["mixed"] else row["language"]] += 1
            print("Labelled", ids.stop, "kept", len(accepted), dict(counts), flush=True)
    if not accepted:
        raise RuntimeError("no usable teacher labels")
    (output / "accepted.json").write_text(json.dumps(accepted, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "model", "transducer", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    label(args.corpus, args.model, args.transducer, args.out)
