import secrets

from edith_venue.security import mac_hex, unit_id
from test_hardware import assigned, challenge


def test_shortlist_grant_is_assignment_bound_and_requires_current_consent(venue, event, settings):
    path, badge, key = assigned(venue, event, settings)
    eid, operator = event
    peer = venue.assign(eid, operator, "syn-b", unit_id(secrets.token_bytes(6)))
    proof = challenge(badge, key, "bound")
    body = {k: proof[k] for k in ("state", "nonce", "challenge", "proof")}
    payload = peer.assignment_id + "0420001"

    def send(data=payload, headers=operator, **overrides):
        return venue.client.post(path + "/shortlist", headers=headers,
                                 json={**body, "payload": data, **overrides})

    assert send(headers={}).status_code == 401
    assert send(proof="0" * 64).status_code == 403
    for bad in ("<<", payload * 2, badge.assignment_id + payload[32:], payload[:-1] + "z"):
        assert send(bad).status_code == 422
    response = send()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    message = f"edith-shortlist-v1\n{proof['nonce']}\n{badge.assignment_id}\n{payload}"
    assert response.json()["grant"] == mac_hex(key, message.encode())
    revoked = venue.client.post(f"/v1/events/{eid}/assignments/{peer.assignment_id}/revoke",
                                headers=operator, json={"operation_id": "shortlist-end", "reason": "lost"})
    assert revoked.status_code == 200
    assert send().status_code == 409
    assert send("-").status_code == 200
