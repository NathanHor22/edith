"""Matched recognition checks. No PA, radio, microphone or real-time pacing."""
import argparse
import asyncio
import json
import os
from pathlib import Path

import numpy as np

from pilot.bench.crowd import (ATTENDEES, FRAME, NEIGHBOUR, RATE, TAG, TURN_SECONDS, VOICES, Profile, SilentOutput,
                               prepare, render, score, synthesise, terms)
from pilot.stage_service import StageService

LONG = (
    "I was wondering, um, after the morning workshop, if I am going home early, "
    "can someone send me the slides by email?",
    "Sorry, I mean, if two people register together for the evening class, "
    "can we bring our children without buying extra tickets?",
    "I have a question about the next session, well, actually, about the last session, "
    "will the recording be available next week?",
    "If we have to leave before the end of the event and we miss the closing talk, "
    "where can we collect our certificates?",
)


def pairs(seed):
    original, samples = prepare(seed, paired=True)
    cases, audio = [], []
    for i, r in original.items():
        if i+ATTENDEES in samples:
            for profile, k in (("neighbour_louder", i), ("wearer_louder", i+ATTENDEES)):
                cases.append(dict(profile=profile, pair=i, reference=r["reference"],
                                  cues=r["cues"], seconds=r["seconds"], truncated=False))
                audio.append(samples[k])
    noise = np.random.default_rng(seed)
    bank = synthesise([(v, rate, q) for v in VOICES for q in LONG for rate in (0, -9)])
    for v in VOICES:
        for q in LONG:
            for profile in [Profile("hesitant", pause=1.2), Profile("slow_minute", speed=-9, pause=4)]:
                clip, sec, _ = render(v, q, profile, bank, noise)
                row = dict(profile=profile.name, voice=v, reference=q, seconds=sec,
                           cues=" ".join(terms(q)[-2:]), truncated=sec > TURN_SECONDS)
                if profile.name == "slow_minute":
                    cases.append(dict(row, profile="old_cutoff", truncated=sec > 20))
                    audio.append(clip[:20*RATE*2])
                cases.append(row)
                audio.append(clip)
    # The attendee taps but stays silent. There is real speech in the input,
    # just none from the wearer. VAD alone cannot identify this situation.
    bystanders = synthesise([(v, 0, NEIGHBOUR) for v in VOICES])
    for v in VOICES:
        for db in (-48, -40, -32, -24):
            profile = Profile("bystander_only", db=db)
            clip, sec, _ = render(v, NEIGHBOUR, profile, bystanders, noise)
            cases.append(dict(profile=profile.name, voice=v, db=db, reference="",
                              seconds=sec, truncated=False))
            audio.append(clip)
    return cases, audio


async def compare(model, cases, audio):
    service = StageService(None, None, "paired", ".", SilentOutput(), str(model))
    await service.load()
    room, decoder = service.room, service.room.reader
    if decoder is None:
        raise RuntimeError("Could not load the configured model")

    def tracked(data, read=decoder):
        text = read(data)
        cases[TAG.get()]["transcript"] = text
        return text

    def notify(i, msg):
        if msg in ("POSTED", "FAILED"):
            cases[i]["result"] = msg

    tracked.transcribe_long = lambda data: tracked(data, getattr(decoder, "transcribe_long", decoder))
    room.reader = tracked
    try:
        room.control("open", 0)
        for i, clip in enumerate(audio):
            room.attach(i, lambda msg, i=i: notify(i, msg))
            room.receive(i, b"ANON 1")
            for j in range(0, len(clip), FRAME):
                room.receive(i, b"A\x00\x00\x00\x01" + clip[j:j+FRAME])
            token = TAG.set(i)
            try:
                room.receive(i, b"POST 1")
            finally:
                TAG.reset(token)
        await asyncio.wait_for(asyncio.gather(*(job for job, _ in room.jobs.values())), timeout=295)
        if any("result" not in r for r in cases):
            raise RuntimeError("Incomplete matched test")
    finally:
        room.reader = decoder
        await service.shutdown()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=7301)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Select a new report path.")
    os.environ.update(EDITH_STAGE_DEVICE="cuda", EDITH_STAGE_BATCH="16",
                      EDITH_STAGE_COOLING="1", HF_HUB_OFFLINE="1")
    cases, audio = pairs(args.seed)
    print("Prepared", len(audio), "matched samples", flush=True)
    await compare(args.model, cases, audio)
    summary = {}
    for name in sorted({c["profile"] for c in cases}):
        group = [r for r in cases if r["profile"] == name]
        if name == "bystander_only":
            summary[name] = dict(count=len(group), false_posts=sum(r["result"] == "POSTED" for r in group))
        else:
            summary[name] = score(group)
        print(name, summary[name])
    with args.report.open("x", encoding="utf8") as file:
        json.dump(dict(seed=args.seed, summary=summary, cases=cases), file, indent=2)


if __name__ == "__main__":
    asyncio.run(main())
