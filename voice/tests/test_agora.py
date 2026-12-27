"""No live credentials, network calls or paid work in these tests."""

import asyncio
import base64
import io
import json
import os
import struct
import time
import wave
import zlib
from contextlib import asynccontextmanager

import httpx
import pytest

from edith_voice import agora
from edith_voice.agora_captions import CaptionCollector
from edith_voice.agora_token import build_rtc_publisher_token

CONFIG = agora.AgoraConfig("a" * 32, "b" * 32, "account", "test-secret")


def wav(seconds=1):
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(struct.pack("<hh", 1800, -1800) * (8000 * seconds))
    return out.getvalue()


def packet(seq, word, *, final=True, uid=20001):
    # A minimal audio2text Text with one Word, sequence and publisher.
    content = bytes([10, len(word)]) + word.encode() + bytes([32, int(final)])
    return bytes([24, seq, 32, uid & 127 | 128, (uid >> 7) & 127 | 128, uid >> 14,
                  82, len(content)]) + content


def test_collector_orders_deduplicates_and_waits_for_final():
    c = CaptionCollector(20001)
    c.feed(packet(2, "two"))
    c.feed(packet(1, "one"))
    c.feed(packet(2, "two"))
    for bad in (packet(3, "wrong", uid=20002), packet(3, "truncated") + b"\x80",
                b'{"data_type":"translate","text":"other","final":true}',
                b'{"words":[null]}', b"\xff" * 100, b"\x52\x01\x08"):
        c.feed(bad)
    assert c.transcript() == "one two"
    c.feed(packet(3, "unfinished", final=False))
    assert not c.transcript()
    c.feed(packet(3, "three"))
    assert c.transcript() == "one two three"
    c.feed(b'{"seqnum":4,"sentence_id":40,"text":"focus","is_final":true}')
    c.feed(b'{"seqnum":5,"sentence_id":40,"text":"four","final":true}')
    assert c.transcript() == "one two three four"


def test_interim_only_times_out_and_late_results_are_isolated():
    c = CaptionCollector(20001)
    c.feed(packet(1, "unfinished", final=False))
    with pytest.raises(agora.AgoraError, match="final captions"):
        asyncio.run(agora._settle(c, timeout=0.02, quiet=0))
    c.feed(packet(2, "late"))
    assert not CaptionCollector(20001).transcript()


def test_missing_packets_distinct_from_unfinished_words():
    with pytest.raises(agora.AgoraError, match="no usable caption packets"):
        asyncio.run(agora._settle(CaptionCollector(20001), timeout=0))


@pytest.mark.parametrize("peak,expected", [(0, 0), (33, 33), (500, 4000), (1663, 12288),
                                           (12288, 12288), (32767, 32767)])
def test_rtc_level_adjustment_has_fixed_gain_and_preserves_original(peak, expected):
    raw = struct.pack("<4h", -peak, 0, peak, peak // 2)
    adjusted = agora._replay_pcm(raw)
    values = struct.unpack("<4h", adjusted)
    assert values[:3] == (-expected, 0, expected)
    assert abs(values[3] - (peak // 2) * expected / max(1, peak)) <= 1
    assert struct.unpack("<h", raw[:2])[0] == -peak
    full_scale = struct.pack("<h", -32768)
    assert agora._replay_pcm(full_scale) == full_scale


def test_tokens_are_short_lived_and_bound_to_one_channel_and_uid():
    a = build_rtc_publisher_token(CONFIG.app_id, CONFIG.certificate, "channel-a", 20001, 300)
    b = build_rtc_publisher_token(CONFIG.app_id, CONFIG.certificate, "channel-a", 10002, 300)
    assert a.startswith("007") and b.startswith("007") and a != b
    raw = zlib.decompress(base64.b64decode(a[3:]))
    assert raw.endswith(b"channel-a\x05\x0020001")
    assert CONFIG.certificate.encode() not in raw
    issued, ttl = struct.unpack_from("<II", raw, 68)
    assert abs(time.time() - issued) < 5 and ttl == 300


def test_credit_guard_shared_across_restarts(tmp_path, monkeypatch):
    path = tmp_path / "budget.sqlite"
    monkeypatch.setattr(agora.time, "time", lambda: 500)
    agora.reserve_job(1, path)
    with pytest.raises(agora.AgoraError, match="daily"):
        agora.reserve_job(1, path)
    monkeypatch.setattr(agora.time, "time", lambda: 86500)
    agora.reserve_job(1, path)


@pytest.mark.parametrize("fault", ["ok", "rtc", "forbidden", "disabled", "starting", "playback", "cancel", "leave"])
def test_one_agent_per_clip_and_bounded_cleanup(fault, caplog):
    calls = []
    opened = {}
    audio = wav(20)
    pcm = agora._pcm(audio)

    @asynccontextmanager
    async def bridge(collector):
        class Page:
            async def evaluate(self, expression, data):
                if "edith.open" in expression:
                    calls.append("open")
                    opened.update(data)
                    if fault == "rtc":
                        raise OSError("disconnected")
                else:
                    assert "edith.play" in expression and base64.b64decode(data) == audio[44:]
                    calls.append("play")
                    if fault == "cancel":
                        raise asyncio.CancelledError()
                    if fault == "playback":
                        raise OSError("playback interrupted")
                    collector.feed(packet(1, "final"))
                    asyncio.get_running_loop().call_later(0.1, collector.feed, packet(2, "word"))
                    return len(pcm) // 2
        try:
            yield Page()
        finally:
            calls.append("close")

    def rest(request):
        assert request.url.host == "api.agora.io" and request.headers["Authorization"].startswith("Basic ")
        if request.url.path.endswith("/join"):
            calls.append("join")
            assert request.method == "POST"
            body = json.loads(request.content)
            rtc = body["rtcConfig"]
            assert body["languages"] == ["en-US"] and body["maxIdleTime"] == 10
            assert rtc["channelName"] == opened["channel"]
            assert rtc["subscribeAudioUids"] == [str(opened["uid"])]
            assert rtc["pubBotUid"] == str(opened["bot"]) and rtc["pubBotToken"] != opened["token"]
            if fault == "forbidden":
                return httpx.Response(403, text=CONFIG.secret)
            if fault == "disabled":
                return httpx.Response(400, json={"detail": "This service is not enabled for the current project."})
            return httpx.Response(200, json={"agent_id": "abc-1", "status": "STARTING"})
        if request.url.path.endswith("/agents/abc-1/leave"):
            calls.append("leave")
            assert request.method == "POST"
            return httpx.Response(500 if fault == "leave" else 200)
        assert request.url.path.endswith("/agents/abc-1") and request.method == "GET"
        calls.append("ready")
        return httpx.Response(200, json={"status": "FAILED" if fault == "starting" else "RUNNING"})

    async def run():
        return await agora._transcribe(CONFIG, pcm, bridge=bridge, transport=httpx.MockTransport(rest),
                                       reserve=lambda limit: calls.append("reserve"))

    if fault in ("ok", "leave"):
        assert asyncio.run(run()) == "final word"
    else:
        error_type = {"cancel": asyncio.CancelledError, "rtc": OSError, "playback": OSError}
        with pytest.raises(error_type.get(fault, agora.AgoraError)) as caught:
            asyncio.run(run())
        if fault == "disabled":
            assert "disabled for this project" in str(caught.value)
    expected = ["reserve", "open"]
    if fault != "rtc":
        expected += ["join"]
        if fault not in ("forbidden", "disabled"):
            expected += ["ready"]
            if fault != "starting":
                expected += ["play"]
            expected += ["leave"] * (2 if fault == "leave" else 1)
    assert calls == expected + ["close"]
    assert CONFIG.secret not in caplog.text and CONFIG.certificate not in str(opened)


def test_canary_only_reads_a_short_complete_clip(tmp_path):
    path = tmp_path / "test.wav"
    path.write_bytes(wav(5))
    assert agora._test_wav(path) == wav(5)
    path.write_bytes(wav(6))
    with pytest.raises(ValueError, match="five seconds"):
        agora._test_wav(path)
    path.write_bytes(wav(1)[:-2])
    with pytest.raises(ValueError, match="incomplete"):
        agora._test_wav(path)


def test_unconfigured_and_invalid_inputs_cannot_start_a_job(monkeypatch):
    monkeypatch.delenv("AGORA_LIVE_ENABLED", raising=False)
    with pytest.raises(agora.AgoraError, match="ENABLED"):
        agora.AgoraConfig.from_env()
    monkeypatch.setenv("AGORA_LIVE_ENABLED", "true")
    monkeypatch.delenv("AGORA_APP_ID", raising=False)
    with pytest.raises(agora.AgoraError, match="credentials"):
        agora.AgoraConfig.from_env()
    for invalid in (b"", wav(21), wav()[:-1], b"OggS"):
        with pytest.raises(ValueError):
            agora.recognize(CONFIG, invalid)


@pytest.mark.skipif(os.getenv("EDITH_RTC_OFFLINE_TEST") != "1", reason="requires staged browser and SDK")
def test_real_sdk_local_replay_without_network():
    async def run():
        async with agora.media_bridge(CaptionCollector(20001), offline=True) as page:
            assert await page.evaluate("AgoraRTC.VERSION") == "4.25.0"
            assert not await page.evaluate("document.featurePolicy.allowsFeature('microphone')")
            pcm = agora._pcm(wav(20))
            start = time.monotonic()
            assert await page.evaluate("data => edith.play(data)", base64.b64encode(pcm).decode()) == 320000
            assert 19 < time.monotonic() - start < 26
    asyncio.run(asyncio.wait_for(run(), 45))
