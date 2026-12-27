import secrets

import pytest


@pytest.fixture
def trio(venue, event):
    e, op = event
    return e, op, [venue.assign(e, op, f"syn-{x}", f"badge-000{i}") for i, x in enumerate("abc")]


def _state(venue, e, op, enc):
    return next(x["state"] for x in venue.client.get(f"/v1/events/{e}/encounters", headers=op).json()["encounters"]
                if x["encounter_id"] == enc)


def test_bilateral_approval_saves(venue, trio):
    e, op, (a, b, _) = trio
    enc = secrets.token_hex(16)
    first = venue.sync(e, a, a.receipt(enc, b))[0]
    assert first["status"] == "accepted" and first["encounter_state"] == "pending"
    second = venue.sync(e, b, b.receipt(enc, a))[0]
    assert second["encounter_state"] == "saved"


def test_duplicates_and_id_conflicts(venue, trio):
    e, op, (a, b, _) = trio
    r = a.receipt(secrets.token_hex(16), b)
    assert venue.sync(e, a, r)[0]["status"] == "accepted"
    dup = venue.sync(e, a, r, r)
    assert [x["status"] for x in dup] == ["duplicate", "duplicate"]
    other = a.receipt(secrets.token_hex(16), b, receipt_id=r["receipt_id"])
    assert venue.sync(e, a, other)[0]["reason"] == "receipt_id_conflict"


def test_signature_and_format_checks_are_per_record(venue, trio):
    e, op, (a, b, c) = trio
    enc = secrets.token_hex(16)
    forged = c.receipt(enc, b, assignment_id=a.assignment_id)  # C's key, claiming to be A
    upper = a.receipt(secrets.token_hex(16), b)
    upper["receipt_id"] = upper["receipt_id"].upper()
    good = b.receipt(enc, a)
    results = venue.sync(e, op, forged, upper, {"nonsense": True}, good)
    assert [x.get("reason") for x in results] == ["bad_signature", "invalid_format", "invalid_format", None]
    assert results[3]["status"] == "accepted"
    assert venue.sync(e, op, a.receipt(enc, "f" * 32))[0]["reason"] == "unknown_peer"
    assert venue.sync(e, op, a.receipt(enc, a))[0]["reason"] == "invalid_peer"


@pytest.mark.parametrize("order", ["revoke_first", "revoke_middle", "revoke_last"])
def test_undo_wins_in_any_order(venue, trio, order):
    e, op, (a, b, _) = trio
    enc = secrets.token_hex(16)
    ra, rb, undo = a.receipt(enc, b), b.receipt(enc, a), b.receipt(enc, a, kind="revoke", share=[])
    sequence = {"revoke_first": [undo, ra, rb], "revoke_middle": [ra, undo, rb], "revoke_last": [ra, rb, undo]}[order]
    for r in sequence:
        venue.sync(e, op, r)
    assert _state(venue, e, op, enc) == "revoked"


def test_wrong_peer_conflict_is_held_for_staff(venue, trio):
    e, op, (a, b, c) = trio
    enc = secrets.token_hex(16)
    venue.sync(e, a, a.receipt(enc, b))
    venue.sync(e, b, b.receipt(enc, a))
    # C claims the same encounter with A: a collision. Nothing is exported until staff decide.
    assert venue.sync(e, c, c.receipt(enc, a))[0]["reason"] == "encounter_party_mismatch"
    assert _state(venue, e, op, enc) == "held"
    assert venue.finalise(e, op, allow_unreturned=True).json()["error"]["code"] == "held_encounters"
    r = venue.client.post(f"/v1/events/{e}/encounters/{enc}/resolve",
                          json={"operation_id": venue.op(), "decision": "reject"}, headers=op)
    assert r.json()["state"] == "rejected"
    assert venue.finalise(e, op, allow_unreturned=True).status_code == 200


def test_approval_from_revoked_badge_is_held_then_released(venue, trio):
    e, op, (a, b, _) = trio
    enc = secrets.token_hex(16)
    late = a.receipt(enc, b)  # signed while A was valid, but reaches the venue after revocation
    venue.client.post(f"/v1/events/{e}/assignments/{a.assignment_id}/revoke",
                      json={"operation_id": venue.op(), "reason": "lost"}, headers=op)
    venue.sync(e, b, b.receipt(enc, a))
    assert venue.sync(e, b, late)[0]["status"] == "held"
    assert _state(venue, e, op, enc) == "held"
    held = venue.client.get(f"/v1/events/{e}/encounters?state=held", headers=op).json()["encounters"]
    assert held[0]["held_reasons"] == ["inactive_signer"]
    r = venue.client.post(f"/v1/events/{e}/encounters/{enc}/resolve",
                          json={"operation_id": venue.op(), "decision": "release"}, headers=op)
    assert r.json()["state"] == "saved"
    # Releasing does not let a later undo lose.
    venue.sync(e, b, b.receipt(enc, a, kind="revoke", share=[]))
    assert _state(venue, e, op, enc) == "revoked"


def test_resolve_only_held(venue, trio):
    e, op, (a, b, _) = trio
    enc = secrets.token_hex(16)
    venue.sync(e, a, a.receipt(enc, b))
    r = venue.client.post(f"/v1/events/{e}/encounters/{enc}/resolve",
                          json={"operation_id": venue.op(), "decision": "release"}, headers=op)
    assert r.status_code == 409


def test_batch_size_limit(venue, trio, settings):
    e, op, (a, b, _) = trio
    r = venue.client.post(f"/v1/events/{e}/receipts",
                          json={"receipts": [{}] * (settings.max_receipts_per_request + 1)}, headers=op)
    assert r.status_code == 413
