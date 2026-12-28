"""Synthetic only. No badge, private worker state or model download."""
import asyncio
from contextlib import nullcontext
from dataclasses import replace
import os
from types import SimpleNamespace

import pytest

from edith_voice.rojak import Drafts
from pilot import latency
from test_pilot import clip


def test_timing_starts_at_usable_capture_and_keeps_ack_separate():
    timing = latency.Timing()
    timing.diagnostic(b"question: stop plus frames 55 below 2", 10)
    timing.diagnostic(b"question: capture ESP_OK, 35244 bytes, weak 1, clipping 0", 11)
    assert not timing.closed
    timing.diagnostic(b"I (50) question: capture ESP_OK, 35244 bytes, weak 0, clipping 0", 12)
    timing.diagnostic(b"post-mic ms encode 51 digest 17 card 120 commit 12 opus 1 backed 1", 12.2)
    timing = replace(timing, announced=12.5, fetched=12.7, saved=14.4, decoded_from=13, decoded_to=14)
    assert timing.report(12.8, 14.05, 14.1) == {
        "badge_prepare": 200, "to_clip": 500, "fetch": 200, "to_receipt": 800,
        "worker_wait": 200, "decode": 1000, "speaker_render": 50,
        "to_speaker": 2050, "to_moderator": 2100, "to_saved": 2400,
    }
    for missing in ("closed", "announced", "fetched", "decoded_from", "decoded_to", "saved"):
        with pytest.raises(ValueError):
            replace(timing, **{missing: 0}).report(12.8, 14.05, 14.1)
    with pytest.raises(ValueError):
        timing.report(12.8, 13.95, 14.1)
    with pytest.raises(ValueError):
        timing.report(12.8, None, 14.1)


def test_only_ack_counts_as_saved():
    class Radio:
        async def request(self, operation, size):
            return b"SAVED"

    timing = latency.Timing()
    radio = latency.TimedRadio(Radio(), timing)
    asyncio.run(radio.request("POLL"))
    assert not timing.saved
    asyncio.run(radio.request("ACK example"))
    assert timing.saved


def test_separate_physical_and_synthetic_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("EDITH_VENUE_SECRET", raising=False)
    for mode in ([], ["--live-usb", "COM1"], ["--live-usb", "COM1", "--synthetic", "test.wav"],
                 ["--synthetic", "test.wav", "--state", str(tmp_path)]):
        with pytest.raises(SystemExit):
            latency.arguments(["--model", "unused", *mode])


def test_live_probe_uses_own_loop_and_returns_badge_on_failure(tmp_path, monkeypatch):
    # The synchronous browser API runs inside its own asyncio loop.
    # Both the USB transport and Wi-Fi are simulated here.
    events = []
    args = SimpleNamespace(live_usb="test", state=tmp_path, font="test")
    monkeypatch.setenv("EDITH_WIFI_SSID", "test")
    monkeypatch.setenv("EDITH_WIFI_PASSPHRASE", "synthetic")
    monkeypatch.setattr(latency, "connected_id", lambda _: "unit")
    monkeypatch.setattr(latency, "usb", lambda _: nullcontext(object()))
    monkeypatch.setattr(latency.kube32, "identity", lambda *_: ("test", b"key"))
    health = SimpleNamespace(storage=True, version="0.46.0")
    monkeypatch.setattr(latency.kube32, "verify_wire", lambda *_: health)
    monkeypatch.setattr(latency, "exchange", lambda _, cmd, expected: events.append(cmd))
    monkeypatch.setattr(latency, "Desk", lambda *_: SimpleNamespace(
        issue=lambda *_: events.append("issue"), release=lambda: events.append("release")))
    link = SimpleNamespace(device="unit")
    monkeypatch.setattr(latency.wireless, "setup", lambda *_: ("test", link, b"key"))

    async def probe(_):
        events.append("probe")
        return 1.0

    monkeypatch.setattr(latency.questions, "probe", probe)
    desk = SimpleNamespace()
    desk.get = lambda _: desk
    desk.raise_for_status = lambda: desk
    desk.json = lambda: {"public_key": "test"}

    async def run():
        with latency.enrolled(args, b"test", desk, "test", {"device": "assignment", "expires": 100}, "unit"):
            raise RuntimeError("simulated interruption")

    with pytest.raises(RuntimeError, match="simulated interruption"):
        asyncio.run(run())
    assert events == ["I STATUS", "A NET", "issue", "probe", "release", "I STATUS", "A OFF", "A NET"]
    (tmp_path / "test.wifi").write_text("existing")
    with pytest.raises(ValueError, match="no existing profile"):
        asyncio.run(run())
    assert (tmp_path / "test.wifi").read_text() == "existing"


@pytest.mark.skipif(os.getenv("EDITH_DISPLAY_TEST") != "1", reason="requires a local browser")
def test_private_rehearsal_observes_render_without_publishing(tmp_path, monkeypatch, capsys):
    source = tmp_path / "test.wav"
    source.write_bytes(clip())
    args = latency.arguments(["--model", "unused", "--synthetic", str(source)])
    monkeypatch.setattr(latency, "enrolled", lambda *_: pytest.fail("unexpected hardware access"))
    calls = []

    def model(audio):
        calls.append(audio)
        return Drafts("Private test wording", None, missing="alternate")

    result = latency.run(args, model)
    assert calls == [clip()]
    assert result["badge_prepare"] is None
    assert result["to_receipt"] <= min(result["to_speaker"], result["to_moderator"])
    output = capsys.readouterr().out
    assert "Private test wording" not in output
    assert "Missing alternate" in output
