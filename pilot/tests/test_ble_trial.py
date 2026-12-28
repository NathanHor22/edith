"""Tests for the desk and real venue with two synthetic USB endpoints."""
from collections import deque
from pathlib import Path
import secrets

from fastapi.testclient import TestClient
import pytest

from edith_venue.config import Settings
from edith_venue.security import mac_hex, unit_id, unit_key
from pilot.badge import Desk
from pilot.ble_trial import run_trial, verified
from pilot.launcher import create_app


class Badge:
    def __init__(self, device, key, side):
        self.device, self.key, self.side = device, key, side
        self.lines = deque()
        self.ticket = None
        self.confirm = True
        self.result = 7

    def write(self, data):
        assert len(data) < 224
        parts = data.decode("ascii").split()
        if parts[:2] == ["A", "HELLO"]:
            self.assignment, challenge = parts[2:]
            self.nonce = secrets.token_hex(16)
            msg = "\n".join(("edith-id-v1", self.device, self.assignment, challenge, self.nonce, "bound"))
            self.lines.append(f"A ID {self.nonce} bound {mac_hex(self.key, msg.encode())}\n".encode())
        elif parts[:2] in (["A", "LINK"], ["A", "MEET"]):
            side, ticket, grant = parts[2:]
            assert side == self.side and len(ticket) == 118
            self.meeting = parts[1] == "MEET"
            purpose = "edith-meet-v1" if self.meeting else "edith-link-v1"
            msg = "\n".join((purpose, self.nonce, self.assignment, side, ticket))
            assert grant == mac_hex(self.key, msg.encode())
            self.ticket = ticket
            self.lines.append(b"A ARMED\n")
        else:
            assert data == b"b" and self.ticket
            self.lines.append(b"radio: discovery link open\n")
            if self.confirm:
                self.lines.append(b"radio: peer verified\n")
            if self.meeting:
                if self.result != 5:
                    self.lines.append(b"meeting prompt drawn 3\n")
                self.lines.append(f"meeting prompt drawn {self.result}\n".encode())
            self.lines.append(b"radio: discovery ended, deinit 0\n")
        return len(data)

    def read_until(self, *args):
        return self.lines.popleft()


def test_two_bound_badges_and_incomplete_confirmation(tmp_path):
    settings = Settings(database_path=str(tmp_path / "trial.db"), master_secret=secrets.token_bytes(32),
                        admin_token=secrets.token_urlsafe(32))
    with TestClient(create_app(settings, Path(":memory:"))) as client:
        root = "/venue/v1/events"
        event = "two-badges"
        token = client.post(root, headers={"Authorization": f"Bearer {settings.admin_token}"},
                            json={"event_id": event, "name": "Trial"}).json()["operator_token"]
        headers = {"Authorization": f"Bearer {token}"}
        client.post(f"{root}/{event}/roster/import", headers=headers, json={
            "operation_id": "trial-roster",
            "csv": "external_id,name,delivery_email\na,Maya,a@example.test\nb,Kai,b@example.test\n",
        }).raise_for_status()

        def assign(guest, side):
            device = unit_id(secrets.token_bytes(6))
            port = Badge(device, unit_key(settings.master_secret, device), side)
            response = client.post(f"{root}/{event}/assignments", headers=headers, json={
                "registrant_id": guest, "device_id": device, "operation_id": "assign-" + guest})
            response.raise_for_status()
            return Desk(client, port, token, event, response.json()["package"]["assignment_id"])

        a, b = assign("a", "C"), assign("b", "P")
        with pytest.raises(ValueError, match="two assignments"):
            run_trial(a, a)
        run_trial(a, b)
        assert a.port.ticket == b.port.ticket
        old_ticket = a.port.ticket
        b.port.confirm = False
        with pytest.raises(ValueError, match="Both badges"):
            run_trial(a, b)
        assert old_ticket != a.port.ticket == b.port.ticket
        b.port.confirm = True
        for state, expected in ((5, "skipped"), (6, "undone"), (7, "confirmed")):
            a.port.result = b.port.result = state
            assert run_trial(a, b, meeting=True) == expected
        b.port.result = 6
        with pytest.raises(ValueError, match="Both badges"):
            run_trial(a, b, meeting=True)
        a.port.result = b.port.result = 8
        with pytest.raises(ValueError, match="Both badges"):
            run_trial(a, b, meeting=True)
        assert a.authorize()["status"] == b.authorize()["status"] == "active"


def test_reset_before_shutdown_fails():
    port = Badge(None, None, None)
    port.lines.extend((b"radio: peer verified\n", b"Rebooting...\n"))
    assert not verified(port)
