"""Prepare a small, attributed FLEURS diagnostic outside the checkout."""
import argparse
import csv
import io
import itertools
from pathlib import Path
import tarfile
from urllib.request import urlopen
import wave

REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
URL = f"https://huggingface.co/datasets/google/fleurs/resolve/{REVISION}/data"
LANGUAGES = ("ms_my", "cmn_hans_cn", "en_us")
RATE = 16000
LIMIT = 20 * RATE
GAP = RATE // 5


def write_clip(folder, index, pcm):
    with wave.open(str(folder / f"{index}.wav"), "wb") as clip:
        clip.setparams((1, 2, RATE, 0, "NONE", ""))
        clip.writeframes(pcm)


def fetch(root, language, split, count):
    import av

    folder = root / split / language
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / "refs.txt"
    if destination.exists():
        raise FileExistsError(destination)
    base = f"{URL}/{language}"
    with urlopen(f"{base}/{split}.tsv", timeout=45) as response:
        lines = response.read().decode("utf8").splitlines()
        labels = {row[1]: row for row in csv.reader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)}
    seen, texts = set(), []
    # Only stream the first eligible distinct sentences. Never extract archive paths.
    with urlopen(f"{base}/audio/{split}.tar.gz", timeout=60) as source, \
            tarfile.open(fileobj=source, mode="r|gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            row = labels[Path(member.name).name]
            if row[0] in seen or int(row[5]) > LIMIT:
                continue
            with av.open(io.BytesIO(archive.extractfile(member).read())) as audio:
                convert = av.AudioResampler(format="s16", layout="mono", rate=RATE)
                pcm = b"".join(f.to_ndarray().tobytes() for a in audio.decode(audio=0)
                               for f in convert.resample(a))
                pcm += b"".join(f.to_ndarray().tobytes() for f in convert.resample(None))
            if not 0 < len(pcm) <= LIMIT * 2:
                continue
            write_clip(folder, len(texts), pcm)
            texts.append(row[2])
            seen.add(row[0])
            if len(texts) == count:
                break
    if len(texts) != count:
        raise ValueError("incomplete FLEURS subset")
    destination.write_text("\n".join(texts) + "\n", encoding="utf8")


def read_clips(folder):
    import numpy as np

    texts = (folder / "refs.txt").read_text(encoding="utf8").splitlines()
    for i, text in enumerate(texts):
        with wave.open(str(folder / f"{i}.wav"), "rb") as clip:
            if clip.getparams()[:3] != (1, 2, RATE) or not 0 < clip.getnframes() <= LIMIT:
                raise ValueError("expected 16 kHz mono PCM16 within 20 seconds")
            pcm = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2")
        yield pcm, text


def pairs(clips):
    """Four distinct pairs in each direction. Keep whole sentences and the pause."""
    for first, second in itertools.permutations(LANGUAGES, 2):
        candidates = ((x, y) for x, y in itertools.product(clips[first], clips[second])
                      if 16 * RATE <= len(x[0]) + GAP + len(y[0]) <= LIMIT)
        used = set()
        for x, y in candidates:
            if x[1] in used or y[1] in used:
                continue
            used.update((x[1], y[1]))
            yield x, y
            if len(used) == 8:
                break
        if len(used) != 8:
            raise ValueError("insufficient distinct full-length pairs")


def mix(signal, voices, db=12):
    import numpy as np

    def rms(x):
        return np.sqrt(np.mean(x ** 2))

    target = signal.astype(np.float64)
    noise = sum(v.astype(np.float64) for v in voices)
    if rms(noise) == 0 or rms(target) == 0:
        raise ValueError("cannot mix silent audio")
    result = target + noise * (rms(target) / rms(noise) * 10 ** (-db / 20))
    result *= min(1, 32000 / np.max(np.abs(result)))
    return np.rint(result).astype("<i2")


def build(root, out, *, burst=False):
    import numpy as np

    clean = {lang: list(read_clips(root / "test" / lang)) for lang in LANGUAGES}
    background = [np.concatenate([pcm for pcm, _ in read_clips(root / "dev" / lang)])
                  for lang in LANGUAGES]
    rows = {name: [] for name in ("clean", "switch", "crowd")}
    for clips in clean.values():
        rows["clean"].extend(clips)
    for i, ((a, left), (b, right)) in enumerate(pairs(clean)):
        speech = np.concatenate([a, np.zeros(GAP, dtype="<i2"), b])
        voices = [np.roll(v, (i * 7 + j) * RATE)[:len(speech)] for j, v in enumerate(background)]
        text = left + " " + right
        rows["switch"].append((speech, text))
        rows["crowd"].append((mix(speech, voices), text))
    if burst:
        rows["load"] = list(itertools.islice(itertools.cycle(rows["switch"]), 500))
    out.mkdir(parents=True, exist_ok=False)
    for name, samples in rows.items():
        folder = out / name
        folder.mkdir()
        for i, (pcm, _) in enumerate(samples):
            write_clip(folder, i, pcm.tobytes())
        (folder / "refs.txt").write_text("".join(text + "\n" for _, text in samples), encoding="utf8")
        print(name, len(samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--download", action="store_true", help="fetch six pinned public FLEURS subsets")
    parser.add_argument("--burst", action="store_true", help="also prepare 500 separate cyclic WAVs and labels")
    args = parser.parse_args()
    if args.download:
        for lang in LANGUAGES:
            fetch(args.root, lang, "test", 24)
            fetch(args.root, lang, "dev", 12)
    build(args.root, args.out, burst=args.burst)
