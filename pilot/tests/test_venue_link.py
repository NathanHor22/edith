"""Run the badge's C permit/receipt client against the mounted pilot without a radio."""

import os
from pathlib import Path

import pytest

from edith_voice import VoiceStore
from edith_voice.worker import LocalWhisper, work_one
from pilot.replay import replay, sample
from test_pilot import checked, clip, new_event, provision, rig, session


def test_badge_permit_receipt_recovery_and_review(rig, tmp_path):
    library = os.environ.get("EDITH_PROTOCOL_LIBRARY")
    if not library:
        pytest.skip("Build the optional native protocol library and set EDITH_PROTOCOL_LIBRARY")
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "link-test", "sample-device")
    identity = provision(client, operator, badge)
    sid = session(client, "link-test", operator)
    question = "local-question"
    source = os.environ.get("EDITH_SYNTHETIC_WAV")
    model = os.environ.get("EDITH_LOCAL_MODEL")
    assert bool(source) == bool(model), "Supply both a synthetic WAV and a local model, or neither"
    data = sample(source) if source else clip()
    methods = replay(library, client, identity, sid, data)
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
