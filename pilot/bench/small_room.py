"""Reproducible named-board rehearsal. Synthetic speech only, silent PA, no hardware."""
import argparse
import asyncio
import json
from pathlib import Path
import time

import numpy as np

from pilot.bench import crowd
from pilot.stage import FRAME
from pilot.stage_service import StageService


def cases(overlap=False):
    profiles = crowd.PROFILES if overlap else crowd.PROFILES[:8]
    return [(crowd.VOICES[(i + i//12) % 3], *crowd.PROMPTS[i % len(crowd.PROMPTS)],
             profiles[(i if overlap else i + i//12) % len(profiles)]) for i in range(50)]


def generate(overlap=False, closer=False):
    plan = cases(overlap)
    keys = {(voice, profile.speed, text) for voice, text, _, profile in plan}
    if overlap:
        keys.update((voice, 0, crowd.NEIGHBOUR) for voice in crowd.VOICES)
    bank = crowd.synthesise(sorted(keys))
    rng = np.random.default_rng(7301)
    clips = []
    for voice, text, cues, profile in plan:
        # Repeat the same mix with only the soft foreground voice 15 dB
        # stronger. The interfering source, noise and arrival times stay fixed.
        boost = 15 if closer and profile.name == "soft_overlap" else 0
        data, _, _ = crowd.render(voice, text, profile, bank, rng, boost=boost)
        clips.append((text, cues, profile.name, data))
    return clips


async def trial(room, fixtures, group, spacing, *, arrivals=None):
    rows = []
    for i, (reference, cues, profile, _) in enumerate(fixtures):
        name = f"Guest {i+1}"
        row = dict(name=name, reference=reference, cues=cues, profile=profile, truncated=False)
        rows.append(row)
        room.names[name] = name

        def receive(msg, row=row):
            if msg in ("POSTED 1", "FAILED 1"):
                row.update(result=msg.split()[0], done=time.monotonic())

        room.attach(name, receive)
    if not room.control("open_board", room.revision):
        raise RuntimeError("Question board unavailable")
    try:
        start = time.monotonic()
        for i, (*_, data) in enumerate(fixtures):
            due = start + (arrivals[i] if arrivals is not None else (i//group)*spacing)
            if due > time.monotonic():
                await asyncio.sleep(due-time.monotonic())
            name = rows[i]["name"]
            room.receive(name, b"BOARD 1")
            for pos in range(0, len(data), FRAME):
                room.receive(name, b"B\0\0\0\1" + data[pos:pos+FRAME])
            rows[i]["post"] = time.monotonic()
            room.receive(name, b"POST 1")
        async with asyncio.timeout(300):
            while room.jobs:
                room.tick()
                await asyncio.sleep(.01)
        authors = {name: c["text"] for c in room.snapshot()["cards"] for name in c["names"]}
        for row in rows:
            row["transcript"] = authors.get(row["name"], "")
        result = crowd.score(rows)
        result["first_s"] = round(min((r["done"]-start for r in rows if r.get("result") == "POSTED"),
                                      default=0), 3)
        result["last_s"] = round(max((r["done"]-r["post"] for r in rows if r.get("result") == "POSTED"),
                                     default=0), 3)
        result["missed_cues"] = [r["profile"] for r in rows if not
                                  set(crowd.terms(r["cues"])) <= set(crowd.terms(r["transcript"]))]
        result["differences"] = [(r["name"], r["reference"], r["transcript"])
                                 for r in rows if crowd.terms(r["reference"]) != crowd.terms(r["transcript"])]
        result["neighbour_profiles"] = [r["profile"] for r in rows if
                                        crowd.TRACERS.intersection(crowd.terms(r["transcript"]))]
        result["max_audio_s"] = round(max(len(data) for *_, data in fixtures) / 32000, 2)
        if (room.output.frames or len(authors) != result["posted"]
                or (arrivals is None and len(authors) != len(rows))):
            raise AssertionError(result)
        if any(r.get("result") not in ("FAILED", "POSTED") for r in rows):
            raise AssertionError(result)
        return result
    finally:
        room.control("close", 0)
        for row in rows:
            room.detach(row["name"])


async def main(model, overlap, closer):
    fixtures = generate(overlap or closer, closer)
    stage = StageService(None, None, "synthetic", ".", crowd.SilentOutput(), str(model))
    await stage.load()
    room = stage.room
    if not room.reader:
        raise RuntimeError("Check the installed local model and decoder settings")
    try:
        if overlap or closer:
            # Ten of fifty wearers have a second synthetic talker on the same mic.
            arrivals = np.random.default_rng(7301).uniform(0, 30, size=50)
            arrivals.sort()
            stats = await trial(room, fixtures, 1, 0, arrivals=arrivals - arrivals[0])
            print("closer" if closer else "overlap", json.dumps(stats), flush=True)
            return
        for label, count, group, gap in (("first", 1, 1, 0), ("single", 1, 1, 0),
                                         ("waves", 30, 5, 2), ("burst", 50, 50, 0)):
            wait = room.cooling[0].wait_seconds if room.cooling else 0
            stats = await trial(room, fixtures[:count], group, gap)
            if room.cooling:
                stats["cooling_s"] = round(room.cooling[0].wait_seconds-wait, 2)
            print(label, json.dumps(stats), flush=True)
    finally:
        await stage.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--overlap", action="store_true", help="50 staggered finishes including 10 competing voices")
    parser.add_argument("--closer", action="store_true", help="Repeat overlap with soft foreground voices 15 dB louder")
    args = parser.parse_args()
    asyncio.run(main(args.model, args.overlap, args.closer))
