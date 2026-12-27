"""Physical badges and simulated assignments have different return credentials."""
import secrets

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
