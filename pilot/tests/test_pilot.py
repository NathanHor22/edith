from __future__ import annotations

import asyncio
import hashlib
import io
import secrets
import wave

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from edith_venue.config import Settings
from edith_venue.security import mac_hex, wipe_message
from pilot.launcher import create_app


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def rig(tmp_path):
    clock = [1000.0]
    settings = Settings(
        database_path=str(tmp_path / "venue.sqlite3"),
        master_secret=secrets.token_bytes(32),
        admin_token=secrets.token_urlsafe(32),
        credential_ttl_seconds=90,
        cloud_export_url="https://disabled.example.test",
    )
    app = create_app(settings, tmp_path / "voice.sqlite3", clock=lambda: clock[0])
    with TestClient(app) as client:
        yield client, bearer(settings.admin_token), clock


def new_event(client, admin, event, device):
    base = "/venue/v1/events"
    event_path = f"{base}/{event}"
    operator = bearer(checked(client.post(
        base, headers=admin, json={"event_id": event, "name": "Synthetic"},
    ), 201)["operator_token"])
    checked(client.post(
        f"{event_path}/roster/import", headers=operator,
        json={"operation_id": "import-roster", "csv": (
            "external_id,name,delivery_email\n"
            "guest,Synthetic Guest,pilot@example.test\n"
        )},
    ))
    assignment = checked(client.post(
        f"{event_path}/assignments", headers=operator,
        json={"operation_id": "issue-badge", "registrant_id": "guest", "device_id": device},
    ), 201)["package"]
    return operator, assignment


def provision(client, operator, badge):
    path = assignment_path(badge) + "/voice"
    response = client.post(path, headers=operator)
    assert response.headers["cache-control"] == "no-store"
    credential = checked(response)
    assert credential == checked(client.post(path, headers=operator))
    assert credential["token"] != badge["credentials"]["device_token"]
    assert credential["device"] == badge["assignment_id"]
    assert credential["expires"] <= badge["expires_at"]
    return {**bearer(credential["token"]), "X-Device": credential["device"]}


def assignment_path(badge):
    return f"/venue/v1/events/{badge['event_id']}/assignments/{badge['assignment_id']}"


def session(client, event, operator):
    return checked(client.post(
        f"/voice/v1/events/{event}/sessions", headers=operator,
        json={"room": "main", "operation": "open-session"},
    ))["id"]


def clip():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * 1600)
    return buffer.getvalue()


def test_voice_stops_at_signed_expiry_with_fractional_clock(rig):
    client, admin, clock = rig
    clock[0] += 0.875
    operator, badge = new_event(client, admin, "fraction", "unit-1")
    identity = provision(client, operator, badge)
    path = assignment_path(badge) + "/voice"
    assert client.post(path, headers=operator).json()["expires"] == badge["expires_at"]
    clock[0] = badge["expires_at"] - 0.1
    sid = session(client, "fraction", operator)
    permits = f"/voice/v1/sessions/{sid}/permits"
    assert client.post(permits, headers=identity, json={"question": "q"}).status_code == 200
    clock[0] = badge["expires_at"]
    assert client.post(permits, headers=identity, json={"question": "q"}).status_code == 401
    assert client.post(path, headers=operator).status_code == 409


def test_check_in_upload_return_and_isolation(rig):
    client, admin, _clock = rig
    operator, badge = new_event(client, admin, "pilot-one", "board-1")
    other_operator, other_badge = new_event(client, admin, "pilot-two", "board-2")
    sid = session(client, "pilot-one", operator)
    other_sid = session(client, "pilot-two", other_operator)
    checked(client.post(
        "/voice/v1/events/pilot-two/sessions", headers=operator,
        json={"room": "main", "operation": "open-session"},
    ), 401)
    checked(client.post(assignment_path(badge) + "/voice", headers=other_operator), 403)

    voice = provision(client, operator, badge)
    other_voice = provision(client, other_operator, other_badge)
    checked(client.post(
        "/venue/v1/events/pilot-one/receipts", headers=voice, json={"receipts": [{}]},
    ), 403)
    permit_path = f"/voice/v1/sessions/{sid}/permits"
    checked(client.post(
        permit_path, headers={**voice, **bearer(badge["credentials"]["device_token"])}, json={"question": "q1"},
    ), 401)
    checked(client.post(permit_path, headers=other_voice, json={"question": "q1"}), 401)
    checked(client.post(f"/voice/v1/sessions/{other_sid}/permits", headers=voice, json={"question": "q1"}), 401)
    permit = checked(client.post(permit_path, headers=voice, json={"question": "q1"}))

    data = clip()
    upload = {**voice, "X-Session": sid, "X-Permit": permit["token"], "X-SHA256": hashlib.sha256(data).hexdigest()}
    audio_path = "/voice/v1/questions/q1/audio"
    receipt = checked(client.put(audio_path, headers=upload, content=data))
    assert checked(client.put(audio_path, headers=upload, content=data)) == receipt
    held = checked(client.post(permit_path, headers=voice, json={"question": "q2"}))
    control_path = "/voice/v1/events/pilot-one/control"
    with client.websocket_connect(control_path, headers=voice) as control:
        assert control.receive_json()["sessions"][0]["id"] == sid
        operation = "return-badge"
        key = bytes.fromhex(badge["credentials"]["receipt_key"])
        proof = mac_hex(key, wipe_message("pilot-one", badge["assignment_id"], badge["device_id"], operation))
        returned = checked(client.post(
            assignment_path(badge) + "/return", headers=operator,
            json={"operation_id": operation, "wipe_proof": proof},
        ))
        assert returned["wipe_verified"] is True
        control.send_json({"type": "heartbeat"})
        with pytest.raises(WebSocketDisconnect) as denied:
            control.receive_json()
        assert denied.value.code == 1008

    checked(client.post(assignment_path(badge) + "/voice", headers=operator), 409)
    checked(client.post(permit_path, headers=voice, json={"question": "q3"}), 401)
    checked(client.put(audio_path, headers=upload, content=data), 401)
    checked(client.put(
        "/voice/v1/questions/q2/audio", headers={**upload, "X-Permit": held["token"]}, content=data,
    ), 401)
    assert checked(client.get("/voice/v1/events/pilot-one/presence", headers=operator)) == {}
    original = f"/voice/v1/sessions/{sid}/questions/{voice['X-Device']}/q1/audio"
    assert client.get(original, headers=operator).content == data
    checked(client.get(original, headers=other_operator), 401)


def test_staff_rotation_and_badge_revocation_or_expiry(rig):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "pilot-one", "board-1")
    other_operator, other_badge = new_event(client, admin, "pilot-two", "board-2")
    sid = session(client, "pilot-one", operator)
    other_sid = session(client, "pilot-two", other_operator)
    voice = provision(client, operator, badge)
    other_voice = provision(client, other_operator, other_badge)
    rotated = bearer(checked(client.post(
        "/venue/v1/events/pilot-one/operator-token", headers=admin,
    ))["operator_token"])
    presence = "/voice/v1/events/pilot-one/presence"
    checked(client.get(presence, headers=operator), 401)
    assert checked(client.get(presence, headers=rotated)) == {voice["X-Device"]: "offline"}
    assert checked(client.post(
        assignment_path(badge) + "/revoke", headers=rotated,
        json={"operation_id": "revoke-badge", "reason": "Synthetic withdrawal"},
    ))["status"] == "revoked"
    checked(client.post(f"/voice/v1/sessions/{sid}/permits", headers=voice, json={"question": "q1"}), 401)

    clock[0] = other_badge["expires_at"]
    checked(client.post(
        f"/voice/v1/sessions/{other_sid}/permits", headers=other_voice, json={"question": "q1"},
    ), 401)
    checked(client.post(assignment_path(other_badge) + "/voice", headers=other_operator), 409)
    assert checked(client.get("/voice/v1/events/pilot-two/presence", headers=other_operator)) == {}


def test_withdrawal_during_stream_prevents_commit(rig):
    client, admin, _clock = rig
    operator, badge = new_event(client, admin, "pilot-one", "board-1")
    sid = session(client, "pilot-one", operator)
    voice = provision(client, operator, badge)
    permit = checked(client.post(
        f"/voice/v1/sessions/{sid}/permits", headers=voice, json={"question": "interrupted"},
    ))
    data = clip()
    headers = {**voice, "X-Session": sid, "X-Permit": permit["token"],
               "X-SHA256": hashlib.sha256(data).hexdigest()}

    async def chunks():
        yield data[:100]
        revoked = await asyncio.to_thread(
            client.post, assignment_path(badge) + "/revoke", headers=operator,
            json={"operation_id": "mid-upload-revoke", "reason": "Synthetic withdrawal"},
        )
        assert checked(revoked)["status"] == "revoked"
        yield data[100:]

    async def upload():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as badge_client:
            result = await badge_client.put(
                "/voice/v1/questions/interrupted/audio", headers=headers, content=chunks(),
            )
            checked(result, 401)

    asyncio.run(upload())
    assert checked(client.get("/voice/v1/events/pilot-one/moderation", headers=operator)) == []
