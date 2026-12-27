"""Fixtures. Every secret is generated per test run; every person is synthetic."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from edith_venue import Settings, create_app
from edith_venue.security import receipt_message, mac_hex, wipe_message

ROSTER = (Path(__file__).resolve().parent.parent / "examples" / "synthetic_roster.csv").read_text()


class FakeClock:
    def __init__(self, start: float = 1_900_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


@dataclass
class Badge:
    """Host-side stand-in for badge firmware: holds the package and signs receipts."""

    package: dict[str, Any]

    @property
    def assignment_id(self) -> str:
        return self.package["assignment_id"]

    @property
    def token(self) -> str:
        return self.package["credentials"]["device_token"]

    @property
    def key(self) -> bytes:
        return bytes.fromhex(self.package["credentials"]["receipt_key"])

    journal: list[dict[str, Any]] = field(default_factory=list)

    def receipt(self, encounter_id: str, peer: "Badge | str", kind: str = "approve",
                share: list[str] | None = None, **overrides: Any) -> dict[str, Any]:
        r = {
            "receipt_id": secrets.token_hex(16),
            "event_id": self.package["event_id"],
            "encounter_id": encounter_id,
            "assignment_id": self.assignment_id,
            "peer_assignment_id": peer if isinstance(peer, str) else peer.assignment_id,
            "kind": kind,
            "consent_version": self.package["consent_version"],
            "share": sorted(self.package["share"] if share is None else share),
        }
        r.update({k: v for k, v in overrides.items() if k != "mac"})
        r["mac"] = overrides.get("mac") or mac_hex(self.key, receipt_message(**r))
        self.journal.append(r)
        return r

    def wipe_proof(self, operation_id: str) -> str:
        p = self.package
        return mac_hex(self.key, wipe_message(p["event_id"], p["assignment_id"], p["device_id"], operation_id))


class Venue:
    """Thin API client used by tests."""

    def __init__(self, client: TestClient, admin_token: str) -> None:
        self.client = client
        self.admin = {"Authorization": f"Bearer {admin_token}"}

    def create_event(self, event_id: str, name: str = "Synthetic Meetup") -> dict[str, str]:
        r = self.client.post("/v1/events", json={"event_id": event_id, "name": name}, headers=self.admin)
        assert r.status_code == 201, r.text
        return {"Authorization": f"Bearer {r.json()['operator_token']}"}

    @staticmethod
    def op() -> str:
        return "op-" + secrets.token_hex(8)

    def import_csv(self, event_id: str, op: dict, text: str = ROSTER, operation_id: str | None = None):
        return self.client.post(
            f"/v1/events/{event_id}/roster/import",
            json={"operation_id": operation_id or self.op(), "csv": text},
            headers=op,
        )

    def assign(self, event_id: str, op: dict, registrant_id: str, device_id: str) -> Badge:
        r = self.client.post(
            f"/v1/events/{event_id}/assignments",
            json={"operation_id": self.op(), "registrant_id": registrant_id, "device_id": device_id},
            headers=op,
        )
        assert r.status_code == 201, r.text
        return Badge(r.json()["package"])

    def sync(self, event_id: str, auth: dict | Badge, *receipts: dict[str, Any]) -> list[dict[str, Any]]:
        headers = {"Authorization": f"Bearer {auth.token}"} if isinstance(auth, Badge) else auth
        r = self.client.post(f"/v1/events/{event_id}/receipts", json={"receipts": list(receipts)}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["results"]

    def give_back(self, event_id: str, op: dict, badge: Badge, **extra: Any):
        operation_id = extra.pop("operation_id", None) or self.op()
        body = {
            "operation_id": operation_id,
            "receipts": badge.journal,
            "journal_receipt_ids": [r["receipt_id"] for r in badge.journal],
            "wipe_proof": badge.wipe_proof(operation_id),
            **extra,
        }
        return self.client.post(f"/v1/events/{event_id}/assignments/{badge.assignment_id}/return",
                                json=body, headers=op)

    def finalise(self, event_id: str, op: dict, **extra: Any):
        return self.client.post(f"/v1/events/{event_id}/finalise",
                                json={"operation_id": self.op(), **extra}, headers=op)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=str(tmp_path / "venue.sqlite3"),
        master_secret=secrets.token_bytes(32),
        admin_token=secrets.token_urlsafe(32),
    )


@pytest.fixture
def make_venue(settings: Settings, clock: FakeClock) -> Callable[..., Venue]:
    def build(**kwargs: Any) -> Venue:
        app = create_app(settings, clock=clock, **kwargs)
        return Venue(TestClient(app), settings.admin_token)

    return build


@pytest.fixture
def venue(make_venue: Callable[..., Venue]) -> Venue:
    return make_venue()


@pytest.fixture
def event(venue: Venue) -> tuple[str, dict]:
    """An event with the synthetic roster imported."""
    op = venue.create_event("synthetic-meetup")
    r = venue.import_csv("synthetic-meetup", op)
    assert r.status_code == 200, r.text
    return "synthetic-meetup", op
