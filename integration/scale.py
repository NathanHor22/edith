"""Exercise the local event APIs with synthetic guests. No network or devices."""

import argparse
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from fleet.observe import Venue
from fleet.rehearsal import rehearse
from .rehearse import (
    Settings, assign, check, create_app, create_event, signed_receipt, sync, sync_and_return,
)
from .rehearse_voice import rehearse_room_uploads, rehearse_talk


def access_point_outage(event, badges):
    """Simulate a failed coverage area while another area keeps serving."""
    monitor = Venue(event)
    devices = [badge["device_id"] for badge in badges]
    # Four areas, 25 stations per AP. The first area loses its uplink.
    lost = {device for i, device in enumerate(devices) if (i // 25) % 4 == 0}
    healthy = set(devices) - lost
    sleeping = set(sorted(lost)[::5])

    def signal(at, kind, **fields):
        return monitor.apply(dict(event=event, at=at, kind=kind, **fields))

    signal(0, "session", cursor=1, session="first-talk")
    for device in devices:
        signal(0, "connect", worker=device, cursor=0)
    for device in sleeping:
        signal(1, "sleep", worker=device, wake_at=30)
    for at in range(5, 31, 5):
        if at == 10:
            signal(at, "session", cursor=2, session=None)
        if at == 20:
            signal(at, "session", cursor=3, session="second-talk")
        for device in healthy:
            signal(at, "heartbeat", worker=device)
        if at == 15:
            states = monitor.snapshot(at)["workers"]
            assert {d for d, state in states.items() if state == "offline"} == lost - sleeping
            assert {d for d, state in states.items() if state == "sleeping"} == sleeping
            assert {d for d, state in states.items() if state == "online"} == healthy
        if at in (25, 30):
            for device in sorted(lost - sleeping if at == 25 else sleeping):
                reply = signal(at, "connect", worker=device, cursor=1)
                assert (reply["cursor"], reply["session"]) == (3, "second-talk")
    states = monitor.snapshot(30)["workers"]
    assert all(states[d] == "online" for d in healthy | sleeping)
    assert all(states[d] == "heartbeat_due" for d in lost - sleeping)
    for device in lost - sleeping:
        signal(30, "heartbeat", worker=device)
    assert monitor.snapshot(30)["counts"] == {"online": len(badges)}
    print(f"Simulated area outage with {len(healthy)} online, {len(lost) - len(sleeping)} "
          f"offline and {len(sleeping)} sleeping. All recovered the active session.")
    return lost


def reconcile(venue, path, headers, badges, delayed):
    # Everyone meets both neighbours. Keep an independent expected address
    # book so even a permutation of valid recipients fails the rehearsal.
    journals = [[] for _ in badges]
    pending = []
    backlog = []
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
        outgoing = [second]
        if i % 5 == 0:
            undo = signed_receipt(right, left, encounter, kind="revoke")
            journals[j].append(undo)
            outgoing.append(undo)
            states[encounter] = "revoked"
        else:
            states[encounter] = "saved"
            for owner, peer in ((i, j), (j, i)):
                expected[owner].append({
                    "name": f"Sample Guest {peer + 1}", "company": "=Demo Company",
                    "email": f"sample-contact-{peer + 1}@example.test",
                })
        if right["device_id"] in delayed:
            backlog.append((right, outgoing))
        else:
            for receipt in outgoing:
                sync(venue, path, right, receipt)
            sync(venue, path, right, second, "duplicate")

    # The unaffected areas kept syncing. The missing area now replays
    # newest first, including cancellations that arrive before approvals.
    seen = check(venue.get(f"{path}/encounters", headers=headers)).json()["encounters"]
    assert len(seen) == len(badges) - len(delayed)
    for badge, outgoing in reversed(backlog):
        for receipt in reversed(outgoing):
            sync(venue, path, badge, receipt)
        sync(venue, path, badge, outgoing[0], "duplicate")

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
            delayed = access_point_outage(event, badges) if size >= 100 else set()
            rehearse_room_uploads(root / "uploads.sqlite3", event, badges, delayed)
            reconcile(venue, path, headers, badges, delayed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", type=int, choices=(25, 100, 500))
    run(parser.parse_args().size)
