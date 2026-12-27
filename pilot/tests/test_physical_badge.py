"""Opt-in bench test. Only use an empty, privately enrolled test badge."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import time

from fastapi.testclient import TestClient
import pytest

from edith_venue.config import Settings
from pilot.badge import Desk, WIPED
from pilot.enroll import connected_id
from pilot.launcher import create_app
from pilot.name_card import exchange, render, send_rows, usb


@pytest.mark.skipif(os.getenv("EDITH_BADGE_TRIAL") != "synthetic-only",
                    reason="requires a dedicated enrolled USB badge")
def test_enrolled_badge(tmp_path):
    port = os.environ["EDITH_TEST_PORT"]
    device = connected_id(port)
    font = os.environ["EDITH_TEST_FONT"]
    settings = Settings(database_path=str(tmp_path / "trial.db"),
                        master_secret=bytes.fromhex(os.environ["EDITH_VENUE_SECRET"]),
                        admin_token=secrets.token_hex(24))
    app = create_app(settings, Path(":memory:"))
    root = "/venue/v1/events"
    event = "test-day"
    with TestClient(app) as client, usb(port) as wire:
        exchange(wire, "I STATUS", b"I EMPTY")
        key = client.get("/venue/v1/trust-anchor").json()["public_key"]
        op = client.post(root, headers={"Authorization": f"Bearer {settings.admin_token}"},
                         json={"event_id": event, "name": "Synthetic"}).json()["operator_token"]
        headers = {"Authorization": f"Bearer {op}"}
        client.post(f"{root}/{event}/roster/import", headers=headers, json={
            "operation_id": "stage-roster",
            "csv": "external_id,name,delivery_email\na,Maya,a@example.test\nb,Kai,b@example.test\n",
        }).raise_for_status()

        def bind(guest):
            response = client.post(f"{root}/{event}/assignments", headers=headers,
                                   json={"registrant_id": guest, "device_id": device,
                                         "operation_id": "assign-" + secrets.token_hex(8)})
            if response.status_code == 409:
                assert response.json()["error"]["code"] == "device_busy"
                return None
            response.raise_for_status()
            return Desk(client, wire, op, event, response.json()["package"]["assignment_id"])

        first = bind("a")
        assert first.authorize()["state"] == "empty"
        # A new challenge invalidates a previously authorized image.
        pixels = render("Maya", font)
        stale = first.authorize("show", pixels)
        fresh = first.authorize("show", pixels)
        exchange(wire, f"I BEGIN {fresh['seconds']:08x}", b"I OK BEGIN")
        send_rows(wire, pixels)
        exchange(wire, "A SHOW " + stale["grant"], b"A ERR")
        exchange(wire, "I STATUS", b"I EMPTY")
        # An authentic grant cannot be used for other pixels.
        fresh = first.authorize("show", pixels)
        exchange(wire, f"I BEGIN {fresh['seconds']:08x}", b"I OK BEGIN")
        send_rows(wire, render("Kai", font))
        exchange(wire, "A SHOW " + fresh["grant"], b"A ERR")
        assert first.authorize()["state"] == "empty"
        print("Stale grant and changed pixels rejected.", flush=True)

        start = time.monotonic()
        first.issue(device, key, font)
        print(f"First assignment verified in {time.monotonic() - start:.2f}s.", flush=True)
        try:
            assert bind("b") is None
            exchange(wire, "I CLEAR", b"I ERR")
            assert first.authorize()["state"] == "bound"
            exchange(wire, "V BEGIN 12345678 64 9443 1900000000 120", b"V OK BEGIN")
            # Lose the proof between the hardware wipe and the venue POST.
            grant = first.authorize("wipe")
            lost, = exchange(wire, f"A WIPE {event} {grant['operation_id']} {grant['grant']}", WIPED)
            exchange(wire, "V DATA 12345678 0 01", b"V ERR")
            assert first.authorize()["state"] == "empty"
            with pytest.raises(ValueError):
                first.authorize("show", pixels)
            first.authorize("wipe")
            with pytest.raises(ValueError):
                first.post("/return", {"operation_id": grant["operation_id"], "wipe_proof": lost.decode()})
            assert bind("b") is None
            print("Name and staged Wi-Fi configuration cleared. Venue still blocks reuse.", flush=True)
        finally:
            first.release()
        first.release()
        assert first.authorize()["status"] == "returned"
        second = bind("b")
        assert second.assignment != first.assignment
        second.issue(device, key, font)
        try:
            with pytest.raises(ValueError):
                first.release()
            assert second.authorize()["state"] == "bound"
            client.post(second.path + "/revoke", headers=headers,
                        json={"operation_id": "revoke-second", "reason": "test"}).raise_for_status()
        finally:
            second.release()
        assert second.authorize()["status"] == "returned"
        exchange(wire, "I STATUS", b"I EMPTY")
        print("Lost reply recovered. Reassignment, stale return and revoked return passed.", flush=True)
