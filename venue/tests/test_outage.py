"""Venue restarts and outages: acknowledged records survive and replays are safe."""

import secrets
import sqlite3

from edith_venue import create_app
from edith_venue import db


def test_v1_desk_upgrade_preserves_existing_assignments(settings, make_venue):
    with sqlite3.connect(settings.database_path) as conn:
        conn.executescript(db.MIGRATIONS[0])
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO events(event_id, name, operator_token_hash, created_at) VALUES ('demo','e','h',1)")
        conn.execute("INSERT INTO registrants(event_id, registrant_id, name, delivery_email, updated_at)"
                     " VALUES ('demo','test','Test','test@example.test',1)")
        conn.execute("INSERT INTO devices VALUES ('badge', 'assigned')")
        conn.execute("INSERT INTO assignments(assignment_id, event_id, registrant_id, device_id, status,"
                     " consent_version, device_token_hash, issued_at, credential_expires_at)"
                     " VALUES ('assigned','demo','test','badge','active',1,'token',1,1000)")
    assert make_venue().client.get("/v1/health").json()["schema_version"] == 3
    with sqlite3.connect(settings.database_path) as conn:
        assert conn.execute("SELECT assignment_id, status, return_operation, return_deadline FROM assignments"
                            ).fetchone() == ("assigned", "active", None, None)


def test_restart_preserves_acknowledged_state_and_replays_safely(make_venue, settings):
    venue = make_venue()
    op = venue.create_event("restart-evt")
    venue.import_csv("restart-evt", op)
    a = venue.assign("restart-evt", op, "syn-a", "badge-a")
    b = venue.assign("restart-evt", op, "syn-b", "badge-b")
    enc = secrets.token_hex(16)
    ra, rb = a.receipt(enc, b), b.receipt(enc, a)
    assert venue.sync("restart-evt", a, ra)[0]["status"] == "accepted"
    del venue  # laptop power-cycled: a new process opens the same journal

    restarted = make_venue()
    assert restarted.client.get("/v1/health").json()["schema_version"] == 3
    # Old credentials still work, the first receipt is remembered, the badge simply retries all.
    results = restarted.sync("restart-evt", a, ra, rb)
    assert [r["status"] for r in results] == ["duplicate", "accepted"]
    assert results[1]["encounter_state"] == "saved"
    # Same operation IDs are recognised across restarts.
    r = restarted.client.post(
        "/v1/events/restart-evt/assignments",
        json={"operation_id": "op-repeat-0001", "registrant_id": "syn-c", "device_id": "badge-c"},
        headers=op,
    )
    again = make_venue().client.post(
        "/v1/events/restart-evt/assignments",
        json={"operation_id": "op-repeat-0001", "registrant_id": "syn-c", "device_id": "badge-c"},
        headers=op,
    )
    assert r.json() == again.json()


def test_database_runs_in_wal_mode(venue, settings):
    conn = sqlite3.connect(settings.database_path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()


def test_cloud_outage_never_blocks_local_operations(make_venue, settings, clock):
    from edith_venue.delivery import DeliveryError

    class Down:
        def put_export(self, payload, key):
            raise DeliveryError("network_error")

    venue = make_venue(cloud_sink=Down())
    op = venue.create_event("offline-evt")
    venue.import_csv("offline-evt", op)
    a, b = (venue.assign("offline-evt", op, f"syn-{x}", f"badge-{x}") for x in "ab")
    enc = secrets.token_hex(16)
    venue.sync("offline-evt", a, a.receipt(enc, b), b.receipt(enc, a))
    for badge in (a, b):
        assert venue.give_back("offline-evt", op, badge).status_code == 200
    assert venue.finalise("offline-evt", op).status_code == 200
    assert venue.client.post("/v1/events/offline-evt/deliveries/run", headers=op).json()["sent"] == 2
    for _ in range(settings.max_delivery_attempts):
        venue.client.post("/v1/events/offline-evt/cloud-export/run", headers=op)
        clock.advance(settings.retry_max_seconds)
    status = venue.client.get("/v1/events/offline-evt/cloud-export", headers=op).json()
    assert status["counts"] == {"failed": 1} and status["jobs"][0]["last_error"] == "network_error"
    assert venue.client.post("/v1/events/offline-evt/cloud-export/retry-failed", headers=op).json() == {"requeued": 1}


def test_app_refuses_to_start_without_secrets(monkeypatch, tmp_path):
    import pytest

    from edith_venue.config import ConfigError

    monkeypatch.delenv("EDITH_VENUE_SECRET", raising=False)
    monkeypatch.delenv("EDITH_VENUE_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("EDITH_VENUE_DB", str(tmp_path / "x.sqlite3"))
    with pytest.raises(ConfigError):
        create_app()
