import secrets


def _assign_raw(venue, e, op, registrant, device, operation_id=None):
    return venue.client.post(
        f"/v1/events/{e}/assignments",
        json={"operation_id": operation_id or venue.op(), "registrant_id": registrant, "device_id": device},
        headers=op,
    )


def test_assignment_retry_returns_same_credentials(venue, event):
    e, op = event
    opid = venue.op()
    first = _assign_raw(venue, e, op, "syn-a", "badge-0001", opid)
    again = _assign_raw(venue, e, op, "syn-a", "badge-0001", opid)
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json()
    regs = {r["registrant_id"]: r for r in venue.client.get(f"/v1/events/{e}/registrants", headers=op).json()["registrants"]}
    assert regs["syn-a"]["checked_in_at"] is not None
    assert regs["syn-a"]["active_assignment_id"] == first.json()["package"]["assignment_id"]


def test_one_badge_per_person_and_one_person_per_badge(venue, event):
    e, op = event
    venue.assign(e, op, "syn-a", "badge-0001")
    r = _assign_raw(venue, e, op, "syn-a", "badge-0002")
    assert r.json()["error"]["code"] == "registrant_already_assigned"
    r = _assign_raw(venue, e, op, "syn-b", "badge-0001")
    assert r.json()["error"]["code"] == "device_busy"
    # A device bound in one event is busy for every other event too.
    other = venue.create_event("other-evt")
    venue.import_csv("other-evt", other)
    assert _assign_raw(venue, "other-evt", other, "syn-a", "badge-0001").json()["error"]["code"] == "device_busy"
    assert _assign_raw(venue, e, op, "nobody", "badge-0003").status_code == 404


def test_lost_badge_revoke_and_reassign(venue, event):
    e, op = event
    lost = venue.assign(e, op, "syn-a", "badge-0001")
    r = venue.client.post(f"/v1/events/{e}/assignments/{lost.assignment_id}/revoke",
                          json={"operation_id": venue.op(), "reason": "lost badge"}, headers=op)
    assert r.json()["status"] == "revoked"
    replacement = venue.assign(e, op, "syn-a", "badge-0002")
    assert replacement.assignment_id != lost.assignment_id
    assert replacement.token != lost.token
    # The lost device itself stays unusable until it is returned and wiped.
    assert _assign_raw(venue, e, op, "syn-b", "badge-0001").json()["error"]["code"] == "device_busy"
    r = venue.client.post(f"/v1/events/{e}/assignments/{lost.assignment_id}/revoke",
                          json={"operation_id": venue.op(), "reason": "again"}, headers=op)
    assert r.status_code == 409


def test_return_requires_accounted_journal_and_wipe(venue, event):
    e, op = event
    a = venue.assign(e, op, "syn-a", "badge-0001")
    b = venue.assign(e, op, "syn-b", "badge-0002")
    enc = secrets.token_hex(16)
    a.receipt(enc, b)
    tampered = dict(a.receipt(enc, b, share=["email"]))
    tampered["share"] = ["email", "phone"]  # MAC no longer matches
    a.journal[-1] = tampered

    r = venue.give_back(e, op, a)
    assert r.status_code == 409
    assert r.json()["error"]["details"]["missing"] == [tampered["receipt_id"]]
    # The valid receipt in the refused upload was still stored.
    assert len(venue.client.get(f"/v1/events/{e}/encounters", headers=op).json()["encounters"]) == 1

    a.journal.pop()
    opid = venue.op()
    r = venue.give_back(e, op, a, operation_id=opid, wipe_proof="0" * 64)
    assert r.status_code == 422 and r.json()["error"]["code"] == "wipe_not_verified"

    r = venue.give_back(e, op, a, operation_id=opid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "returned" and r.json()["wipe_verified"]
    assert r.json()["receipt_results"][0]["status"] == "duplicate"
    # Replaying the same return is idempotent; the device can now go to another event.
    assert venue.give_back(e, op, a, operation_id=opid).json()["status"] == "returned"
    other = venue.create_event("next-evt")
    venue.import_csv("next-evt", other)
    assert venue.assign("next-evt", other, "syn-a", "badge-0001").assignment_id != a.assignment_id


def test_forced_return_for_damaged_badge(venue, event):
    e, op = event
    a = venue.assign(e, op, "syn-a", "badge-0001")
    r = venue.client.post(f"/v1/events/{e}/assignments/{a.assignment_id}/return",
                          json={"operation_id": venue.op(), "force_reason": "screen cracked, wiped by staff"},
                          headers=op)
    assert r.status_code == 200 and r.json()["forced"] and not r.json()["wipe_verified"]
    listed = venue.client.get(f"/v1/events/{e}/assignments", headers=op).json()["assignments"]
    assert listed[0]["return_forced_reason"] == "screen cracked, wiped by staff"
