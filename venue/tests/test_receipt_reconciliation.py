import secrets


def test_lost_ack_and_later_undo_report_one_committed_state(venue, event):
    event_id, operator = event
    left = venue.assign(event_id, operator, "syn-a", "badge-reconcile-a")
    right = venue.assign(event_id, operator, "syn-b", "badge-reconcile-b")
    encounter = secrets.token_hex(16)
    first = left.receipt(encounter, right)
    second = right.receipt(encounter, left)
    undo = right.receipt(encounter, left, kind="revoke", share=[])
    venue.sync(event_id, left, first)

    records = (first, second, undo)
    results = venue.sync(event_id, right, *records)
    assert [r["status"] for r in results] == ["duplicate", "accepted", "accepted"]
    assert {r["encounter_state"] for r in results} == {"revoked"}
    retried = venue.sync(event_id, right, *records)
    assert [r["status"] for r in retried] == ["duplicate"] * 3
    assert {r["encounter_state"] for r in retried} == {"revoked"}
    assert venue.give_back(event_id, operator, left).status_code == 200
    assert venue.give_back(event_id, operator, right).status_code == 200
    assert venue.finalise(event_id, operator).json()["recipients"] == 0


def test_lone_approval_from_lost_badge_appears_in_review(venue, event):
    event_id, operator = event
    left = venue.assign(event_id, operator, "syn-a", "badge-review-a")
    right = venue.assign(event_id, operator, "syn-b", "badge-review-b")
    encounter = secrets.token_hex(16)
    approval = left.receipt(encounter, right)
    result = venue.client.post(
        f"/v1/events/{event_id}/assignments/{left.assignment_id}/revoke",
        headers=operator, json={"operation_id": venue.op(), "reason": "lost"},
    )
    assert result.status_code == 200
    assert venue.sync(event_id, right, approval)[0]["encounter_state"] == "held"
    result = venue.finalise(event_id, operator, allow_unreturned=True)
    assert result.json()["error"]["details"]["held_encounters"] == [encounter]
