import secrets

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from edith_venue.security import canonical_json


def test_public_endpoints(venue):
    assert venue.client.get("/v1/health").json() == {"status": "ok", "schema_version": 3}
    anchor = venue.client.get("/v1/trust-anchor").json()
    assert anchor["algorithm"] == "ed25519" and len(anchor["public_key"]) == 64


def test_admin_required_to_create_events(venue):
    body = {"event_id": "evt-x", "name": "X"}
    assert venue.client.post("/v1/events", json=body).status_code == 401
    bad = {"Authorization": "Bearer " + "n" * 40}
    assert venue.client.post("/v1/events", json=body, headers=bad).status_code == 403
    venue.create_event("evt-x")
    r = venue.client.post("/v1/events", json=body, headers=venue.admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "event_exists"


def test_operator_tokens_are_scoped_to_one_event(venue):
    op_a = venue.create_event("event-a")
    op_b = venue.create_event("event-b")
    assert venue.import_csv("event-a", op_a).status_code == 200
    for path in ("", "/registrants", "/preview", "/assignments", "/encounters", "/test-inbox"):
        assert venue.client.get(f"/v1/events/event-a{path}", headers=op_b).status_code == 403, path
        assert venue.client.get(f"/v1/events/event-a{path}", headers=op_a).status_code == 200, path
    # Unknown event looks exactly like a foreign one.
    assert venue.client.get("/v1/events/no-such-event", headers=op_a).status_code == 403
    assert venue.import_csv("event-a", op_b).status_code == 403
    # Event B sees none of event A's roster.
    assert venue.client.get("/v1/events/event-b/registrants", headers=op_b).json() == {"registrants": []}


def test_rotating_operator_token_invalidates_old_one(venue):
    old = venue.create_event("event-r")
    r = venue.client.post("/v1/events/event-r/operator-token", headers=venue.admin)
    new = {"Authorization": f"Bearer {r.json()['operator_token']}"}
    assert venue.client.get("/v1/events/event-r", headers=old).status_code == 403
    assert venue.client.get("/v1/events/event-r", headers=new).status_code == 200


def test_package_signature_verifies_against_trust_anchor(venue, event):
    e, op = event
    badge = venue.assign(e, op, "syn-a", "badge-0001")
    r = venue.client.get(f"/v1/events/{e}/assignments/{badge.assignment_id}/package", headers=op).json()
    anchor = venue.client.get("/v1/trust-anchor").json()
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(anchor["public_key"]))
    key.verify(bytes.fromhex(r["signature"]), canonical_json(r["package"]))  # raises if invalid
    assert r["key_id"] == anchor["key_id"]
    assert r["package"]["card"] == {"name": "Guest Alpha", "company": "Alpha Labs", "role": "Founder"}
    # Private contact fields never go to the badge.
    flat = str(r["package"])
    assert "alpha@example.test" not in flat and "7946" not in flat


def test_device_credentials_are_event_scoped_and_revocable(venue, event, clock):
    e, op = event
    other_op = venue.create_event("other-event")
    a = venue.assign(e, op, "syn-a", "badge-0001")
    b = venue.assign(e, op, "syn-b", "badge-0002")
    receipt = a.receipt(secrets.token_hex(16), b)
    dev = {"Authorization": f"Bearer {a.token}"}

    # A device cannot use operator endpoints, nor another event.
    assert venue.client.get(f"/v1/events/{e}/preview", headers=dev).status_code == 403
    assert venue.client.get(f"/v1/events/{e}/exports/latest", headers=dev).status_code == 403
    r = venue.client.post("/v1/events/other-event/receipts", json={"receipts": [receipt]}, headers=dev)
    assert r.status_code == 403
    # Even the other event's operator cannot inject this event's receipt there.
    assert venue.sync("other-event", other_op, receipt)[0]["reason"] == "event_mismatch"

    assert venue.sync(e, a, receipt)[0]["status"] == "accepted"

    venue.client.post(f"/v1/events/{e}/assignments/{a.assignment_id}/revoke",
                      json={"operation_id": venue.op(), "reason": "lost"}, headers=op)
    r = venue.client.post(f"/v1/events/{e}/receipts", json={"receipts": [receipt]}, headers=dev)
    assert r.status_code == 403

    clock.advance(25 * 3600)  # past credential TTL
    r = venue.client.post(f"/v1/events/{e}/receipts", json={"receipts": [b.receipt(secrets.token_hex(16), a)]},
                          headers={"Authorization": f"Bearer {b.token}"})
    assert r.status_code == 403


def test_device_cannot_submit_receipts_for_strangers(venue, event):
    e, op = event
    a, b, c = (venue.assign(e, op, f"syn-{x}", f"badge-000{i}") for i, x in enumerate("abc"))
    enc = secrets.token_hex(16)
    assert venue.sync(e, c, a.receipt(enc, b))[0]["reason"] == "not_a_party"
    # A party may carry its peer's receipt.
    assert venue.sync(e, a, b.receipt(enc, a))[0]["status"] == "accepted"
