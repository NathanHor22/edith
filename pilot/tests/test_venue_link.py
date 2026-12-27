"""Run the badge's C permit/receipt client against the mounted pilot without a radio."""

import ctypes as c
import hashlib
import io
import os
from pathlib import Path
import wave

import pytest

from edith_voice import VoiceStore
from edith_voice.worker import LocalWhisper, work_one
from test_pilot import checked, clip, new_event, provision, rig, session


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


def test_badge_permit_receipt_recovery_and_review(rig, tmp_path):
    library = os.environ.get("EDITH_PROTOCOL_LIBRARY")
    if not library:
        pytest.skip("Build the optional native protocol library and set EDITH_PROTOCOL_LIBRARY")
    exchange = c.CDLL(str(Path(library).resolve())).venue_exchange
    exchange.argtypes = [c.POINTER(Question), c.c_char_p, Request, Wait, c.c_void_p]
    exchange.restype = c.c_int
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "link-test", "sample-device")
    identity = provision(client, operator, badge)
    sid = session(client, "link-test", operator)
    question = "local-question"
    source = os.environ.get("EDITH_SYNTHETIC_WAV")
    model = os.environ.get("EDITH_LOCAL_MODEL")
    assert bool(source) == bool(model), "Supply both a synthetic WAV and a local model, or neither"
    data = clip()
    if source:
        # Desktop synthesizers can add extra RIFF chunks. Emit the same
        # canonical 44-byte PCM header used by the badge.
        buffer = io.BytesIO()
        with wave.open(source, "rb") as wav, wave.open(buffer, "wb") as canonical:
            assert wav.getparams()[:3] == (1, 2, 16000) and wav.getnframes() <= 320000
            canonical.setparams(wav.getparams())
            canonical.writeframes(wav.readframes(wav.getnframes()))
        data = buffer.getvalue()
    packet = Question(sid.encode(), question.encode(), 0, data, len(data))
    digest = hashlib.sha256(data).hexdigest().encode()
    methods, failures = [], []

    @Request
    def transport(_, path, permit, sha, body, length, out):
        # Only the badge's HTTP adapter is replaced. Exercise the exact on-wire
        # JSON and receipt parser, including recovery after a committed PUT.
        try:
            headers = {**identity, "Content-Type": "application/json"}
            if permit:
                headers.update({"X-Permit": permit.decode(), "X-Session": sid,
                                "X-SHA256": sha.decode(), "Content-Type": "audio/wav"})
            method = "PUT" if permit else "POST"
            methods.append(method)
            response = client.request(method, path.decode(), headers=headers, content=c.string_at(body, length))
            assert response.status_code == 200
            assert len(response.content) < 512
            if permit and methods.count("PUT") == 1:
                return  # drop the acknowledgement after the durable commit
            out.contents.status = response.status_code
            out.contents.json = response.content
            out.contents.length = len(response.content)
        except Exception as exc:
            failures.append(exc)  # exceptions must not escape a ctypes callback

    result = exchange(c.byref(packet), digest, transport, Wait(lambda *_: True), None)
    assert not failures, failures
    assert result == 0  # VENUE_DELIVERED
    assert methods == ["POST", "PUT", "POST"]
    store = VoiceStore(tmp_path / "voice.sqlite3", clock=lambda: clock[0])
    try:
        with store.transaction() as db:
            rows = db.execute("SELECT shard, audio FROM questions").fetchall()
            assert len(rows) == 1 and rows[0]["audio"] == data
        recognizer = LocalWhisper(str(Path(model).resolve(strict=True))) if model else lambda _: "Test question"
        assert work_one(store, recognizer, rows[0]["shard"])
    finally:
        store.close()
    base = f"/voice/v1/sessions/{sid}"
    pending = checked(client.get("/voice/v1/events/link-test/moderation", headers=operator))
    assert len(pending) == 1 and pending[0]["transcript"]
    assert checked(client.get(f"{base}/dashboard", headers=operator)) == {"groups": []}
    review = {"operation": "accept", "device": identity["X-Device"], "decision": "approve"}
    for _ in range(2):
        checked(client.post(f"{base}/questions/{question}/review", headers=operator, json=review))
    assert checked(client.get(f"{base}/dashboard", headers=operator)) == {
        "groups": [{"text": pending[0]["transcript"], "count": 1}]
    }
