
"""Opt-in smoke test for a local model using synthetic speech, never system input."""
import asyncio
import os
import subprocess
import sys
import time

import pytest

from pilot.stage import FRAME
from test_conversation import a, b, fixture, link, light


def speech(text):
    # Standard output is the only sink. No speaker, microphone or WAV on disk.
    script = r"""
    $ErrorActionPreference = "Stop"
    Add-Type -AssemblyName System.Speech
    $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
        16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
        [System.Speech.AudioFormat.AudioChannel]::Mono)
    $voice.SelectVoice("Microsoft David Desktop")
    $pcm = [System.IO.MemoryStream]::new()
    $voice.SetOutputToAudioStream($pcm, $format)
    $voice.Speak($env:EDITH_TEST_PHRASE)
    $pcm.WriteTo([Console]::OpenStandardOutput())
    $voice.Dispose()
    $pcm.Dispose()
    """
    pcm = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script],
                                  env=dict(os.environ, EDITH_TEST_PHRASE=text), timeout=20)
    assert len(pcm) > 16000
    return bytes(6400) + pcm + bytes(32000)


@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("EDITH_TEST_STAGE_MODEL"),
                    reason="requires local Windows speech synthesis and an installed model")
def test_local_model_on_private_and_board_paths():
    from pilot.stage_service import StageService
    from test_stage import Output

    async def go():
        service = StageService(None, None, "speech", ".", Output(), os.environ["EDITH_TEST_STAGE_MODEL"])
        await service.load()
        assert service.room.reader
        r, m, log, clock = fixture(reader=service.room.reader)
        r.worker = service.room.worker
        for p in (a, b):
            m.choice(p, True)
        link(r)
        key = light(r, m, log)
        s = m.by_user[a]
        pcm = speech("I will send the prototype tomorrow.")
        for i in range(0, len(pcm)-FRAME, FRAME):
            if i % (FRAME*20) == 0:
                for p in (a, b):
                    r.receive(p, f"LIT {key}".encode())
            clock[0] += .02
            r.receive(a, b"M" + key.to_bytes(4, "big") + pcm[i:i+FRAME])
            r.tick()
        start = time.monotonic()
        await asyncio.gather(*s.jobs)
        print("Synthetic follow-up", s.items, "decode seconds", round(time.monotonic()-start, 2))
        assert any(t.get("when", "").casefold() == "tomorrow" and "prototype" in t["words"].lower()
                   for t in s.items)
        r.control("open", 0)
        assert not s.items and not m.drafts
        pcm = speech("How much does this battery cost?")
        start = time.monotonic()
        r.receive(b, b"ANON 4")
        for i in range(0, len(pcm)-FRAME, FRAME):
            r.receive(b, b"A" + (4).to_bytes(4, "big") + pcm[i:i+FRAME])
        r.receive(b, b"POST 4")
        await r.jobs[b][0]
        result = r.snapshot()["cards"]
        print("Synthetic question", result, "decode seconds", round(time.monotonic()-start, 2))
        assert len(result) == 1 and "battery" in result[0]["text"].lower() and not r.output.frames
        if os.getenv("EDITH_STAGE_DEVICE") == "cuda":
            start = time.monotonic()
            for i in range(8):
                r.attach(i, lambda _: None)
                r.receive(i, b"ANON 5")
                for j in range(0, len(pcm)-FRAME, FRAME):
                    r.receive(i, b"A" + (5).to_bytes(4, "big") + pcm[j:j+FRAME])
                r.receive(i, b"POST 5")
            await asyncio.gather(*(job for job, _ in r.jobs.values()))
            print("Eight more board questions", r.snapshot()["cards"], "seconds", round(time.monotonic()-start, 2))
            assert r.snapshot()["cards"][0]["count"] == 9
        # Use a full minute of PCM, with independent speech at the beginning
        # and near the hard cutoff. A single short decoder window loses the end.
        tail = speech("Where can we find the purple umbrella?")
        minute = pcm + bytes(60*16000*2-len(pcm)-len(tail)) + tail
        r.receive(b, b"ANON 6")
        for i in range(0, len(minute), FRAME):
            r.receive(b, b"A" + (6).to_bytes(4, "big") + minute[i:i+FRAME])
        r.receive(b, b"POST 6")
        await r.jobs[b][0]
        last = r.snapshot()["cards"][-1]["text"].lower()
        print("Minute bookends", last)
        assert "battery" in last and "umbrella" in last
        await service.shutdown()

    asyncio.run(go())
