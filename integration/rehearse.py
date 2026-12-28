"""Run through the real venue API with an isolated synthetic SQLite database."""

from __future__ import annotations

import csv
import io
import json
import os
import secrets
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "venue" / "src"))

from edith_venue.app import create_app
from edith_venue.config import Settings
from edith_venue.security import mac_hex, receipt_message, wipe_message
from matches.compiler import compile_event
from .rehearse_voice import rehearse_talk


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def check(response, expected=200):
    assert response.status_code == expected, (
        response.request.method,
        response.request.url.path,
        expected,
        response.status_code,
        response.text,
    )
    return response


def roster(attendees, prefix="Sample"):
    fields = (
        "external_id", "name", "company", "role", "delivery_email", "contact_email",
        "phone", "share_email", "share_phone",
    )
    csv_file = io.StringIO(newline="")
    writer = csv.DictWriter(csv_file, fields)
    writer.writeheader()
    for index, attendee in enumerate(attendees, start=1):
        writer.writerow({
            "external_id": attendee["id"],
            "name": f"{prefix} Guest {index}",
            "role": attendee["role"],
            "company": "=Demo Company",
            "delivery_email": f"{prefix.lower()}-delivery-{index}@example.test",
            "contact_email": f"{prefix.lower()}-contact-{index}@example.test",
            "phone": f"+1202555010{index}",
            "share_email": "yes",
            "share_phone": "yes",
        })
    return csv_file.getvalue()


def create_event(venue, admin, event_id, attendees, prefix):
    event = check(venue.post(
        "/v1/events", headers=bearer(admin), json={"event_id": event_id, "name": prefix},
    ), 201).json()
    headers = bearer(event["operator_token"])
    path = f"/v1/events/{event_id}"
    import_reply = check(venue.post(f"{path}/roster/import", headers=headers, json={
        "operation_id": "import-roster", "csv": roster(attendees, prefix),
    })).json()
    assert import_reply["created"] == len(attendees)
    return path, headers


def assign(venue, path, headers, attendee_id, device):
    body = {"operation_id": f"badge-{device}", "registrant_id": attendee_id, "device_id": device}
    package = check(
        venue.post(f"{path}/assignments", headers=headers, json=body), 201,
    ).json()["package"]
    assert set(package["card"]) == {"name", "role", "company"}
    return package


def signed_receipt(badge, peer, encounter_id, *, kind="approve", share=()):
    receipt = {
        "receipt_id": uuid4().hex,
        "event_id": badge["event_id"],
        "encounter_id": encounter_id,
        "assignment_id": badge["assignment_id"],
        "peer_assignment_id": peer["assignment_id"],
        "kind": kind,
        "consent_version": badge["consent_version"],
        "share": list(share),
    }
    key = bytes.fromhex(badge["credentials"]["receipt_key"])
    return {**receipt, "mac": mac_hex(key, receipt_message(**receipt))}


def sync(venue, path, badge, receipt, expected="accepted"):
    result, = check(venue.post(
        f"{path}/receipts", headers=bearer(badge["credentials"]["device_token"]),
        json={"receipts": [receipt]},
    )).json()["results"]
    assert result["receipt_id"] == receipt["receipt_id"]
    assert result["status"] == expected, result


def sync_and_return(venue, path, headers, badge, receipts, *, missing=()):
    assignment = badge["assignment_id"]
    operation = f"return-{assignment}"
    url = f"{path}/assignments/{assignment}/return"
    request = {
        "operation_id": operation,
        "journal_receipt_ids": [record["receipt_id"] for record in receipts],
    }
    refused = check(venue.post(url, headers=headers, json=request), 409 if missing else 422)
    if missing:
        error = refused.json()["error"]
        assert error["code"] == "unaccounted_receipts"
        assert sorted(error["details"]["missing"]) == sorted(missing)
    key = bytes.fromhex(badge["credentials"]["receipt_key"])
    proof = mac_hex(key, wipe_message(badge["event_id"], assignment, badge["device_id"], operation))
    request.update(wipe_proof=proof, receipts=receipts)
    for _ in range(2):
        returned = check(venue.post(url, headers=headers, json=request)).json()
        assert returned["status"] == "returned" and returned["wipe_verified"]
        assert not returned["forced"]


def rehearse_venue(venue, admin, fixture, voice_database):
    event_id = fixture["event_id"]
    attendees = fixture["attendees"]
    path, headers = create_event(venue, admin, event_id, attendees, "Sample")
    other_path, other_headers = create_event(venue, admin, "e-a00003", attendees, "Other")
    check(venue.get(f"{other_path}/registrants", headers=headers), 403)

    badges = [
        assign(venue, path, headers, attendee["id"], f"demo-{number}")
        for number, attendee in enumerate(attendees, start=1)
    ]
    a, b, c, d = badges
    check(venue.get(f"{other_path}/assignments/{a['assignment_id']}/package", headers=other_headers), 404)
    rehearse_talk(voice_database, event_id, badges)

    match_snapshot = {
        **fixture,
        "attendees": [
            {**profile, "id": badge["assignment_id"]}
            for profile, badge in zip(attendees, badges, strict=True)
        ],
    }
    packages = {p["attendee_id"]: p for p in compile_event(match_snapshot)["packages"]}
    a_match, = packages[a["assignment_id"]]["peers"]
    b_match, = packages[b["assignment_id"]]["peers"]
    assert a_match["id"] == b["assignment_id"] and b_match["id"] == a["assignment_id"]
    assert a_match["pair"] == b_match["pair"]

    happy_id, cancel_id = uuid4().hex, uuid4().hex
    first = signed_receipt(a, b, happy_id, share=("email",))
    second = signed_receipt(b, a, happy_id, share=("phone",))
    early = signed_receipt(c, d, cancel_id, share=("email",))
    cancelled = signed_receipt(c, d, cancel_id, kind="revoke")
    late = signed_receipt(d, c, cancel_id, share=("email",))

    sync(venue, path, a, first)
    pending = check(venue.get(f"{path}/preview", headers=headers)).json()["export"]
    assert pending["recipients"] == []
    sync(venue, path, b, second)
    sync(venue, path, a, first, "duplicate")
    sync(venue, path, c, early)
    sync(venue, path, c, cancelled)
    sync(venue, path, d, late)
    sync(venue, path, c, early, "duplicate")

    states = check(venue.get(f"{path}/encounters", headers=headers)).json()
    assert {row["encounter_id"]: row["state"] for row in states["encounters"]} == {
        happy_id: "saved", cancel_id: "revoked",
    }
    assert check(venue.get(f"{other_path}/encounters", headers=other_headers)).json() == {"encounters": []}

    finalise = {"operation_id": "freeze-rehearsal"}
    check(venue.post(f"{path}/finalise", headers=headers, json=finalise), 409)
    for badge, receipts in zip(badges, ([first], [second], [early, cancelled], [late]), strict=True):
        sync_and_return(venue, path, headers, badge, receipts)
    assert check(venue.get(path, headers=headers)).json()["assignments"] == {"returned": 4}

    # A verified return frees the device and its original credential remains invalid.
    reused = assign(venue, other_path, other_headers, attendees[0]["id"], a["device_id"])
    assert reused["assignment_id"] != a["assignment_id"]
    check(venue.post(
        f"{path}/receipts", headers=bearer(a["credentials"]["device_token"]),
        json={"receipts": [first]},
    ), 403)

    frozen = check(venue.post(f"{path}/finalise", headers=headers, json=finalise)).json()
    assert frozen["version"] == 1 and frozen["recipients"] == frozen["contacts"] == 2
    assert check(venue.post(f"{path}/finalise", headers=headers, json=finalise)).json() == frozen
    export = check(venue.get(f"{path}/exports/latest", headers=headers)).json()
    contacts = {row["assignment_id"]: row["contacts"] for row in export["recipients"]}
    assert contacts == {
        a["assignment_id"]: [{"name": "Sample Guest 2", "company": "=Demo Company", "phone": "+12025550102"}],
        b["assignment_id"]: [{"name": "Sample Guest 1", "company": "=Demo Company", "email": "sample-contact-1@example.test"}],
    }

    assert check(venue.post(f"{path}/cloud-export/run", headers=headers)).json()["done"] == 1
    assert check(venue.post(f"{path}/cloud-export/run", headers=headers)).json() == {
        "done": 0, "retrying": 0, "failed": 0,
    }
    assert check(venue.get(f"{path}/cloud-export", headers=headers)).json()["counts"] == {"done": 1}
    print("Venue verified reciprocal matches, bilateral receipts, late cancellation, returns and event isolation.")
    return path, other_path, export


def rehearse_worker(worker, path, other_path, export):
    status_path = f"{path}/finalisations/1"
    deadline = time.monotonic() + 15
    while True:
        status = check(worker.get(status_path)).json()
        if status["states"] == {"sent": 2}:
            break
        assert time.monotonic() < deadline, status
        time.sleep(0.1)
    assert status["mode"] == "test"
    check(worker.get(f"{other_path}/finalisations/1"), 404)
    check(worker.post(f"{other_path}/finalise", json=export), 400)

    for recipient in export["recipients"]:
        assignment_id = recipient["assignment_id"]
        inbox = f"{path}/test-inbox/1/{assignment_id}"
        check(worker.get(f"{other_path}/test-inbox/1/{assignment_id}/message.json"), 404)
        check(worker.get(f"{inbox}/message.json", headers={"Authorization": "Bearer invalid"}), 401)
        message = check(worker.get(f"{inbox}/message.json")).json()
        assert message["to"] == recipient["delivery_email"]
        contact, = recipient["contacts"]
        assert contact["name"] in message["html"]
        assert "Sample Guest 3" not in message["html"] and "Sample Guest 4" not in message["html"]

        csv_text = check(worker.get(f"{inbox}/contacts.csv")).text
        exported, = csv.DictReader(io.StringIO(csv_text))
        assert exported["Name"] == contact["name"]
        assert exported["Company"] == "'=Demo Company"
        assert exported["Email"] == contact.get("email", "")
        phone = contact.get("phone")
        assert exported["Phone"] == (f"'{phone}" if phone else "")

    replay = check(worker.post(f"{path}/finalise", json=export), 202).json()
    assert replay["replay"] is True and replay["recipient_count"] == 2
    assert check(worker.get(status_path)).json() == status
    print("Worker verified private test inboxes, consent-filtered CSVs and duplicate replay.")


def main():
    if not __debug__:
        raise SystemExit("Run the rehearsal with Python assertions enabled.")
    address = os.environ["EDITH_REHEARSAL_WORKER"]
    url = urlsplit(address)
    if (
        url.scheme != "http" or url.hostname != "127.0.0.1" or url.port is None
        or address != f"http://127.0.0.1:{url.port}"
    ):
        raise SystemExit("The rehearsal Worker must be on a literal loopback address.")
    os.environ["no_proxy"] = "127.0.0.1"
    token = os.environ["EDITH_REHEARSAL_TOKEN"]
    fixture = json.loads((ROOT / "matches" / "example.json").read_text(encoding="utf-8-sig"))
    with TemporaryDirectory(prefix="edith-rehearsal-") as local:
        settings = Settings(
            database_path=str(Path(local) / "venue.sqlite3"),
            master_secret=secrets.token_bytes(32),
            admin_token=secrets.token_urlsafe(32),
            cloud_export_url=address + "/v1/events/{event_id}/finalise",
            cloud_export_token=token,
        )
        with TestClient(create_app(settings)) as venue, httpx.Client(
            base_url=address, headers=bearer(token), trust_env=False,
        ) as worker:
            rehearsed = rehearse_venue(venue, settings.admin_token, fixture, Path(local) / "voice.sqlite3")
            rehearse_worker(worker, *rehearsed)


if __name__ == "__main__":
    main()
