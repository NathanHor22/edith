"""Build a synthetic-only ASR pilot. No attendee data or hosted speech."""
import argparse
import ctypes as ct
import json
import os
import wave
from functools import lru_cache
from pathlib import Path


def recipes():
    # Within training, vary topics and sentence frames. Validation and test
    # use different questions. All splits still share the same three voices.
    topics = [
        ("the workshop", "bengkel", "研讨会"),
        ("the meeting", "mesyuarat", "会议"),
        ("the class", "kelas", "课程"),
        ("the festival", "pesta", "节日"),
        ("the concert", "konsert", "音乐会"),
        ("the tour", "lawatan", "参观"),
        ("the seminar", "seminar", "讲座"),
        ("the show", "persembahan", "表演"),
        ("the dinner", "makan malam", "晚餐"),
        ("the competition", "pertandingan", "比赛"),
    ]
    for en, ms, zh in topics:
        yield from [
            f"eHow do I register for {en}?", f"eWhen does {en} start?",
            f"eCan students attend {en} for free?", f"eWill {en} be recorded?",
            f"eWhat if I cannot make it to {en}?",
            f"mMacam mana nak daftar untuk {ms} ini?", f"mBerapa harga {ms} itu?",
            f"mBoleh saya sertai {ms} secara percuma?", f"mBila {ms} akan bermula?",
            f"mKalau tidak hadir {ms} boleh dapat duit balik?",
            f"z我想知道{zh}的时间。", f"z怎么报名参加{zh}？", f"z学生可以参加{zh}吗？",
            f"z参加{zh}要多少钱？", f"z今天的{zh}在哪里举行？",
            f"mBoleh tak|ewe join {en}|msecara percuma?",
            f"eCan I get a refund|muntuk {ms} ini?",
            f"z请问{zh}|eis it free for students?",
            f"eCan we register for|z明天的{zh}？",
            f"mSaya nak tanya|eis {en} available online?",
            f"z如果不能参加{zh}|mboleh dapat duit balik?",
        ]


DEV = [
    "eHow do I collect my badge?", "eIs a receipt available by email?",
    "eWhat is the password for the network?", "eDoes your app work on a tablet?",
    "eCan a friend pick up my bag?", "eWhich floor is the library on?",
    "mDi mana kaunter pendaftaran?", "mBoleh minta resit sekarang?",
    "mAda tempat untuk simpan barang tak?", "mBerapa lama kita perlu tunggu?",
    "mSaya perlukan bantuan siapa?", "mAdakah bilik ini kosong?",
    "z可以开发票吗？", "z我应该去哪个入口？", "z现在可以进去吗？",
    "z网上报名什么时候结束？", "z哪里可以充电？", "z可以先看一下地图吗？",
    "mSaya nak|ea copy of the slides.", "eHow can we|mtukar kata laluan?",
    "z如果没有座位|ecan we stand?", "mBoleh pinjam|eone more microphone?",
    "eCan you send us|z电子邮件吗？", "z需要带|elaptop|matau tidak?",
]


def renderers(voices):
    import espeakng_loader as engine
    import numpy as np
    from piper_tts import PiperVoice

    dll = ct.CDLL(str(engine.get_library_path()))
    rate = dll.espeak_Initialize(2, 0, os.fsencode(Path(engine.get_data_path()).parent), 0x8000)
    if rate <= 0 or dll.espeak_SetVoiceByName(b"ms") or dll.espeak_SetParameter(1, 155, 0):
        raise RuntimeError("Malay speech synthesis unavailable")
    fragments = []

    @ct.CFUNCTYPE(ct.c_int, ct.POINTER(ct.c_short), ct.c_int, ct.c_void_p)
    def receive(samples, count, _):
        if samples and count:
            fragments.append(ct.string_at(samples, count * 2))
        return 0

    dll.espeak_SetSynthCallback(receive)
    piper = {key: PiperVoice.load(next((voices / folder).rglob(name))) for key, folder, name in [
        ("e", "en", "en_US-lessac-medium.onnx"), ("z", "zh", "zh_CN-huayan-medium.onnx")]}

    @lru_cache(maxsize=512)
    def render(segment):
        fragments.clear()
        if segment[0] == "m":
            data = segment[1:].encode()
            if dll.espeak_Synth(data, len(data) + 1, 0, 1, 0, 1, None, None):
                raise RuntimeError("Malay synthesis failed")
        else:
            for part in piper[segment[0]].synthesize(segment[1:]):
                if part.sample_rate != rate:
                    raise RuntimeError("incompatible voice sample rates")
                samples = part.audio_int16_array
                active = np.flatnonzero(np.abs(samples) > 75)
                if len(active):
                    fragments.append(samples[max(0, active[0] - 500):active[-1] + 800].tobytes())
        if not fragments:
            raise ValueError("missing synthetic speech")
        return b"".join(fragments)

    return rate, render, receive  # Keep the native callback alive.


def scripts(*, challenge=False, contrast=False, final=False):
    if sum((challenge, contrast, final)) > 1:
        raise ValueError("choose one check set")
    lines = Path(__file__).with_name("student-check.tsv").read_text(encoding="utf8").splitlines()
    splits = [("train", list(recipes())), ("dev", DEV), ("test", lines)]
    # Check for overlap with every earlier split, but synthesize only the requested set.
    if challenge or contrast or final:
        for selected, name, file in [(challenge, "challenge", "phase8-check.tsv"),
                                     (contrast, "contrast", "phase9-check.tsv"),
                                     (final, "final", "phase9-final.tsv")]:
            splits.append((name, Path(__file__).with_name(file).read_text(encoding="utf8").splitlines()))
            if selected:
                break
    seen = set()
    for split, items in splits:
        for item in items:
            script = item.split("\t")[0]
            text = " ".join(p[1:] for p in script.split("|")).casefold()
            if text in seen:
                raise ValueError("repeated script across corpus")
            seen.add(text)
    return splits[-1:] if challenge or contrast or final else splits


def build(voices, out, *, challenge=False, contrast=False, final=False):
    import av
    import numpy as np

    splits = scripts(challenge=challenge, contrast=contrast, final=final)
    rate, render, callback = renderers(voices)
    out.mkdir(parents=True, exist_ok=False)
    for split, items in splits:
        folder = out / split
        folder.mkdir()
        labels = []
        for i, item in enumerate(items):
            script, *targets = item.split("\t")
            parts = script.split("|")
            label = " ".join(p[1:] for p in parts)
            raw = b"".join(render(p) for p in parts)
            samples = np.frombuffer(raw, np.int16).reshape(1, -1)
            frame = av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
            frame.sample_rate = rate
            converter = av.AudioResampler(format="s16", layout="mono", rate=16000)
            data = b"".join(f.to_ndarray().tobytes() for f in converter.resample(frame) + converter.resample(None))
            if not 0 < len(data) <= 640000:
                raise ValueError("invalid question duration")
            with wave.open(str(folder / f"{i}.wav"), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(data)
            labels.append(dict(language={"e": "en", "m": "ms", "z": "zh"}[parts[0][0]],
                               mixed=len(parts) > 1, reference=label, targets=targets))
        (folder / "labels.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf8")
        print(split, len(labels), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voices", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    check = parser.add_mutually_exclusive_group()
    check.add_argument("--challenge", action="store_true", help="only render the separate Phase 8 questions")
    check.add_argument("--contrast", action="store_true", help="only render the separate Phase 9 questions")
    check.add_argument("--final", action="store_true", help="only render the final Phase 9 evaluation")
    args = parser.parse_args()
    build(args.voices, args.out, challenge=args.challenge, contrast=args.contrast, final=args.final)
