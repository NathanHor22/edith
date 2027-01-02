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


def cases():
    # No overlapping voices in this timing fixture. Use crowd for interference.
    profiles = crowd.PROFILES[:8]
    return [(crowd.VOICES[(i + i//12) % 3], *crowd.PROMPTS[i % len(crowd.PROMPTS)],
             profiles[(i + i//12) % len(profiles)]) for i in range(50)]


def generate():
    plan = cases()
    bank = crowd.synthesise(sorted({(voice, profile.speed, text) for voice, text, _, profile in plan}))
    rng = np.random.default_rng(7301)
    return [(text, cues, profile.name, crowd.render(voice, text, profile, bank, rng)[0])
            for voice, text, cues, profile in plan]


async def trial(room, fixtures, group, spacing):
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
            due = start + (i//group)*spacing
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
        if room.output.frames or result["posted"] != len(rows) or len(authors) != len(rows):
            raise AssertionError(result)
        return result
    finally:
        room.control("close", 0)
        for row in rows:
            room.detach(row["name"])


async def main(model):
    fixtures = generate()
    stage = StageService(None, None, "synthetic", ".", crowd.SilentOutput(), str(model))
    await stage.load()
    room = stage.room
    if not room.reader:
        raise RuntimeError("Check the installed local model and decoder settings")
    try:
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
    asyncio.run(main(parser.parse_args().model))
