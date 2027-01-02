"""Windows rehearsal with generated speech, real local recognition and a silent PA.

No physical ports, speakers, microphones, event credentials or attendee data.
Run with python -B -m pilot.bench.crowd --model ... --report ... on the venue PC.
"""
import argparse
import asyncio
from collections import Counter, defaultdict
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import time

import numpy as np

from pilot.stage import FRAME, TURN_SECONDS
from pilot.stage_service import StageService

VOICES = ("David", "Hazel", "Zira")
# The cue words are a simple diagnostic. They cannot establish semantic accuracy.
PROMPTS = (
    ("Where can I find the schedule for the morning workshop?", "schedule workshop"),
    ("How long should we wait before the next group activity?", "wait activity"),
    ("Will there be a quiet space for parents with children?", "parents children"),
    ("Is the ticket price for the weekend workshop refundable?", "ticket refundable"),
    ("Can I attend the morning class without buying a membership?", "without membership"),
    ("Will the speaker share the slides after the event?", "speaker slides"),
    ("Is the afternoon session available in other languages?", "session languages"),
    ("How can we measure progress over the next six months?", "progress months"),
    ("Can you explain how the breathing exercise works?", "breathing exercise"),
    ("Where do I register for the walking group tomorrow?", "register walking"),
    ("Do we need to bring our own mats for the evening class?", "mats class"),
    ("Can a friend join the online session from home?", "friend home"),
)
NEIGHBOUR = "I left my purple umbrella inside the taxi by the railway station."
TRACERS = {"purple", "umbrella", "taxi", "railway"}
RATE = 16000
LIMIT = TURN_SECONDS * RATE
TAG = ContextVar("synthetic_badge")


@dataclass(frozen=True)
class Profile:
    name: str
    speed: int = 0
    db: int = -22
    pitch: int = 0
    pause: float = 0
    interference: int | None = None


PROFILES = (
    Profile("normal"), Profile("low", pitch=-4), Profile("high", pitch=4),
    Profile("soft", db=-44), Profile("loud", db=-8),
    Profile("fast", speed=4), Profile("slow", speed=-6, pause=1.7),
    Profile("very_slow", speed=-9, pause=4.5),
    Profile("neighbour", interference=5),
    Profile("soft_overlap", db=-40, interference=-3),
)
LIVE = 20
PROBES = 8
ATTENDEES = 500
BOARD = ATTENDEES - LIVE - PROBES

# Reuse each synthesizer. Send only raw generated samples through the pipe.
SYNTH = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$fmt = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$out = [System.IO.BinaryWriter]::new([Console]::OpenStandardOutput())
foreach ($job in ([Console]::In.ReadToEnd() | ConvertFrom-Json)) {
    $voice.SelectVoice("Microsoft $($job[0]) Desktop")
    $voice.Rate = $job[1]
    $buf = [System.IO.MemoryStream]::new()
    $voice.SetOutputToAudioStream($buf,$fmt)
    $voice.Speak($job[2])
    $out.Write([int]$buf.Length)
    $out.Write($buf.ToArray())
    $buf.Dispose()
}
$voice.Dispose()
$out.Flush()
"""


def synthesise(keys):
    data = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", SYNTH],
                                   input=json.dumps(keys).encode(), timeout=120)
    pos, clips = 0, {}
    for key in keys:
        n, = struct.unpack_from("<I", data, pos)
        pos += 4
        if n < RATE or n % 2:
            raise ValueError("Missing speech fixture")
        clips[key] = np.frombuffer(data, dtype="<i2", count=n//2, offset=pos).astype("f")
        pos += n
    if pos != len(data):
        raise ValueError("Unexpected synthesizer data")
    return clips


def level(x, db):
    return x * (10**(db / 20) / max(.001, float(np.mean(x*x))**.5))


def render(voice, prompt, profile, bank, noise, boost=0):
    x = bank[voice, profile.speed, prompt]
    # Direct resampling affects duration too. Report measured lengths, not assumed WPM.
    if profile.pitch:
        t = np.arange(len(x))
        x = np.interp(np.arange(0, len(x), 2**(profile.pitch/12)), t, x)
    if profile.pause:
        # Split near the quietest 40 ms in the middle third.
        step = 640
        cut = min(range(len(x)//3, 2*len(x)//3, step), key=lambda i: np.sum(x[i:i+step]**2))
        x = np.insert(x, cut + step//2, np.zeros(round(RATE*profile.pause)))
    x = np.pad(level(x, profile.db + boost), (2400, 6400))
    if profile.interference is not None:
        other = VOICES[(VOICES.index(voice)+1) % len(VOICES)]
        leak = np.resize(bank[other, 0, NEIGHBOUR], len(x))
        x += level(leak, profile.db - profile.interference)
    x += noise.normal(0, 10**(-52/20), len(x))
    samples = np.clip(x[:LIMIT], -1, 1)
    return encode(samples), round(len(x)/RATE, 3), int(np.sum(np.abs(samples) >= 1))


def encode(samples):
    raw = (samples*32767).astype("<i2").tobytes()
    return raw + bytes(-len(raw) % FRAME)


def arrivals(seed):
    rng = random.Random(seed)
    # Irregular taps plus three surges. Late arrivals can join after the first minute.
    times = [rng.uniform(.3, 132) if i % 3 == 0 else
             max(.01, rng.gauss(rng.choice([4, 30, 81]), rng.choice([.6, 2, 5])))
             for i in range(ATTENDEES)]
    times[0] = 0
    return times


def prepare(seed, paired=False):
    rng = random.Random(seed)
    noise = np.random.default_rng(seed)
    keys = {(v, p.speed, q) for v in VOICES for p in PROFILES for q, _ in PROMPTS}
    keys.update((v, 0, NEIGHBOUR) for v in VOICES)
    bank = synthesise(sorted(keys))
    times = arrivals(seed)
    rows, clips = {}, {}
    # Rotate questions and voices within each condition then shuffle the arrival order.
    cases = [(PROFILES[i % len(PROFILES)], i // len(PROFILES)) for i in range(BOARD)]
    rng.shuffle(cases)
    for i in range(ATTENDEES):
        if i >= LIVE + BOARD:
            quiet = i % 2 == 0
            clips[i] = bytes(150*FRAME) if quiet else encode(noise.normal(0, .003, RATE*3))
            rows[i] = dict(mode="probe", profile="silence" if quiet else "noise")
        else:
            if i < LIVE:
                profile, index = PROFILES[i % 7], i
            else:
                profile, index = cases[i-LIVE]
            voice = VOICES[(index + index//len(PROMPTS)) % len(VOICES)]
            q, tokens = PROMPTS[index % len(PROMPTS)]
            if paired and i >= LIVE and profile.name == "soft_overlap":
                state = noise.bit_generator.state
                clips[i+ATTENDEES], _, _ = render(voice, q, profile, bank, noise, boost=15)
                noise.bit_generator.state = state
            clips[i], length, saturated = render(voice, q, profile, bank, noise)
            rows[i] = dict(mode="live" if i < LIVE else "board", profile=profile.name,
                           reference=q, cues=tokens, voice=voice, seconds=length,
                           truncated=length > TURN_SECONDS, clipped_samples=saturated)
        rows[i].update(id=i, tap=round(times[i], 3))
    return rows, clips


class SilentOutput:
    def __init__(self):
        self.frames = 0
        self.unexpected = 0
        self.expected = None

    def start(self):
        pass

    flush = close = start

    def play(self, data):
        self.frames += 1
        self.unexpected += data != self.expected


def terms(text):
    return re.findall("[a-z0-9]+", text.lower())


def distance(a, b):
    # Word edit distance. Include missing answers as deletions.
    prev = list(range(len(b)+1))
    for i, w in enumerate(a, 1):
        row = [i]
        for j, guessed in enumerate(b, 1):
            row.append(min(row[-1]+1, prev[j]+1, prev[j-1]+(w != guessed)))
        prev = row
    return prev[-1]


def percentile(values, p):
    return sorted(values)[math.ceil(len(values)*p)-1] if values else None


def score(rows):
    words = errors = 0
    counts = Counter()
    times = []
    for row in rows:
        posted = row.get("result") == "POSTED"
        ref = terms(row["reference"])
        heard = terms(row.get("transcript", "")) if posted else []
        words += len(ref)
        errors += distance(ref, heard)
        counts["posted"] += posted
        counts["exact"] += ref == heard
        counts["both_cues"] += set(terms(row["cues"])) <= set(heard)
        counts["neighbour_terms"] += bool(TRACERS.intersection(heard))
        counts["truncated"] += row["truncated"]
        if posted and "post" in row:
            latency = row["done"] - row["post"]
            times.append(round(latency, 3))
            counts["within_60s"] += latency <= 60
    result = dict(count=len(rows), **counts, wer=round(errors/max(words, 1), 4))
    if times:
        result.update(p50_s=percentile(times, .5), p95_s=percentile(times, .95))
    return result


async def run(model, rows, clips):
    output = SilentOutput()
    service = StageService(None, None, "synthetic", ".", output, str(model))
    await service.load()
    room = service.room
    reader = room.reader
    if not reader:
        raise RuntimeError("Local model did not load. Check model path and CUDA configuration.")
    # The room submits work via asyncio.to_thread, preserving the per-task ContextVar.
    # The actual reader and its batching remain unchanged.
    def decode(audio, decoder=reader):
        result = decoder(audio)
        rows[TAG.get()]["transcript"] = result
        return result

    decode.transcribe_long = lambda audio: decode(audio, getattr(reader, "transcribe_long", reader))
    if hasattr(type(reader), "transcribe_pcm"):
        class TrackedReader:
            def transcribe_pcm(self, pcm):
                return decode(pcm, reader.transcribe_pcm)

        room.reader = TrackedReader()
    else:
        room.reader = decode
    active = {}
    future = sorted(rows, key=lambda i: rows[i]["tap"], reverse=True)
    lags, jobs, peak, calls = [], [], 0, []
    now = 0
    answering = None

    def notify(user, msg):
        row = rows[user]
        if msg in ("POSTED", "FAILED"):
            row.update(result=msg, done=round(time.monotonic()-start, 3))
        elif msg.startswith("GRANT "):
            row.update(granted=round(now, 3))
            active[user] = 0
        elif msg.startswith("CALL "):
            calls.append(user)
            row.update(called=round(now, 3))
        elif msg == "STOP":
            row["stop"] = round(now, 3)
            active.pop(user, None)

    for i in rows:
        room.attach(i, lambda msg, i=i: notify(i, msg))
    start = time.monotonic()
    room.control("open", 0)
    frame = 0
    try:
        while True:
            target = start + frame / 50
            await asyncio.sleep(max(0, target-time.monotonic()))
            now = time.monotonic() - start
            frame += 1
            lags.append(round(1000*(now - (target-start)), 2))
            room.tick()
            while future and rows[future[-1]]["tap"] <= now:
                i = future.pop()
                if i < LIVE:
                    room.receive(i, b"JOIN 1")
                    room.receive(i, b"JOIN 1")  # repeated tap
                else:
                    room.receive(i, b"ANON 1")
                    active[i] = 0
            if room.called:
                i = room.called[0]
                # Let the second caller miss the ten-second prompt.
                if len(calls) != 2 and now - rows[i]["called"] >= .7:
                    room.receive(i, b"TALK 1")
            if room.answering:
                if answering is None:
                    answering = now
                elif now - answering >= 1.2:
                    room.control("next", room.revision)
                    answering = None
            for i, pos in list(active.items()):
                if pos >= len(clips[i]):
                    del active[i]
                    if i < LIVE:
                        room.receive(i, b"LEAVE 1")
                        rows[i]["left"] = round(now, 3)
                    else:
                        tag = TAG.set(i)
                        try:
                            rows[i]["post"] = round(time.monotonic()-start, 3)
                            room.receive(i, b"POST 1")
                            room.receive(i, b"POST 1")
                            if i in room.jobs:
                                jobs.append(room.jobs[i][0])
                        finally:
                            TAG.reset(tag)
                    continue
                pcm = clips[i][pos:pos+FRAME]
                if i < LIVE:
                    if i == 0 and pos >= 50*FRAME:
                        # Simulate a broken uplink. The watchdog should revoke the grant.
                        continue
                    output.expected = pcm
                    room.receive(i, b"L\x00\x00\x00\x01" + pcm)
                    output.expected = None
                    room.receive(LIVE, b"L\x00\x00\x00\x01" + bytes(FRAME))
                else:
                    room.receive(i, b"A\x00\x00\x00\x01" + pcm)
                active[i] += FRAME
            peak = max(peak, len(room.jobs))
            if frame % 1500 == 0:
                print(f"{now:.0f}s: {len(future)} yet to tap, {len(room.jobs)} pending, "
                      f"{sum('result' in r for r in rows.values())} finished", flush=True)
            if not (future or active or room.live or room.waiting or room.called or room.jobs):
                break
            if now > 460:
                raise TimeoutError("The rehearsal did not drain")
        await asyncio.gather(*jobs)
        live = [r for r in rows.values() if r["mode"] == "live"]
        probes = [r for r in rows.values() if r["mode"] == "probe"]
        board = [r for r in rows.values() if r["mode"] == "board"]
        by_profile = defaultdict(list)
        for row in board:
            by_profile[row["profile"]].append(row)
        summary = dict(
            overall=score(board), profiles={name: score(group) for name, group in sorted(by_profile.items())},
            wall_s=round(now, 2), peak_jobs=peak, groups=len(room.cards),
            count_on_board=sum(card["count"] for card in room.cards.values()),
            completed=sum("result" in r for r in board+probes),
            false_posts=sum(r.get("result") == "POSTED" for r in probes),
            grants=sum("granted" in r for r in live), calls=len(calls),
            watchdog_s=round(rows[0].get("stop", 0)-1, 3),
            live_frames=output.frames, unexpected_live_frames=output.unexpected,
            cooling_s=round(room.cooling[0].wait_seconds, 2) if room.cooling else 0,
            p99_feed_lag_ms=percentile(lags, .99),
        )
        return summary
    finally:
        room.reader = reader
        await service.shutdown()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=7301)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Select a fresh report path.")
    os.environ.update(EDITH_STAGE_DEVICE="cuda", EDITH_STAGE_BATCH="16",
                      EDITH_STAGE_COOLING="1", HF_HUB_OFFLINE="1")
    rows, clips = prepare(args.seed)
    print("Prepared", len(rows), "generated participants", flush=True)
    summary = await run(args.model, rows, clips)
    with args.report.open("x", encoding="utf8") as file:
        json.dump(dict(seed=args.seed, conditions=[asdict(p) for p in PROFILES],
                       summary=summary, cases=list(rows.values())), file, indent=2)
    print(json.dumps(summary, indent=2))
    if (summary["completed"] != ATTENDEES-LIVE or summary["unexpected_live_frames"] or
            summary["grants"] != LIVE-1 or summary["calls"] != LIVE-1 or
            summary["count_on_board"] != summary["overall"]["posted"] + summary["false_posts"]):
        raise SystemExit("Reconcile the failed routing or completion checks in the report.")


if __name__ == "__main__":
    asyncio.run(main())
