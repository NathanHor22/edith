"""Host build of the badge's fixed-point encoder. Generated PCM only."""
import asyncio
import ctypes as c
import hashlib
import io
import os
import secrets
from array import array
from types import SimpleNamespace

import av
import httpx
import pytest

from edith_voice.opus import validate_opus
from pilot import questions
from test_pilot import new_event, provision, rig, session

CONTINUE = c.CFUNCTYPE(c.c_bool, c.c_void_p)


@pytest.fixture(scope="module")
def encode():
    path = os.environ.get("EDITH_OPUS_LIBRARY")
    if not path:
        pytest.skip("Run firmware/edith/audio/build-opus-test.ps1 for the native encoder tests")
    pack = c.CDLL(path).edith_voice_opus
    pack.argtypes = (c.c_char_p, c.c_size_t, c.c_uint32, c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p)
    pack.restype = c.c_size_t

    def convert(pcm, capacity=52000, keep_going=None):
        out = c.create_string_buffer(capacity + 16)
        before = hashlib.sha256(pcm).digest()
        written = pack(pcm, len(pcm), 43, out, capacity, keep_going, None)
        assert written <= capacity and out.raw[capacity:] == bytes(16)
        assert hashlib.sha256(pcm).digest() == before
        return out.raw[:written]

    return convert


def test_progressive_encoder_reads_only_published_pcm(encode):
    stream = c.CDLL(os.environ["EDITH_OPUS_LIBRARY"]).edith_voice_opus_stream
    ready_type = c.CFUNCTYPE(c.c_size_t, c.c_void_p, c.c_size_t)
    stream.argtypes = (c.c_void_p, c.c_uint32, c.c_void_p, c.c_size_t, ready_type, c.c_void_p)
    stream.restype = c.c_size_t
    for samples in (1, 319, 320, 321, 15896, 15897, 320000):
        pcm = (bytes(range(256)) * 2500)[:2 * samples]
        reference = encode(pcm)
        assert reference
        live = c.create_string_buffer(len(pcm))
        out = c.create_string_buffer(len(reference) + 16)
        requested = []

        @ready_type
        def publish(_, need):
            requested.append(need)
            start = need - 640
            live[start:need] = pcm[start:need]
            return min(len(pcm), need)

        n = stream(live, 43, out, len(reference), publish, None)
        assert n == len(reference) and out.raw == reference + bytes(16)
        assert requested == list(range(640, requested[-1] + 1, 640))

    # Cancellation during the final drain and inconsistent producer lengths
    # must not produce a valid clip.
    for values in ([640, 0], [641], [640, 638], [638, 640], [639]):
        replies = iter(values)
        invalid = ready_type(lambda *_: next(replies, 0))
        assert stream(live, 43, out, len(reference), invalid, None) == 0


@pytest.mark.parametrize("samples", [320, 321, 15896, 15897, 16000, 48800, 319999, 320000])
def test_duration_and_both_ends(encode, samples):
    # A short signal at either end makes a dropped final packet observable.
    signal = array("h", [8000] * 16 + [-8000] * 16).tobytes() * 5
    pcm = signal + bytes(2 * samples - len(signal) * 2) + signal
    data = encode(pcm)
    assert len(data) < len(pcm)
    if samples == 320000:
        assert len(data) == 51714
    validate_opus(data)
    decoded = array("f")
    with av.open(io.BytesIO(data), format="ogg") as stream:
        for frame in stream.decode(audio=0):
            assert frame.format.name in ("fltp", "flt")
            decoded.frombytes(bytes(frame.planes[0])[:frame.samples * 4])
    assert len(decoded) == samples * 3
    assert max(map(abs, decoded[:480])) > 0.025
    assert max(map(abs, decoded[-480:])) > 0.025


def test_encoder_bounds_cancel_and_corruption(encode):
    for pcm in (b"", b"x", bytes(640002)):
        assert not encode(pcm)
    pcm = bytes(32000)
    data = encode(pcm)
    assert not encode(pcm, len(data) - 1)
    assert encode(pcm, len(data)) == data
    polls = []

    @CONTINUE
    def cancelled(_):
        polls.append(1)
        return len(polls) < 4

    assert not encode(pcm, keep_going=cancelled)
    assert len(polls) == 4
    with pytest.raises(ValueError, match="checksum"):
        validate_opus(data[:-1] + bytes([data[-1] ^ 1]))


def test_full_badge_clip_to_private_review_queue(encode, rig, monkeypatch):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "conference", "synthetic-encoder")
    voice = provision(client, operator, badge)
    sid = session(client, "conference", operator)
    qid = secrets.token_hex(16)
    data = encode(bytes(range(256)) * 2500)
    digest = hashlib.sha256(data).hexdigest()
    clip = questions.CLIP.fullmatch(f"CLIP {sid} {qid} {digest} {len(data)} 23000")
    window = dict(id=sid, opens=clock[0], deadline=clock[0] + 60)
    clock[0] += 61
    monkeypatch.setattr(questions, "time", SimpleNamespace(time=lambda: clock[0]))
    commands = []

    class Badge:
        async def request(self, cmd, size=None):
            commands.append(cmd)
            if cmd.startswith("GET "):
                assert size == len(data)
                return data
            assert cmd == f"ACK {sid} {qid} {digest}"
            return b"SAVED"

    async def run():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://pilot") as http:
            assert await questions.collect(http, Badge(), voice, window, clip, asyncio.Semaphore(1)) == "saved"

    asyncio.run(run())
    assert commands == [f"GET {sid} {qid}", f"ACK {sid} {qid} {digest}"]
    with client.app.state.voice_store.transaction() as db:
        rows = db.execute("SELECT state,audio,digest FROM questions").fetchall()
        assert [tuple(row) for row in rows] == [("queued", data, digest)]
    screen = client.get(f"/voice/v1/sessions/{sid}/dashboard", headers=operator)
    assert screen.raise_for_status().json()["groups"] == []
