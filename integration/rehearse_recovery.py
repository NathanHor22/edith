"""Rehearse local journal failover using synthetic records and offline stubs."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from .journal_snapshot import JOURNALS, restore_snapshot, take_snapshot
from .rehearse import assign, bearer, check, create_event, signed_receipt, sync, sync_and_return
from .rehearse_voice import sample_clip

from edith_venue import Settings, create_app
from edith_venue.db import connect
from edith_venue.delivery import DeliveryError
from edith_voice import VoiceStore, create_app as create_voice_app
from edith_voice import dispatch
from edith_voice.worker import work_one

EVENT = "synthetic-failover"


class CloudStub:
    def __init__(self):
        self.offline = True
        self.calls = []

    def put_export(self, payload, idempotency_key):
        assert payload["event_id"] == EVENT
        self.calls.append(idempotency_key)
        if self.offline:
            raise DeliveryError("network_error")


class RedisStub:
    """Model the pipeline's missing stream and same-reference cases in memory."""

    def __init__(self):
        self.streams = {}
        self.seen = {}
        self.entries = []

    def pipeline(self, *, transaction):
        assert transaction is False
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.entries.clear()

    def eval(self, script, key_count, stream, seen, ttl, *refs):
        assert script == dispatch.PUBLISH and key_count == 2 and ttl == dispatch.TTL
        self.entries.append((stream, seen, refs))

    def execute(self):
        counts = []
        for stream, seen, refs in self.entries:
            if stream not in self.streams:
                self.seen.pop(seen, None)
            previous = self.seen.setdefault(seen, set())
            fresh = [ref for ref in refs if ref not in previous]
            previous.update(fresh)
            self.streams.setdefault(stream, []).extend(fresh)
            counts.append(len(fresh))
        return counts


def seed_venue(client, settings, cloud, advance):
    path, headers = create_event(client, settings.admin_token, EVENT, [
        {"id": "sample-a", "role": "Visitor"}, {"id": "sample-b", "role": "Visitor"},
    ], "Sample")
    left = assign(client, path, headers, "sample-a", "badge-failover-a")
    right = assign(client, path, headers, "sample-b", "badge-failover-b")
    encounter = secrets.token_hex(16)
    approvals = (signed_receipt(left, right, encounter, share=("email",)),
                 signed_receipt(right, left, encounter, share=("phone",)))
    for badge, approval in zip((left, right), approvals, strict=True):
        sync(client, path, badge, approval)
        sync_and_return(client, path, headers, badge, [approval])
    finalise = {"operation_id": "freeze-failover"}
    frozen = check(client.post(f"{path}/finalise", headers=headers, json=finalise)).json()
    assert frozen["recipients"] == 2

    assert check(client.post(f"{path}/cloud-export/run", headers=headers)).json()["retrying"] == 1
    assert check(client.post(f"{path}/deliveries/run", headers=headers, json={"limit": 1})).json()["sent"] == 1
    cloud.offline = False
    advance(settings.retry_base_seconds + 1)
    assert check(client.post(f"{path}/cloud-export/run", headers=headers)).json()["done"] == 1
    assert cloud.calls == [f"{EVENT}:v1"] * 2
    return path, headers, approvals, finalise, frozen, left


def seed_voice(store, badge, staff):
    token = badge["credentials"]["device_token"]
    device = badge["device_id"]
    store.register_device(EVENT, device, token, store.clock() + 200)
    question = "recovery-question"
    audio = sample_clip(600)
    device_headers = {**bearer(token), "X-Device": device}
    with TestClient(create_voice_app(store, staff_token=staff)) as client:
        opened = check(client.post(f"/v1/events/{EVENT}/sessions", headers=bearer(staff), json={
            "room": "main", "operation": "recovery-talk",
        })).json()
        sid = opened["id"]
        permit = check(client.post(f"/v1/sessions/{sid}/permits", headers=device_headers,
                                   json={"question": question})).json()
        upload = {**device_headers, "X-Session": sid, "X-Permit": permit["token"],
                  "X-SHA256": sha256(audio).hexdigest()}
        path = f"/v1/questions/{question}/audio"
        receipt = check(client.put(path, headers=upload, content=audio)).json()
    return path, upload, audio, receipt


def verify_replayed_venue(client, snapshot):
    path, headers, approvals, finalise, frozen, _ = snapshot
    results = check(client.post(f"{path}/receipts", headers=headers,
                                json={"receipts": approvals})).json()["results"]
    assert [row["status"] for row in results] == ["duplicate", "duplicate"]
    assert {row["encounter_state"] for row in results} == {"saved"}
    assert check(client.post(f"{path}/finalise", headers=headers, json=finalise)).json() == frozen
    assert check(client.post(f"{path}/cloud-export/run", headers=headers)).json()["done"] == 0
    assert check(client.post(f"{path}/deliveries/run", headers=headers)).json()["sent"] == 1
    assert check(client.post(f"{path}/deliveries/run", headers=headers)).json()["sent"] == 0
    messages = check(client.get(f"{path}/test-inbox", headers=headers)).json()["messages"]
    assert len(messages) == len({row["delivery_key"] for row in messages}) == 2


def verify_replayed_voice(store, redis, staff, saved):
    path, upload, audio, receipt = saved
    with TestClient(create_voice_app(store, staff_token=staff)) as client:
        assert check(client.put(path, headers=upload, content=audio)).json() == receipt
        assert sum(dispatch.mirror_pending(store, redis, "offline-rehearsal").values()) == 1
        assert dispatch.mirror_pending(store, redis, "offline-rehearsal") == {}
        assert sum(len(refs) for refs in redis.streams.values()) == 1
        assert work_one(store, {audio: "One recovered fixture question"}.__getitem__)
        assert not work_one(store, {audio: "One recovered fixture question"}.__getitem__)
        assert dispatch.mirror_pending(store, redis, "offline-rehearsal") == {}


def require_failure(expected, call, *args):
    try:
        call(*args)
    except expected:
        return
    raise AssertionError(f"expected {expected.__name__}")


def main():
    if not __debug__:
        raise SystemExit("Run the rehearsal with Python assertions enabled.")
    now = 1000.0

    def clock():
        return now

    def advance(seconds):
        nonlocal now
        now += seconds

    with TemporaryDirectory(prefix="edith-failover-") as work:
        root = Path(work)
        source = root / "primary"
        source.mkdir()
        venue_db, voice_db = (source / name for name in JOURNALS)
        backup, standby = root / "snapshot", root / "standby"
        cloud, redis = CloudStub(), RedisStub()
        settings = Settings(database_path=str(venue_db), master_secret=secrets.token_bytes(32),
                            admin_token=secrets.token_urlsafe(32))
        primary = create_app(settings, clock=clock, cloud_sink=cloud)
        staff = secrets.token_urlsafe(32)
        with closing(connect(str(venue_db))) as anchor, closing(VoiceStore(voice_db, clock=clock)) as voice:
            anchor.execute("BEGIN")
            assert anchor.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
            with TestClient(primary) as client:
                venue_state = seed_venue(client, settings, cloud, advance)
            voice_state = seed_voice(voice, venue_state[-1], staff)
            assert sum(dispatch.mirror_pending(voice, redis, "offline-rehearsal").values()) == 1
            redis.streams.clear()
            for path in (venue_db, voice_db):
                assert path.with_name(path.name + "-wal").stat().st_size > 0
            take_snapshot(venue_db, voice_db, backup, EVENT)

        # The original services are closed before the standby opens either journal.
        require_failure(FileExistsError, restore_snapshot, backup, source, EVENT)
        require_failure(ValueError, restore_snapshot, backup, standby, "wrong-event")
        restore_snapshot(backup, standby, EVENT)
        require_failure(FileExistsError, restore_snapshot, backup, standby, EVENT)
        restored = replace(settings, database_path=str(standby / venue_db.name))
        with TestClient(create_app(restored, clock=clock, cloud_sink=cloud)) as client:
            verify_replayed_venue(client, venue_state)
        assert cloud.calls == [f"{EVENT}:v1"] * 2
        with closing(VoiceStore(standby / voice_db.name, clock=clock)) as voice:
            verify_replayed_voice(voice, redis, staff, voice_state)

        with (backup / voice_db.name).open("ab") as snapshot_file:
            snapshot_file.write(b"corrupt")
        require_failure(ValueError, restore_snapshot, backup, root / "corrupt-standby", EVENT)
    print("Offline failover restored both WAL journals and replayed receipts and wakeups without duplicate work.")


if __name__ == "__main__":
    main()
