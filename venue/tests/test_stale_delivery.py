import secrets

from conftest import ROSTER
from edith_venue import db


class RecordingSink:
    def __init__(self):
        self.exports = []

    def put_export(self, payload, idempotency_key):
        self.exports.append((payload, idempotency_key))


def prepare(make_venue, sink):
    venue = make_venue(cloud_sink=sink)
    event = "synthetic-stale"
    operator = venue.create_event(event)
    assert venue.import_csv(event, operator).status_code == 200
    left = venue.assign(event, operator, "syn-a", "badge-stale-a")
    right = venue.assign(event, operator, "syn-b", "badge-stale-b")
    encounter = secrets.token_hex(16)
    venue.sync(event, left, left.receipt(encounter, right), right.receipt(encounter, left))
    assert venue.finalise(event, operator, allow_unreturned=True).json()["recipients"] == 2
    return venue, event, operator, left, right, encounter


def test_late_undo_stops_frozen_version_before_handoff(make_venue):
    sink = RecordingSink()
    venue, event, operator, left, right, encounter = prepare(make_venue, sink)
    venue.sync(event, right, right.receipt(encounter, left, kind="revoke", share=[]))
    prefix = f"/v1/events/{event}"
    assert venue.client.post(f"{prefix}/cloud-export/run", headers=operator).json()["failed"] == 1
    assert sink.exports == []
    cloud = venue.client.get(f"{prefix}/cloud-export", headers=operator).json()
    assert cloud["jobs"][0]["last_error"] == "finalisation_stale"
    assert venue.client.post(f"{prefix}/deliveries/run", headers=operator).json()["failed"] == 2
    assert venue.client.get(f"{prefix}/test-inbox", headers=operator).json() == {"messages": []}


def test_changed_contact_value_is_outside_original_consent(make_venue):
    sink = RecordingSink()
    venue, event, operator, left, right, _ = prepare(make_venue, sink)
    changed = ROSTER.replace("alpha@example.test", "new-contact@example.test")
    assert venue.import_csv(event, operator, changed).json()["consent_changed"] == 1
    prefix = f"/v1/events/{event}"
    preview = venue.client.get(f"{prefix}/preview", headers=operator).json()["export"]
    recipients = {r["assignment_id"]: r["contacts"] for r in preview["recipients"]}
    contact, = recipients[right.assignment_id]
    assert "email" not in contact
    assert contact["phone"] == "+44 20 7946 0001"
    assert contact["linkedin"] == "https://www.linkedin.com/in/synthetic-guest-alpha"
    assert recipients[left.assignment_id][0]["email"] == "bravo@example.test"
    assert venue.client.post(f"{prefix}/cloud-export/run", headers=operator).json()["failed"] == 1
    assert sink.exports == []


def test_permission_migration_upgrades_existing_venue_database(tmp_path, monkeypatch):
    conn = db.connect(str(tmp_path / "prior.sqlite"))
    try:
        migrations = db.MIGRATIONS
        with monkeypatch.context() as patch:
            patch.setattr(db, "MIGRATIONS", migrations[:2])
            assert db.migrate(conn) == 2
        conn.execute("INSERT INTO events (event_id,name,operator_token_hash,created_at) VALUES (?,?,?,?)",
                     ("synthetic", "Synthetic", "fake-test-value", 0))
        conn.execute(
            "INSERT INTO registrants (event_id,registrant_id,name,delivery_email,consent_version,updated_at)"
            " VALUES (?,?,?,?,?,?)", ("synthetic", "guest", "Sample", "sample@example.test", 4, 0),
        )
        assert db.migrate(conn) == len(migrations)
        conn.execute("UPDATE registrants SET contact_email = ?, consent_version = 5", ("new@example.test",))
        assert tuple(conn.execute(
            "SELECT email_consent_version, phone_consent_version, linkedin_consent_version FROM registrants"
        ).fetchone()) == (5, 4, 4)
    finally:
        conn.close()
