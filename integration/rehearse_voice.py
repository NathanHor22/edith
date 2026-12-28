"""Use the real venue voice API and worker with two generated test clips."""

import hashlib
import io
import secrets
import struct
import sys
import wave
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice"))

from edith_voice import VoiceStore, create_app
from edith_voice.store import SHARDS
from edith_voice.worker import work_one


def sample_clip(amplitude):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sample:
        sample.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        sample.writeframes(struct.pack("<hh", amplitude, -amplitude) * 8000)
    return buffer.getvalue()


def rehearse_talk(database, event, badges):
    now = 1000.0
    store = VoiceStore(database, clock=lambda: now)
    staff_token = secrets.token_urlsafe(32)
    staff = {"Authorization": f"Bearer {staff_token}"}
    prefix = f"/v1/events/{event}"
    questions = {
        sample_clip(200): "Where can we find the demo?",
        sample_clip(400): "Synthetic duplicate for moderation",
    }
    try:
        with TestClient(create_app(store, staff_token=staff_token)) as client:
            for badge in badges:
                store.register_device(event, badge["device_id"], badge["credentials"]["device_token"], now + 3600)
            session = client.post(f"{prefix}/sessions", headers=staff, json={
                "room": "main", "operation": "synthetic-talk",
            }).raise_for_status().json()
            sid = session["id"]
            for index, (badge, audio) in enumerate(zip(badges[:2], questions, strict=True), 1):
                device, token = badge["device_id"], badge["credentials"]["device_token"]
                headers = {"Authorization": f"Bearer {token}", "X-Device": device}
                question = f"sample-question-{index}"
                url = f"/v1/sessions/{sid}/permits"
                permit = client.post(url, headers=headers, json={"question": question}).raise_for_status().json()
                upload_headers = {**headers, "X-Session": sid, "X-Permit": permit["token"],
                                  "X-SHA256": hashlib.sha256(audio).hexdigest()}
                upload_path = f"/v1/questions/{question}/audio"
                receipt = client.put(upload_path, headers=upload_headers, content=audio).raise_for_status().json()
                replay = client.put(upload_path, headers=upload_headers, content=audio).raise_for_status().json()
                assert replay == receipt
                assert client.get(f"{prefix}/moderation", headers=headers).status_code == 401

            assert work_one(store, questions.__getitem__)
            assert work_one(store, questions.__getitem__)
            assert not work_one(store, questions.__getitem__)
            rows = client.get(f"{prefix}/moderation", headers=staff).raise_for_status().json()
            assert len(rows) == 2
            assert all(row["state"] == "review" and row["has_audio"] for row in rows)
            for index, row in enumerate(rows, 1):
                review = client.post(f"/v1/sessions/{sid}/questions/{row['id']}/review", headers=staff, json={
                    "operation": f"rehearsal-review-{index}", "device": row["device"],
                    "decision": "approve" if row["transcript"] == next(iter(questions.values())) else "reject",
                })
                assert review.raise_for_status().json() == {"accepted": True}
            dashboard = client.get(f"/v1/sessions/{sid}/dashboard", headers=staff).raise_for_status().json()
            assert dashboard == {"groups": [{"text": "Where can we find the demo?", "count": 1}]}

            now += 8 * 86400
            store.purge()
            rows = client.get(f"{prefix}/moderation", headers=staff).raise_for_status().json()
            assert sorted(row["state"] for row in rows) == ["approved", "rejected"]
            assert all(not row["has_audio"] for row in rows)
            for row in rows:
                audio_url = f"/v1/sessions/{sid}/questions/{row['device']}/{row['id']}/audio"
                assert client.get(audio_url, headers=staff).status_code == 404
            now += 31 * 86400
            store.purge()
            assert client.get(f"{prefix}/moderation", headers=staff).raise_for_status().json() == []
    finally:
        store.close()
    print("Talk rehearsal reconciled two audio receipts, one approved question, and retention cleanup.")


def rehearse_room_uploads(database, event, badges, delayed):
    """Every badge uses the same local sequence number, with different test audio."""
    now = 1000.0
    token = secrets.token_urlsafe(32)
    staff = {"Authorization": f"Bearer {token}"}
    prefix = f"/v1/events/{event}"
    auth = {b["device_id"]: {"X-Device": b["device_id"],
                             "Authorization": "Bearer " + b["credentials"]["device_token"]}
            for b in badges}
    order = sorted(auth, key=lambda d: d in delayed)
    receipts, expected, clips = {}, {}, {}
    question = "local-1"
    with closing(VoiceStore(database, clock=lambda: now)) as store:
        for badge in badges:
            store.register_device(event, badge["device_id"], badge["credentials"]["device_token"], now + 3600)
        with TestClient(create_app(store, staff_token=token)) as client:
            session = client.post(f"{prefix}/sessions", headers=staff, json={
                "room": "main", "operation": "scaled-talk",
            }).raise_for_status().json()
            sid = session["id"]
            permits = f"/v1/sessions/{sid}/permits"
            request = {"question": question, "started_at": now}
            for start in range(0, len(order), store.lease_limit):
                batch = order[start:start + store.lease_limit]
                if batch[0] in delayed:
                    now = max(now, 1030.0)
                leases = {}
                for device in batch:
                    grant = client.post(permits, headers=auth[device], json=request).raise_for_status()
                    leases[device] = grant.json()["token"]
                following = start + len(batch)
                if following < len(order) and order[following] not in delayed:
                    wait = client.post(permits, headers=auth[order[following]], json=request)
                    assert wait.status_code == 429 and wait.headers["Retry-After"] == "1"
                for device in reversed(batch):
                    audio = sample_clip(300 + len(receipts))
                    digest = hashlib.sha256(audio).hexdigest()
                    headers = {**auth[device], "X-Session": sid, "X-Permit": leases[device],
                               "X-SHA256": digest}
                    upload = client.put(f"/v1/questions/{question}/audio", headers=headers, content=audio)
                    receipt = upload.raise_for_status().json()
                    assert receipt["sha256"] == digest and receipt["session"] == sid
                    receipts[device] = receipt
                    expected[device] = clips[digest] = f"Private fixture for {device}"
                now += 1

    # Simulate lost acknowledgements and a restarted service after session expiry.
    now += 600
    with closing(VoiceStore(database, clock=lambda: now)) as store:
        with TestClient(create_app(store, staff_token=token)) as client:
            for device in reversed(order):
                replay = client.post(permits, headers=auth[device], json=request).raise_for_status()
                assert replay.json() == {"receipt": receipts[device]}

            def read_fixture(audio):
                return clips.pop(hashlib.sha256(audio).hexdigest())

            for shard in range(SHARDS):
                while work_one(store, read_fixture, shard):
                    pass
            assert not clips
            rows = client.get(f"{prefix}/moderation", headers=staff).raise_for_status().json()
            assert len(rows) == len(badges) == len(receipts)
            assert all(row["id"] == question and row["state"] == "review" for row in rows)
            assert {row["device"]: row["transcript"] for row in rows} == expected
            dashboard = client.get(f"/v1/sessions/{sid}/dashboard", headers=staff).raise_for_status()
            assert dashboard.json() == {"groups": []}
    print(f"Reconciled {len(receipts)} audio uploads after restart across {SHARDS} queues. "
          "All fixture transcripts stayed private.")
