"""Tests for the desk and real venue with two synthetic USB endpoints."""
from collections import deque
from hashlib import sha256
from pathlib import Path
import secrets

from fastapi.testclient import TestClient
import pytest

from edith_venue.config import Settings
from edith_venue.security import compact_receipt_key, mac_hex, receipt_message, unit_id, unit_key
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
        self.record = None

    def write(self, data):
        assert len(data) < 288
        parts = data.decode("ascii").split()
        if parts[:2] == ["A", "HELLO"]:
            self.assignment, challenge = parts[2:]
            self.nonce = secrets.token_hex(16)
            msg = "\n".join(("edith-id-v1", self.device, self.assignment, challenge, self.nonce, "bound"))
            self.lines.append(f"A ID {self.nonce} bound {mac_hex(self.key, msg.encode())}\n".encode())
        elif parts[:2] in (["A", "LINK"], ["A", "MEET"], ["A", "SAVE"]):
            side, ticket, *context, grant = parts[2:]
            assert side == self.side and len(ticket) == 118
            self.meeting = parts[1] != "LINK"
            self.peer = context[0][:32] if parts[1] == "SAVE" else None
            purpose = f"edith-{parts[1].lower()}-v1"
            msg = "\n".join((purpose, self.nonce, self.assignment, side, ticket, *context))
            assert grant == mac_hex(self.key, msg.encode())
            self.ticket = ticket
            self.lines.append(b"A ARMED\n")
        elif parts[:2] == ["A", "READ"]:
            event, index, grant = parts[2:]
            msg = "\n".join(("edith-read-v1", self.nonce, event, self.assignment, index))
            assert grant == mac_hex(self.key, msg.encode())
            if index != "00" or not self.record:
                self.lines.append(b"A END\n")
            else:
                peer, eid = self.record
                rid = sha256(f"{eid}\n{self.assignment}".encode()).hexdigest()[:32]
                msg = receipt_message(receipt_id=rid, event_id=event, encounter_id=eid,
                                      assignment_id=self.assignment, peer_assignment_id=peer,
                                      kind="approve", consent_version=1, share=[])
                tag = mac_hex(compact_receipt_key(self.key, event, self.assignment), msg)
                self.lines.append(f"A ROW {rid} {eid} {peer} 1 0 {tag}\n".encode())
        else:
            assert data == b"b" and self.ticket
            self.lines.append(b"radio: discovery link open\n")
            if self.confirm:
                self.lines.append(b"radio: peer verified\n")
            if self.meeting:
                if self.peer and self.result == 9:
                    self.record = self.peer, sha256(self.ticket.encode()).hexdigest()[:32]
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
        for state, expected in ((5, "skipped"), (6, "undone")):
            a.port.result = b.port.result = state
            assert run_trial(a, b, save=True) == expected
            assert a.sync() == b.sync() == []
        a.port.result = b.port.result = 7
        with pytest.raises(ValueError, match="Both badges"):
            run_trial(a, b, save=True)
        a.port.result = b.port.result = 9
        assert run_trial(a, b, save=True) == "saved"
        assert a.sync()[0]["encounter_state"] == "pending"
        assert a.sync()[0]["status"] == "duplicate"
        assert b.sync()[0]["encounter_state"] == "saved"
        assert b.sync()[0]["status"] == "duplicate"
        b.port.record = ("0" * 32, b.port.record[1])
        with pytest.raises(ValueError, match="account for all"):
            b.sync()


def test_reset_before_shutdown_fails():
    port = Badge(None, None, None)
    port.lines.extend((b"radio: peer verified\n", b"Rebooting...\n"))
    assert not verified(port)


def test_reconnect_retries_only_identification():
    class ColdPort(Badge):
        first = True
        retried = False

        def write(self, data):
            if self.first:
                self.first = False
                self.missed = data
                raise TimeoutError()
            if data == b"\n":
                return 1
            assert data != self.missed and data.startswith(b"A HELLO ")
            return super().write(data)

        def reset_input_buffer(self):
            self.retried = True

    port = ColdPort("dummy", secrets.token_bytes(32), "C")
    desk = Desk(None, port, None, "sample", "a" * 32)
    assert desk.proof()["state"] == "bound" and port.retried
