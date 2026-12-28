"""Physical badges and simulated assignments have different return credentials."""
import secrets

import pytest

from edith_venue.security import mac_hex, unit_id, unit_key, wipe_message


def assigned(venue, event, settings):
    e, op = event
    device = unit_id(secrets.token_bytes(6))
    assignment = venue.assign(e, op, "syn-a", device)
    aid = assignment.assignment_id
    return f"/v1/events/{e}/assignments/{aid}", assignment, unit_key(settings.master_secret, device)


def challenge(badge, key, state="empty"):
    nonce, random = secrets.token_hex(16), secrets.token_hex(16)
    msg = "\n".join(("edith-id-v1", badge.package["device_id"], badge.assignment_id, random, nonce, state))
    return dict(action="show", state=state, challenge=random, nonce=nonce,
                proof=mac_hex(key, msg.encode()), pixels_sha256=secrets.token_hex(32))


def test_issued_only_to_verified_device(venue, event, settings, clock):
    path, badge, key = assigned(venue, event, settings)
    _, op = event
    body = challenge(badge, key)

    def send(data):
        return venue.client.post(path + "/badge", headers=op, json=data)

    result = send(body)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    seconds = result.json()["seconds"]
    assert seconds == settings.credential_ttl_seconds - 10
    message = "\n".join(("edith-show-v1", body["nonce"], badge.assignment_id, str(seconds), body["pixels_sha256"]))
    assert result.json()["grant"] == mac_hex(key, message.encode())
    for change in ({"challenge": secrets.token_hex(16)}, {"nonce": secrets.token_hex(16)}, {"state": "bound"}):
        assert send({**body, **change}).status_code == 403
    assert send(challenge(badge, badge.key)).status_code == 403
    assert send(challenge(badge, key, "bound")).status_code == 409
    assert venue.client.post(path + "/badge", json=body).status_code == 401
    clock.advance(settings.credential_ttl_seconds)
    assert send(body).status_code == 409
    assert send({**body, "action": "wipe"}).status_code == 200


def test_link_trials_require_two_live_badges_in_this_event(venue, event, settings, clock):
    _, first, key = assigned(venue, event, settings)
    e, op = event
    second = venue.assign(e, op, "syn-b", unit_id(secrets.token_bytes(6)))
    other_key = unit_key(settings.master_secret, second.package["device_id"])

    def peer(badge, secret, state="bound"):
        data = challenge(badge, secret, state)
        return {"assignment_id": badge.assignment_id, **{
            k: data[k] for k in ("state", "proof", "challenge", "nonce")}}

    a, b = peer(first, key), peer(second, other_key)

    def send(left=a, right=b, headers=op, name=e, meeting=False):
        return venue.client.post(f"/v1/events/{name}/link-trials", headers=headers,
                                 json={"central": left, "peripheral": right, "meeting": meeting})

    assert send(headers={}).status_code == 401
    assert send(headers={"Authorization": f"Bearer {first.token}"}).status_code == 403
    alternate = venue.create_event("another-event")
    assert send(headers=alternate, name="another-event").status_code == 404
    assert send(right=a).status_code == 409
    assert send(right=peer(second, key)).status_code == 403
    for state in ("empty", "expired"):
        assert send(left=peer(first, key, state)).status_code == 409
    rsp = send()
    assert rsp.status_code == 200 and rsp.headers["cache-control"] == "no-store"
    trial = rsp.json()
    ticket = trial["ticket"]
    assert len(ticket) == 118 and ticket[16:22].isdigit() and len(bytes.fromhex(ticket[22:])) == 48
    assert ticket != send().json()["ticket"]
    for role, who, secret in (("C", a, key), ("P", b, other_key)):
        msg = "\n".join(("edith-link-v1", who["nonce"], who["assignment_id"], role, ticket))
        assert trial[role] == mac_hex(secret, msg.encode())
    meet = send(meeting=True).json()
    for role, who, secret in (("C", a, key), ("P", b, other_key)):
        msg = "\n".join(("edith-meet-v1", who["nonce"], who["assignment_id"], role, meet["ticket"]))
        assert meet[role] == mac_hex(secret, msg.encode())
        assert meet[role] != mac_hex(secret, msg.replace("meet-v1", "link-v1").encode())
    clock.advance(settings.credential_ttl_seconds - 154)
    assert send(meeting=True).status_code == 409
    assert send().status_code == 200
    clock.advance(65)
    assert send().status_code == 409


@pytest.mark.parametrize("action", ("wipe", "revoke"))
def test_link_unavailable_during_return_or_after_revocation(venue, event, settings, action):
    e, op = event
    path, badge, key = assigned(venue, event, settings)
    body = challenge(badge, key, "bound")
    other = venue.assign(e, op, "syn-b", unit_id(secrets.token_bytes(6)))
    second = challenge(other, unit_key(settings.master_secret, other.package["device_id"]), "bound")

    def record(b, data):
        return dict(assignment_id=b.assignment_id,
                    **{k: data[k] for k in ("state", "proof", "challenge", "nonce")})

    data = {"central": record(badge, body), "peripheral": record(other, second)}
    assert venue.client.post(f"/v1/events/{e}/link-trials", headers=op, json=data).status_code == 200
    if action == "wipe":
        venue.client.post(path + "/badge", headers=op, json={**body, "action": "wipe"}).raise_for_status()
    else:
        venue.client.post(path + "/revoke", headers=op,
                          json={"operation_id": "revoke-link", "reason": "lost"}).raise_for_status()
    assert venue.client.post(f"/v1/events/{e}/link-trials", headers=op, json=data).status_code == 409


def test_release_requires_hardware_and_reconciled_receipts(venue, event, settings, clock):
    path, badge, key = assigned(venue, event, settings)
    e, op = event
    device = badge.package["device_id"]
    def grant():
        reply = venue.client.post(path + "/badge", headers=op, json={**body, "action": "wipe"})
        assert reply.status_code == 200
        operation = reply.json()["operation_id"]
        request = "\n".join(("edith-clear-v1", body["nonce"], e, badge.assignment_id, operation))
        assert reply.json()["grant"] == mac_hex(key, request.encode())
        return operation

    body = challenge(badge, key)
    operation = grant()
    assert venue.client.post(path + "/badge", headers=op, json=body).status_code == 409
    expected = wipe_message(e, badge.assignment_id, device, operation)
    original = {"operation_id": operation, "wipe_proof": mac_hex(key, expected)}

    def release(**changes):
        return venue.client.post(path + "/return", headers=op, json={**original, **changes})

    assert release(wipe_proof=mac_hex(badge.key, expected)).status_code == 422
    assert release(force_reason="manual override").status_code == 409
    assert release(operation_id="other-operation").status_code == 422
    assert release(journal_receipt_ids=[secrets.token_hex(16)]).status_code == 409
    assert venue.client.post(path + "/revoke", headers=op,
                             json={"operation_id": "revoke-01", "reason": "wrong owner"}).status_code == 200
    assert venue.client.post(path + "/badge", headers=op, json=body).status_code == 409
    clock.advance(60)
    assert release().status_code == 422
    operation = grant()
    assert release().status_code == 422
    original = {"operation_id": operation, "wipe_proof": mac_hex(
        key, wipe_message(e, badge.assignment_id, device, operation))}
    result = release()
    assert result.status_code == 200 and result.json()["wipe_verified"]
    second = venue.assign(e, op, "syn-b", device)
    assert second.assignment_id != badge.assignment_id
    assert release().json() == result.json()
    assert venue.client.post(path + "/badge", headers=op, json=body).status_code == 409
    other = path.rsplit("/", 1)[0] + "/" + second.assignment_id
    assert venue.client.post(other + "/return", headers=op,
                             json={**original, "operation_id": "return-" + second.assignment_id}).status_code == 422
    assert venue.client.get(other + "/package", headers=op).status_code == 200
