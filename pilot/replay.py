"""Drive the compiled badge receipt parser with synthetic samples, no serial device."""
import ctypes as c
import hashlib
import io
import time
from pathlib import Path
import wave

import httpx


class Question(c.Structure):
    _fields_ = [
        ("session", c.c_char_p), ("question", c.c_char_p), ("start", c.c_uint64),
        ("wav", c.c_char_p), ("size", c.c_size_t),
    ]


class Reply(c.Structure):
    _fields_ = [
        ("status", c.c_int), ("retry", c.c_uint),
        ("json", c.c_char * 512), ("length", c.c_size_t),
    ]


Request = c.CFUNCTYPE(None, c.c_void_p, c.c_char_p, c.c_char_p, c.c_char_p,
                      c.c_void_p, c.c_size_t, c.POINTER(Reply))
Wait = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_uint)


def sample(source):
    """Convert synthetic PCM with optional RIFF metadata to the badge's 44-byte header."""
    buffer = io.BytesIO()
    with wave.open(str(source), "rb") as wav, wave.open(buffer, "wb") as canonical:
        frames = wav.getnframes()
        if wav.getparams()[:3] != (1, 2, 16000) or not 0 < frames <= 320000:
            raise ValueError("use a mono PCM16 WAV at 16 kHz up to 20 seconds long")
        data = wav.readframes(frames)
        if len(data) != frames * 2:
            raise ValueError("incomplete sample")
        canonical.setparams(wav.getparams())
        canonical.writeframes(data)
    return buffer.getvalue()


def replay(library, client, identity, sid, data, *, lose_receipt=True, sleep=time.sleep):
    exchange = c.CDLL(str(Path(library).resolve(strict=True))).venue_exchange
    exchange.argtypes = [c.POINTER(Question), c.c_char_p, Request, Wait, c.c_void_p]
    exchange.restype = c.c_int
    packet = Question(sid.encode(), b"local-question", 0, data, len(data))
    digest = hashlib.sha256(data).hexdigest().encode()
    methods, failures = [], []

    @Request
    def transport(_, path, permit, sha, body, length, out):
        try:
            headers = {**identity, "Content-Type": "application/json", "Connection": "close"}
            if permit:
                headers.update({"X-Permit": permit.decode(), "X-Session": sid,
                                "X-SHA256": sha.decode(), "Content-Type": "audio/wav"})
            method = "PUT" if permit else "POST"
            methods.append(method)
            response = client.request(method, path.decode(), headers=headers, content=c.string_at(body, length))
            if response.status_code == 429:
                out.contents.status = 429
                out.contents.retry = max(0, min(60, int(response.headers["Retry-After"]))) * 1000
                return
            if response.status_code != 200 or len(response.content) >= 512:
                raise RuntimeError(f"unexpected badge response ({response.status_code})")
            if lose_receipt and permit and methods.count("PUT") == 1:
                return  # Simulate losing the acknowledgement after commit.
            out.contents.status = response.status_code
            out.contents.json = response.content
            out.contents.length = len(response.content)
        except httpx.TransportError:
            return  # A missing response leaves the C client's status at zero.
        except BaseException as exc:
            failures.append(exc)  # Never raise through the C callback.

    @Wait
    def wait(_, retry_ms):
        # Use the upper end of the firmware's 250–1000 ms jitter for repeatability.
        if failures:
            return False
        try:
            sleep(1 + retry_ms / 1000)
            return True
        except BaseException as exc:
            failures.append(exc)
            return False

    result = exchange(c.byref(packet), digest, transport, wait, None)
    if failures:
        raise failures[0]
    if result != 0:  # VENUE_DELIVERED
        raise RuntimeError(f"badge did not accept the receipt ({result})")
    return methods
