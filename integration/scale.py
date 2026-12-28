"""Exercise the local event APIs with synthetic guests. No network or devices."""

import argparse
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from fleet.rehearsal import rehearse
from .rehearse import (
    Settings, assign, check, create_app, create_event, signed_receipt, sync, sync_and_return,
)
from .rehearse_voice import rehearse_talk


def reconcile(venue, path, headers, badges):
    # Everyone meets both neighbours. Keep an independent expected address
    # book so even a permutation of valid recipients fails the rehearsal.
    journals = [[] for _ in badges]
    pending = []
    expected = [[] for _ in badges]
    states = {}
    for i, left in enumerate(badges):
        j = (i + 1) % len(badges)
        right = badges[j]
        encounter = uuid4().hex
        first = signed_receipt(left, right, encounter, share=("email",))
        second = signed_receipt(right, left, encounter, share=("email",))
        journals[i].append(first)
        pending.append(first["receipt_id"])
        journals[j].append(second)
        sync(venue, path, right, second)
        if i % 5 == 0:
            undo = signed_receipt(right, left, encounter, kind="revoke")
            journals[j].append(undo)
            sync(venue, path, right, undo)
            states[encounter] = "revoked"
        else:
            states[encounter] = "saved"
            for owner, peer in ((i, j), (j, i)):
                expected[owner].append({
                    "name": f"Sample Guest {peer + 1}", "company": "=Demo Company",
                    "email": f"sample-contact-{peer + 1}@example.test",
                })
        sync(venue, path, right, second, "duplicate")

    # Other halves are still offline. Their late arrival on return must
    # respect cancellations made while the devices were apart.
    preview = check(venue.get(f"{path}/preview", headers=headers)).json()["export"]
    assert preview["recipients"] == []
    for badge, journal, missing in zip(badges, journals, pending, strict=True):
        sync_and_return(venue, path, headers, badge, journal, missing=[missing])
    assert check(venue.get(path, headers=headers)).json()["assignments"] == {"returned": len(badges)}
    rows = check(venue.get(f"{path}/encounters", headers=headers)).json()["encounters"]
    assert len(rows) == len(states)
    assert {row["encounter_id"]: row["state"] for row in rows} == states

    operation = {"operation_id": "freeze-room"}
    result = check(venue.post(f"{path}/finalise", headers=headers, json=operation)).json()
    assert check(venue.post(f"{path}/finalise", headers=headers, json=operation)).json() == result
    recipients = check(venue.get(f"{path}/exports/latest", headers=headers)).json()["recipients"]
    assert result["recipients"] == len(recipients) == len(badges)
    assert result["contacts"] == sum(map(len, expected))
    by_assignment = {item["assignment_id"]: item for item in recipients}
    for i, badge in enumerate(badges):
        record = by_assignment[badge["assignment_id"]]
        assert record["delivery_email"] == f"sample-delivery-{i + 1}@example.test"
        assert record["contacts"] == sorted(expected[i], key=lambda item: item["name"])
    print(f"Verified {len(badges)} simulated returns, {len(recipients)} private lists, "
          f"{result['contacts']} contact entries and {list(states.values()).count('revoked')} cancellations.")


def run(size):
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled.")
    assert rehearse(size)["passed"]
    attendees = [{"id": f"guest-{i}", "role": "Guest"} for i in range(1, size + 1)]
    event = f"room-{size}"
    with TemporaryDirectory(prefix="edith-room-") as folder:
        root = Path(folder)
        settings = Settings(str(root / "venue.sqlite3"), secrets.token_bytes(32), secrets.token_urlsafe(32))
        with TestClient(create_app(settings)) as venue:
            path, headers = create_event(venue, settings.admin_token, event, attendees, "Sample")
            badges = [assign(venue, path, headers, person["id"], f"demo-{i}")
                      for i, person in enumerate(attendees, 1)]
            rehearse_talk(root / "talk.sqlite3", event, badges)
            reconcile(venue, path, headers, badges)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", type=int, choices=(25,))
    run(parser.parse_args().size)
