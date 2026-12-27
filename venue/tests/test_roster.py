import secrets

from conftest import ROSTER

HEADER = ROSTER.splitlines()[0]


def test_import_creates_and_is_idempotent(venue):
    op = venue.create_event("roster-evt")
    opid = venue.op()
    first = venue.import_csv("roster-evt", op, operation_id=opid)
    assert first.status_code == 200
    assert first.json() == {"created": 5, "updated": 0, "unchanged": 0, "consent_changed": 0, "revoked_assignments": 0}
    # Replaying the same operation returns the stored result.
    assert venue.import_csv("roster-evt", op, operation_id=opid).json() == first.json()
    # Same operation id with different content is a conflict.
    r = venue.import_csv("roster-evt", op, ROSTER + "syn-z,Guest Zulu,z@example.test\n", operation_id=opid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "operation_conflict"
    # A new operation with the same file changes nothing.
    assert venue.import_csv("roster-evt", op).json()["unchanged"] == 5


def test_invalid_rows_reject_whole_file(venue):
    op = venue.create_event("roster-bad")
    bad = "\n".join([
        HEADER,
        "ok-1,Fine Person,fine@example.test" + "," * 14,
        "bad id!,No Email," + "," * 14,
        "ok-1,Dup,dup@example.test" + "," * 14,
        "x-2,Share Without Value,x@example.test,,,,,,true" + "," * 8,
        "x-3,Bad Link,y@example.test,,,,,http://evil.example/,,,true" + "," * 6,
    ]) + "\n"
    r = venue.import_csv("roster-bad", op, bad)
    assert r.status_code == 422
    lines = {e["line"]: e["errors"] for e in r.json()["error"]["details"]}
    assert set(lines) == {3, 4, 5, 6}
    assert any("delivery_email is required" in m for m in lines[3])
    assert any("duplicate" in m for m in lines[4])
    assert any("share_email is set" in m for m in lines[5])
    assert any("linkedin" in m for m in lines[6])
    assert venue.client.get("/v1/events/roster-bad/registrants", headers=op).json()["registrants"] == []


def test_header_validation(venue):
    op = venue.create_event("roster-hdr")
    r = venue.import_csv("roster-hdr", op, "external_id,name,surprise\n1,A,x\n")
    assert r.status_code == 422
    details = r.json()["error"]["details"]
    assert details["missing"] == ["delivery_email"] and details["unknown"] == ["surprise"]


def test_size_limit(venue, settings):
    op = venue.create_event("roster-big")
    r = venue.import_csv("roster-big", op, "x" * (settings.max_csv_bytes + 1))
    assert r.status_code == 413


def test_consent_change_bumps_version_and_current_permissions_win(venue, event):
    e, op = event
    a = venue.assign(e, op, "syn-a", "badge-0001")
    b = venue.assign(e, op, "syn-b", "badge-0002")
    changed = ROSTER.replace("+44 20 7946 0001,https://www.linkedin.com/in/synthetic-guest-alpha,true,true,true",
                             "+44 20 7946 0001,https://www.linkedin.com/in/synthetic-guest-alpha,true,false,true")
    assert changed != ROSTER
    summary = venue.import_csv(e, op, changed).json()
    assert summary["consent_changed"] == 1 and summary["updated"] == 1
    regs = {r["registrant_id"]: r for r in venue.client.get(f"/v1/events/{e}/registrants", headers=op).json()["registrants"]}
    assert regs["syn-a"]["consent_version"] == 2
    # Receipts are bound to the consent version the badge was provisioned with (v1)...
    bogus = a.receipt(secrets.token_hex(16), b, consent_version=2)
    assert venue.sync(e, a, bogus)[0]["reason"] == "consent_version_mismatch"
    enc = secrets.token_hex(16)
    assert venue.sync(e, a, a.receipt(enc, b), b.receipt(enc, a))[1]["encounter_state"] == "saved"
    # ...and disclosure still applies current permissions: Alpha withdrew phone after check-in.
    preview = venue.client.get(f"/v1/events/{e}/preview", headers=op).json()["export"]
    to_bravo = next(r for r in preview["recipients"] if r["assignment_id"] == b.assignment_id)
    assert "phone" not in to_bravo["contacts"][0] and "email" in to_bravo["contacts"][0]
    # Undo is never blocked by a consent mismatch.
    undo = a.receipt(enc, b, kind="revoke", share=[], consent_version=7)
    assert venue.sync(e, a, undo)[0]["status"] == "accepted"


def test_cancellation_revokes_badge_and_blocks_assignment(venue, event):
    e, op = event
    venue.assign(e, op, "syn-b", "badge-0002")
    cancelled = ROSTER.replace(
        "true,false,false,true,active,Venture", "true,false,false,true,cancelled,Venture")
    assert venue.import_csv(e, op, cancelled).json()["revoked_assignments"] == 1
    r = venue.client.post(f"/v1/events/{e}/assignments",
                          json={"operation_id": venue.op(), "registrant_id": "syn-b", "device_id": "badge-0099"},
                          headers=op)
    assert r.status_code == 409 and r.json()["error"]["code"] == "registrant_cancelled"
