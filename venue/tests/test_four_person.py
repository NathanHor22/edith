"""Small-event release evidence: four people check in, meet, undo, go offline, return badges and
receive exactly the permitted contact lists in test inboxes (docs/EDITH.md, batches 10-14)."""

import secrets

from edith_venue.db import connect
from edith_venue.delivery import DeliveryError, TestInboxTransport


class CloudOutage:
    """Fake cloud endpoint: down for the first `down` calls, then records payloads by key."""

    def __init__(self, down: int) -> None:
        self.down, self.calls, self.received = down, 0, {}

    def put_export(self, payload, idempotency_key):
        self.calls += 1
        if self.calls <= self.down:
            raise DeliveryError("network_error")
        self.received[idempotency_key] = payload


def test_four_person_event(make_venue, settings, clock):
    cloud = CloudOutage(down=2)
    venue = make_venue(cloud_sink=cloud)
    e = "four-person-trial"
    op = venue.create_event(e, "Four Person Trial")
    assert venue.import_csv(e, op).json()["created"] == 5

    # Check-in: four badges (Echo is registered but never arrives).
    a, b, c, d = (venue.assign(e, op, f"syn-{x}", f"badge-{x}-01") for x in "abcd")

    # 1. Alpha and Bravo meet; both badges sync promptly.
    ab = secrets.token_hex(16)
    assert venue.sync(e, a, a.receipt(ab, b))[0]["encounter_state"] == "pending"
    assert venue.sync(e, b, b.receipt(ab, a))[0]["encounter_state"] == "saved"

    # 2. Charlie and Delta meet, then Delta presses undo. Charlie's approval reaches the venue
    #    after the undo (reversed sync order): undo still wins.
    cd = secrets.token_hex(16)
    rc, rd, undo = c.receipt(cd, d), d.receipt(cd, c), d.receipt(cd, c, kind="revoke", share=[])
    venue.sync(e, d, rd, undo)

    # 3. Charlie's badge is out of Wi-Fi range. Charlie meets Alpha, who restricts sharing to
    #    email for this meeting; Alpha's badge carries Charlie's receipt to the venue.
    ac = secrets.token_hex(16)
    ra, rc2 = a.receipt(ac, c, share=["email"]), c.receipt(ac, a)
    assert [x["status"] for x in venue.sync(e, a, ra, rc2)] == ["accepted", "accepted"]

    # 4. Bravo and Delta meet while the venue is unreachable for both: nothing syncs yet.
    bd = secrets.token_hex(16)
    b.receipt(bd, d)
    d.receipt(bd, b)

    # Charlie comes back in range and syncs everything; repeats are acknowledged as duplicates.
    late = venue.sync(e, c, rc, rc2)
    assert [x["status"] for x in late] == ["accepted", "duplicate"]
    assert late[0]["encounter_state"] == "revoked"

    # Finalising with badges still out is refused.
    assert venue.finalise(e, op).json()["error"]["code"] == "unreturned_devices"

    # Return desk: each journal is uploaded, accounted for and the wipe verified.
    for badge in (a, b, c, d):
        r = venue.give_back(e, op, badge)
        assert r.status_code == 200, r.text
        assert r.json()["wipe_verified"] and not r.json()["unaccounted_receipt_ids"]
    states = {x["encounter_id"]: x["state"]
              for x in venue.client.get(f"/v1/events/{e}/encounters", headers=op).json()["encounters"]}
    assert states == {ab: "saved", cd: "revoked", ac: "saved", bd: "saved"}

    result = venue.finalise(e, op).json()
    assert result["version"] == 1 and result["recipients"] == 4 and result["contacts"] == 6

    exported = venue.client.get(f"/v1/events/{e}/exports/latest", headers=op).json()
    expected = {
        a.assignment_id: ("alpha.inbox@example.test", [
            {"name": "Guest Bravo", "company": "Bravo Ventures", "email": "bravo@example.test"},
            {"name": "Guest Charlie", "linkedin": "https://www.linkedin.com/in/synthetic-guest-charlie"},
        ]),
        b.assignment_id: ("bravo.inbox@example.test", [
            {"name": "Guest Alpha", "company": "Alpha Labs", "email": "alpha@example.test",
             "phone": "+44 20 7946 0001", "linkedin": "https://www.linkedin.com/in/synthetic-guest-alpha"},
            {"name": "Guest Delta", "company": "=Delta Co", "email": "delta@example.test", "phone": "+44 20 7946 0004"},
        ]),
        c.assignment_id: ("charlie.inbox@example.test", [
            {"name": "Guest Alpha", "company": "Alpha Labs", "email": "alpha@example.test"},
        ]),
        d.assignment_id: ("delta.inbox@example.test", [
            {"name": "Guest Bravo", "company": "Bravo Ventures", "email": "bravo@example.test"},
        ]),
    }
    assert exported["event_id"] == e and exported["version"] == 1
    assert {r["assignment_id"]: (r["delivery_email"], r["contacts"]) for r in exported["recipients"]} == expected

    # Test-inbox delivery: one message per recipient, never repeated.
    assert venue.client.post(f"/v1/events/{e}/deliveries/run", headers=op).json()["sent"] == 4
    assert venue.client.post(f"/v1/events/{e}/deliveries/run", headers=op).json()["sent"] == 0
    inbox = venue.client.get(f"/v1/events/{e}/test-inbox", headers=op).json()["messages"]
    assert sorted(m["to_address"] for m in inbox) == sorted(v[0] for v in expected.values())
    charlie = next(m for m in inbox if m["to_address"] == "charlie.inbox@example.test")
    assert "Guest Alpha" in charlie["body"] and "Delta" not in charlie["body"]
    assert "+44" not in charlie["body"] and "linkedin" not in charlie["body"].lower()

    # Optional cloud handoff survives an outage and is retried with the same idempotency key.
    run = lambda: venue.client.post(f"/v1/events/{e}/cloud-export/run", headers=op).json()
    assert run() == {"done": 0, "retrying": 1, "failed": 0}
    clock.advance(settings.retry_base_seconds)
    assert run() == {"done": 0, "retrying": 1, "failed": 0}
    clock.advance(settings.retry_base_seconds * 2)
    assert run() == {"done": 1, "retrying": 0, "failed": 0}
    assert cloud.received == {f"{e}:v1": exported}
    status = venue.client.get(f"/v1/events/{e}/cloud-export", headers=op).json()
    assert status["counts"] == {"done": 1} and status["jobs"][0]["attempts"] == 3

    # Every badge is free for the next event.
    nxt = venue.create_event("next-trial")
    venue.import_csv("next-trial", nxt)
    for i, x in enumerate("abcd"):
        venue.assign("next-trial", nxt, f"syn-{x}", f"badge-{'abcd'[(i + 1) % 4]}-01")
