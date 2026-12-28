"""Mix four local 16 kHz PCM WAV voices and score competing-speaker trials."""
import argparse
import json
import math
import struct
import time
import wave
from contextlib import closing, nullcontext
from dataclasses import dataclass
from pathlib import Path

from score import contains, distance, units

RATE = 16000
FULL_SCALE = 32768
CONDITIONS = (
    ("baseline", 0, 0, 0),
    ("closer", 6, 0, 0),
    ("placement", 0, -6, 0),
    ("lower-gain", 0, 0, -6),
)


@dataclass(frozen=True)
class Voice:
    samples: tuple
    reference: str
    phrases: tuple


def read_wav(path):
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError(f"{path.name} must be 16 kHz mono PCM16")
        frames = wav.getnframes()
        if not 0 < frames <= 20 * RATE:
            raise ValueError(f"{path.name} must be between 0 and 20 seconds")
        samples = tuple(value for (value,) in struct.iter_unpack("<h", wav.readframes(frames)))
        if len(samples) != frames or not any(samples):
            raise ValueError(f"{path.name} is truncated or silent")
        return samples


def write_wav(path, samples):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def load_voices(path):
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list) or len(entries) != 4:
        raise ValueError("the manifest must list the target followed by three different nearby voices")
    sources = [path.parent / row["wav"] for row in entries]
    if len({source.resolve() for source in sources}) != len(sources):
        raise ValueError("the four voices need separate WAV files")
    voices = []
    for index, (source, row) in enumerate(zip(sources, entries, strict=True)):
        reference = row["reference"]
        reference_units = units(reference)
        phrases = tuple(row["phrases"])
        if not phrases or any(not units(phrase) or not contains(reference_units, units(phrase)) for phrase in phrases):
            raise ValueError("each voice needs distinctive phrases present in its reference")
        if index and any(contains(units(voices[0].reference), units(phrase)) for phrase in phrases):
            raise ValueError("nearby voice markers must not occur in the target reference")
        voices.append(Voice(read_wav(source), reference, phrases))
    return voices


def mix(target, neighbours, *, target_db=0, neighbour_db=0, gain_db=0):
    """Keep channels aligned at the start and the output the length of the target."""
    target_gain, neighbour_gain, mic_gain = (10 ** (db / 20) for db in (target_db, neighbour_db, gain_db))
    count = len(target)
    noise = [0] * count
    for speaker in neighbours:
        for i, sample in enumerate(speaker[:count]):
            noise[i] += sample
    recorded = []
    target_power = noise_power = clipped = 0
    for sample, interference in zip(target, noise, strict=True):
        wanted, unwanted = sample * target_gain, interference * neighbour_gain
        target_power += wanted * wanted
        noise_power += unwanted * unwanted
        combined = round((wanted + unwanted) * mic_gain)
        limited = min(FULL_SCALE - 1, max(-FULL_SCALE, combined))
        clipped += limited != combined
        recorded.append(limited)
    return recorded, {
        "sir_db": round(10 * math.log10(target_power / noise_power), 2) if noise_power else None,
        "clipped_samples": clipped,
        "samples": count,
    }


def prepare(output, voices):
    output.mkdir(parents=True, exist_ok=True)
    target, *neighbours = voices
    cases = []
    for speakers in (1, 2, 4):
        nearby = neighbours[:speakers - 1]
        conditions = CONDITIONS if nearby else CONDITIONS[:1]
        for condition, target_db, neighbour_db, gain_db in conditions:
            recorded, levels = mix(target.samples, [speaker.samples for speaker in nearby],
                                   target_db=target_db, neighbour_db=neighbour_db, gain_db=gain_db)
            name = f"{speakers}-{condition}.wav"
            write_wav(output / name, recorded)
            cases.append({
                "wav": name, "speakers": speakers, "condition": condition,
                "target_gain_db": target_db, "neighbour_gain_db": neighbour_db, "mic_gain_db": gain_db,
                **levels,
            })
    return cases


def score_reading(target, nearby, reading):
    reference, candidate = units(target.reference), units(reading or "")
    return {
        "target_reference_units": len(reference),
        "target_edits": distance(reference, candidate),
        "target_phrases_preserved": sum(contains(candidate, units(phrase)) for phrase in target.phrases),
        "target_phrases_total": len(target.phrases),
        "nearby_voices_detected": sum(any(contains(candidate, units(phrase)) for phrase in voice.phrases)
                                      for voice in nearby),
        "empty": not candidate,
    }


def evaluate(cases, voices, transcribe, *, clock=time.perf_counter):
    for case in cases:
        started = clock()
        reading = transcribe(case["wav"])
        elapsed = clock() - started
        target, *nearby = voices[:case["speakers"]]
        yield {**case, "recognition_ms": round(1000 * elapsed, 2), **score_reading(target, nearby, reading)}


def main():
    from edith_voice.rojak import Drafts
    from edith_voice.worker import load_model, model_arguments

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="directory for synthetic WAV files")
    parser.add_argument("--wav", action="store_true", help="transcribe PCM directly instead of badge-style Opus")
    model_arguments(parser, require_model=False)
    args = parser.parse_args()
    try:
        voices = load_voices(args.manifest)
        cases = prepare(args.output, voices)
    except (ValueError, OSError, KeyError, TypeError, wave.Error) as error:
        parser.error(str(error))
    if args.model:
        from burst import encode

        inputs = {case["wav"]: encode(args.output / case["wav"], raw=args.wav)[0] for case in cases}
        model = load_model(args)

        def transcribe(name):
            try:
                result = model(inputs[name])
            except ValueError as error:
                if str(error) != "no usable local transcription":
                    raise
                return ""
            return result.text if isinstance(result, Drafts) else result

        with closing(model) if hasattr(model, "close") else nullcontext():
            transcribe(cases[0]["wav"])
            cases = list(evaluate(cases, voices, transcribe))
    print(json.dumps(cases, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
