
"""Opt-in controller/GPU stress test. Never opens a radio or an audio output."""
import asyncio
import os
import sys
import time

import pytest

from pilot.stage import FRAME
from pilot.stage_service import StageService
from test_stage import Output, packet
from test_stage_speech import speech


@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("EDITH_TEST_STAGE_MODEL") or
                    os.getenv("EDITH_STAGE_DEVICE") != "cuda" or os.getenv("EDITH_STAGE_BURST_TEST") != "1",
                    reason="requires local CUDA model, Windows voices and explicit burst option")
@pytest.mark.parametrize("named", [False, True], ids=["legacy-mixed", "named-board"])
def test_mixed_gpu_burst(named):
    async def run():
        phrases = ["How much does this battery cost?", "Can you explain the training process?",
                   "How long does it take to charge?", "Where can I find the circuit diagram?"]
        samples = [speech(x) for x in phrases]
        frames = [[(b"B" if named else b"A") + (1).to_bytes(4, "big") + pcm[i:i+FRAME]
                   for i in range(0, len(pcm)-FRAME, FRAME)] for pcm in samples]
        service = StageService(None, None, "stress", ".", Output(), os.environ["EDITH_TEST_STAGE_MODEL"])
        await service.load()
        r = service.room
        assert r.reader
        done = {}
        terminal = {"FAILED", "POSTED"}
        for i in range(500):
            def report(msg, p=i):
                if named and msg in ("FAILED 1", "POSTED 1"):
                    msg = msg.split()[0]
                if msg in terminal:
                    done[p] = msg, time.monotonic()
            r.attach(i, report)
        r.names = {i: f"Guest {i}" for i in range(500)}
        assert r.control("open_board" if named else "open", 0)
        r.receive(0, b"JOIN 1")
        people = range(0 if named else 1, 500)
        for p in people:
            r.receive(p, b"BOARD 1" if named else b"ANON 1")
        start = time.monotonic()
        lag = []
        # Pace the PCM input and reject a second live sender on every tick.
        for t in range(900):
            target = start + t/50
            await asyncio.sleep(max(0, target-time.monotonic()))
            lag.append(time.monotonic()-target)
            r.tick()
            r.receive(0, packet())
            r.receive(1, b"L" + (1).to_bytes(4, "big") + bytes(FRAME))
            if t < max(map(len, frames)):
                for p in people:
                    group = frames[p%4]
                    if t < len(group):
                        r.receive(p, group[t])
            elif t == max(map(len, frames)):
                post = time.monotonic()
                for p in people:
                    r.receive(p, b"POST 1")
                pending = [job for job, _ in r.jobs.values()]
        played = len(r.output.frames)
        single = all(data == packet()[5:] for data in r.output.frames)
        r.receive(0, b"LEAVE 1")
        while r.jobs and time.monotonic()-post < 298:
            r.tick()
            await asyncio.sleep(.02)
        await asyncio.gather(*pending)
        accepted = sorted(at-post for state, at in done.values() if state == "POSTED")
        print({"clips": len(pending), "frames_per_clip": list(map(len, frames)),
               "posted": len(accepted), "failed": len(done)-len(accepted),
               "posted_by_60s": sum(t <= 60 for t in accepted),
               "cooling_s": round(r.cooling[0].wait_seconds, 1) if r.cooling else 0,
               "first_s": round(accepted[0], 2) if accepted else None,
               "last_s": round(accepted[-1], 2) if accepted else None,
               "live_frames": played, "single_source": single,
               "p99_feed_lag_ms": round(sorted(lag)[890]*1000, 1),
               "cards": [(c["text"], c["count"]) for c in r.snapshot()["cards"]]})
        if named:
            cards = r.snapshot()["cards"]
            assert sum(c["count"] for c in cards) == 500
            assert {n for c in cards for n in c["names"]} == set(r.names.values())
        await service.shutdown()
        assert played == (0 if named else 900) and single and len(done) == len(accepted) == len(people)
    asyncio.run(run())
