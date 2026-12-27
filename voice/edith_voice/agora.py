"""Persephone RT-STT control flow for Edith's venue worker and single-badge bench."""

import asyncio
import base64
import io
import logging
import os
import re
import secrets
import sqlite3
import sys
import time
import wave
from array import array
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, local

from .agora_captions import CaptionCollector
from .agora_rtc import media_bridge
from .agora_token import build_rtc_publisher_token
from .api import validate_wav
from .hosted import _normalized_wav
from .opus import validate_opus
from .rojak import Drafts

log = logging.getLogger(__name__)
PUBLISHER = 20001
CAPTION_BOT = 10002
API = "https://api.agora.io/api/speech-to-text/v1/projects/"


class AgoraError(Exception):
    """Only locally defined status codes may cross the provider boundary."""


@dataclass(frozen=True, repr=False)
class AgoraConfig:
    app_id: str
    certificate: str
    customer: str
    secret: str
    daily_max: int = 20

    @classmethod
    def from_env(cls):
        if os.environ.get("AGORA_LIVE_ENABLED", "").lower() != "true":
            raise AgoraError("AGORA_LIVE_ENABLED=true required for online speech")
        keys = ("AGORA_APP_ID", "AGORA_APP_CERTIFICATE", "AGORA_CUSTOMER_ID", "AGORA_CUSTOMER_SECRET")
        values = [os.environ.get(key, "").strip() for key in keys]
        if not all(values) or not all(re.fullmatch(r"[a-fA-F0-9]{32}", v) for v in values[:2]):
            raise AgoraError("missing or invalid Agora credentials")
        limit = os.environ.get("AGORA_DAILY_MAX_JOBS", "20")
        if not re.fullmatch(r"[1-9][0-9]{0,5}", limit):
            raise AgoraError("invalid daily job limit")
        return cls(*values, int(limit))


def reserve_job(limit, path=None):
    # All local shards, restarts and temporary bench databases share the counter.
    if path is None:
        path = Path.home() / ".edith" / "agora-budget.sqlite"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS usage(day INTEGER PRIMARY KEY, jobs INTEGER NOT NULL)")
        today = int(time.time() // 86400)
        db.execute("INSERT OR IGNORE INTO usage VALUES (?,0)", (today,))
        if not db.execute("UPDATE usage SET jobs=jobs+1 WHERE day=? AND jobs<?", (today, limit)).rowcount:
            raise AgoraError("daily job limit reached")


def _pcm(audio):
    if audio.startswith(b"OggS"):
        validate_opus(audio)
    wav = _normalized_wav(audio)
    validate_wav(wav)
    return wav[44:]


def _replay_pcm(pcm):
    # Quiet badge speech can produce no RTC captions. Raise the entire replay
    # by one constant factor, leaving the original WAV and local model alone.
    samples = array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    peak = max(abs(min(samples)), abs(max(samples)))
    if peak < 128 or peak >= 12288:
        return pcm
    gain = min(8.0, 12288 / peak)
    out = array("h", (round(v * gain) for v in samples))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


async def _settle(collector, *, timeout=8, quiet=2):
    # A long question can have multiple sentences. Wait past playback and never
    # accept an interim hypothesis as the final word.
    deadline = time.monotonic() + timeout
    last, changed = -1, time.monotonic()
    while time.monotonic() < deadline:
        if collector.updates != last:
            last, changed = collector.updates, time.monotonic()
        text = collector.transcript()
        if text and time.monotonic() - changed >= quiet:
            return text
        await asyncio.sleep(0.1)
    if not collector.updates:
        raise AgoraError("no usable caption packets")
    raise AgoraError("no settled final captions")


async def _ready(rest, agent, status):
    while status != "RUNNING":
        if status in ("STOPPING", "STOPPED", "FAILED"):
            raise AgoraError("agent stopped before playback")
        await asyncio.sleep(0.35)
        response = await rest.get(f"agents/{agent}")
        response.raise_for_status()
        status = response.json().get("status")


async def _leave(rest, agent):
    for _ in range(2):
        try:
            response = await rest.post(f"agents/{agent}/leave", json={})
            if response.is_success or response.status_code == 404:
                return
        except Exception:
            pass
    log.warning("Agora stop unconfirmed. Check the console for an idle STT agent.")


async def _transcribe(config, pcm, *, bridge=media_bridge, transport=None, reserve=reserve_job):
    import httpx

    reserve(config.daily_max)
    channel = "edith-" + secrets.token_hex(12)
    collector = CaptionCollector(PUBLISHER)

    def token(uid):
        return build_rtc_publisher_token(config.app_id, config.certificate, channel, uid, 300)

    auth = (config.customer, config.secret)
    async with httpx.AsyncClient(base_url=API + config.app_id + "/", auth=auth, transport=transport,
                                 timeout=5, follow_redirects=False, trust_env=False) as rest:
        async with bridge(collector) as page:
            await asyncio.wait_for(page.evaluate("options => edith.open(options)", {
                "appId": config.app_id, "channel": channel, "token": token(PUBLISHER),
                "uid": PUBLISHER, "bot": CAPTION_BOT,
            }), 15)
            body = {
                "name": channel, "languages": ["en-US"], "maxIdleTime": 10,
                "rtcConfig": {
                    "channelName": channel, "pubBotUid": str(CAPTION_BOT),
                    "pubBotToken": token(CAPTION_BOT), "subscribeAudioUids": [str(PUBLISHER)],
                },
            }
            # A timed-out join may already have started a paid job. Do not retry it.
            response = await rest.post("join", json=body)
            if not response.is_success:
                if response.status_code == 400 and "service is not enabled" in response.text.lower():
                    raise AgoraError("Real-Time Speech-to-Text disabled for this project")
                raise AgoraError(f"agent join HTTP {response.status_code}")
            data = response.json()
            agent = data.get("agent_id") or data.get("agentId")
            if not isinstance(agent, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", agent):
                raise AgoraError("missing agent ID")
            try:
                await asyncio.wait_for(_ready(rest, agent, data.get("status")), 10)
                sent = await asyncio.wait_for(page.evaluate("pcm => edith.play(pcm)",
                    base64.b64encode(pcm).decode("ascii")), len(pcm) / 32000 + 5)
                if sent * 2 != len(pcm):
                    raise AgoraError("incomplete RTC playback")
                return await _settle(collector)
            finally:
                await _leave(rest, agent)


def recognize(config, audio):
    pcm = _replay_pcm(_pcm(audio))
    try:
        return asyncio.run(asyncio.wait_for(_transcribe(config, pcm), 80))
    except AgoraError:
        raise
    except TimeoutError:
        raise AgoraError("timed out") from None
    except Exception:
        # SDK errors can contain request URLs, tokens or raw responses.
        raise AgoraError("RTC or REST unavailable") from None


class AgoraTranscriber:
    """An explicitly enabled event tries Whisper before any billable call."""

    def __init__(self, opted_in_events, primary):
        if isinstance(opted_in_events, str) or not opted_in_events or not all(opted_in_events):
            raise ValueError("explicit Agora event opt-in required")
        self.events = frozenset(opted_in_events)
        self.primary = primary
        # Only the single-clip bench reads this. Workers can share the adapter.
        self._status = local()
        # Keep a model outage from spawning a browser per GPU worker.
        self._slots = BoundedSemaphore(2)

    @property
    def last_provider(self):
        return getattr(self._status, "provider", None)

    def allows(self, event):
        return event in self.events

    def __call__(self, event, audio):
        if not self.allows(event):
            raise PermissionError("event has not enabled Agora")
        self._status.provider = None
        try:
            text = self.primary(audio)
        except Exception:
            # Do not log provider errors, which may contain private data.
            text = None
        if isinstance(text, Drafts) or (isinstance(text, str) and text.strip()):
            self._status.provider = "Local Whisper"
            return text
        # Resolve credentials only when needed. Bad configuration or an outage
        # must never block a healthy local transcription.
        if not self._slots.acquire(timeout=10):
            raise AgoraError("fallback busy")
        try:
            text = recognize(AgoraConfig.from_env(), audio)
        finally:
            self._slots.release()
        if not isinstance(text, str) or not text.strip():
            raise AgoraError("no final words")
        self._status.provider = "Agora"
        return text


def _test_wav(path):
    # Desktop speech synthesizers may emit extra RIFF chunks. Never forward
    # those tags or any bytes outside the declared audio samples.
    with wave.open(str(path), "rb") as source:
        if source.getparams()[:3] != (1, 2, 16000) or not 0 < source.getnframes() <= 80000:
            raise ValueError("use at most five seconds of 16 kHz mono PCM16")
        pcm = source.readframes(80000)
        if len(pcm) != source.getnframes() * 2:
            raise ValueError("incomplete test file")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(pcm)
    return buf.getvalue()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Test one short synthetic WAV with Agora, without fallback")
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--live", action="store_true", required=True, help="allow one billable test")
    args = parser.parse_args()
    try:
        audio = _test_wav(args.wav)
        print("Agora heard", recognize(AgoraConfig.from_env(), audio))
    except (AgoraError, ValueError, OSError, wave.Error, EOFError) as error:
        parser.exit(1, f"Agora test failed ({error})\n")


if __name__ == "__main__":
    main()
