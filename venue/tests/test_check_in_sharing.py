def test_csv_desk_can_choose_fields_before_issuing_badge(venue, event):
    event_id, operator = event
    prefix = f"/v1/events/{event_id}"
    late_csv = (
        "external_id,name,delivery_email,contact_email,phone,linkedin\n"
        "sample-late,Sample Late,delivery@example.test,contact@example.test,"
        "+12025550100,https://linkedin.com/in/sample-late\n"
    )
    assert venue.import_csv(event_id, operator, late_csv).json()["created"] == 1
    row = next(row for row in venue.client.get(f"{prefix}/registrants", headers=operator).json()["registrants"]
               if row["registrant_id"] == "sample-late")
    assert row["checked_in_at"] is None
    assert all(row[f"has_{field}"] and not row[f"share_{field}"] for field in ("email", "phone", "linkedin"))
    assert "delivery_email" not in row and "contact_email" not in row

    url = f"{prefix}/registrants/sample-late/sharing"
    body = {"operation_id": venue.op(), "consent_version": row["consent_version"],
            "networking_opt_in": True, "share": ["linkedin", "phone"]}
    updated = venue.client.post(url, headers=operator, json=body)
    assert updated.status_code == 200
    assert updated.json()["consent_version"] == row["consent_version"] + 1
    assert venue.client.post(url, headers=operator, json=body).json() == updated.json()
    assert venue.client.post(url, headers=operator, json={
        **body, "operation_id": venue.op(), "share": ["email"],
    }).json()["error"]["code"] == "consent_changed"

    badge = venue.assign(event_id, operator, "sample-late", "badge-sample-late")
    assert set(badge.package["share"]) == {"linkedin", "phone"}
    assert badge.package["consent_version"] == updated.json()["consent_version"]
    assert "contact@example.test" not in str(badge.package)
    assert "+12025550100" not in str(badge.package)
    assert "https://linkedin.com/in/sample-late" not in str(badge.package)
    assert venue.give_back(event_id, operator, badge, wipe_proof=None).status_code == 422
    assert venue.give_back(event_id, operator, badge).status_code == 200
    replacement = venue.assign(event_id, operator, "sample-late", "badge-sample-late")
    assert replacement.assignment_id != badge.assignment_id


def test_sharing_cannot_enable_missing_field_and_is_event_scoped(venue, event):
    event_id, operator = event
    other = venue.create_event("other-sharing-event")
    url = f"/v1/events/{event_id}/registrants/syn-e/sharing"
    body = {"operation_id": venue.op(), "consent_version": 1, "networking_opt_in": True, "share": ["linkedin"]}
    assert venue.client.post(url, headers=other, json=body).status_code == 403
    result = venue.client.post(url, headers=operator, json=body)
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "contact_field_missing"
