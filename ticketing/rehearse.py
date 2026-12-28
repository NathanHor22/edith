"""Replay a synthetic Luma snapshot and compare it with the offline CSV desk."""

from __future__ import annotations

import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from edith_venue import Settings, create_app
from edith_venue.security import mac_hex, wipe_message

from .luma import GET, LIST, stage

PROVIDER_EVENT = "evt-synthetic"
CSV_HEADER = "external_id,name,delivery_email,status,networking_opt_in\r\n"
CSV_FIRST = CSV_HEADER + (
    "luma-gst-first,Guest First,first@example.test,active,0\r\n"
    "luma-gst-second,Guest Second,second@example.test,active,0\r\n"
)
CSV_UPDATE = CSV_HEADER + (
    "luma-gst-first,Guest First,first@example.test,cancelled,0\r\n"
    "luma-gst-late,Guest Late,late@example.test,active,0\r\n"
)


def guest(suffix, status="approved"):
    return {
        "id": "gst-" + suffix,
        "approval_status": status,
        "user_name": "Guest " + suffix.title(),
        "user_email": f"{suffix}@example.test",
        "event_tickets": [{"id": "tkt-" + suffix}],
    }


def provider(*, update=False):
    first = guest("first", "declined" if update else "approved")
    second = guest("second")
    last_page = [first, guest("late")] if update else [first]
    details = {row["id"]: row for row in [first, second, *last_page]}

    def read(path, query):
        assert query["event_id"] == PROVIDER_EVENT
        if path == LIST:
            if "pagination_cursor" not in query:
                return {"entries": [first, second], "has_more": True, "next_cursor": "page-two"}
            assert query["pagination_cursor"] == "page-two"
            return {"entries": last_page, "has_more": False}
        assert path == GET
        return {**details[query["id"]], "is_ticket_key_invalidated": False,
                "event_ticket_orders": [{"amount_refunded": 0}]}

    return read


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def apply(client, prefix, auth, request):
    return client.post(f"{prefix}/roster/import", headers=auth, json=request).raise_for_status().json()


def assign(client, prefix, auth, suffix, device):
    return client.post(f"{prefix}/assignments", headers=auth, json={
        "operation_id": f"assign-{suffix}-{device}", "registrant_id": f"luma-gst-{suffix}", "device_id": device,
    })


def prepare_desk(client, settings, event, use_provider):
    event_response = client.post("/v1/events", headers=headers(settings.admin_token), json={
        "event_id": event, "name": "Synthetic ticketing rehearsal",
    })
    auth = headers(event_response.raise_for_status().json()["operator_token"])
    prefix = f"/v1/events/{event}"

    if use_provider:
        baseline = stage(provider(), PROVIDER_EVENT, event)
        assert not baseline["blocked"]
        first_import = baseline["import_request"]
        update = stage(provider(update=True), PROVIDER_EVENT, event, baseline)
        assert not update["blocked"]
        assert update == stage(provider(update=True), PROVIDER_EVENT, event, baseline)
        assert stage(provider(update=True), PROVIDER_EVENT, event, update)["import_request"] is None
        next_import = update["import_request"]
    else:
        first_import = {"operation_id": "csv-original", "csv": CSV_FIRST}
        next_import = {"operation_id": "csv-corrections", "csv": CSV_UPDATE}

    assert apply(client, prefix, auth, first_import)["created"] == 2
    device = f"badge-{event}"
    first_badge = assign(client, prefix, auth, "first", device).raise_for_status().json()["package"]
    assert first_badge["share"] == []
    summary = apply(client, prefix, auth, next_import)
    assert summary["created"] == summary["updated"] == summary["revoked_assignments"] == 1
    assert apply(client, prefix, auth, next_import) == summary
    return prefix, auth, first_badge


def finish_offline(client, prefix, auth, cancelled):
    aid = cancelled["assignment_id"]
    token = cancelled["credentials"]["device_token"]
    assert client.post(f"{prefix}/receipts", headers=headers(token), json={"receipts": [{}]}).status_code == 403
    attempt = assign(client, prefix, auth, "late", cancelled["device_id"])
    assert attempt.status_code == 409 and attempt.json()["error"]["code"] == "device_busy"

    operation = "return-cancelled"
    key = bytes.fromhex(cancelled["credentials"]["receipt_key"])
    proof = mac_hex(key, wipe_message(cancelled["event_id"], aid, cancelled["device_id"], operation))
    returned = client.post(f"{prefix}/assignments/{aid}/return", headers=auth, json={
        "operation_id": operation, "wipe_proof": proof,
    }).raise_for_status().json()
    assert returned["previous_status"] == "revoked" and returned["wipe_verified"]
    late = assign(client, prefix, auth, "late", cancelled["device_id"]).raise_for_status().json()["package"]
    assert late["assignment_id"] != aid and late["share"] == []
    rows = client.get(f"{prefix}/registrants", headers=auth).raise_for_status().json()["registrants"]
    return [(row["registrant_id"], row["status"], bool(row["checked_in_at"]),
             bool(row["active_assignment_id"]), row["networking_opt_in"]) for row in rows]


def main():
    if not __debug__:
        raise SystemExit("Run the rehearsal with Python assertions enabled.")
    with TemporaryDirectory(prefix="edith-ticket-rehearsal-") as work:
        settings = Settings(database_path=str(Path(work) / "venue.sqlite3"),
                            master_secret=secrets.token_bytes(32), admin_token=secrets.token_urlsafe(32))
        with TestClient(create_app(settings)) as client:
            luma = prepare_desk(client, settings, "synthetic-luma", True)
            csv = prepare_desk(client, settings, "synthetic-csv", False)
        # A restarted venue works entirely from the saved roster and badge journal.
        with TestClient(create_app(settings)) as client:
            assert finish_offline(client, *luma) == finish_offline(client, *csv) == [
                ("luma-gst-first", "cancelled", True, False, 0),
                ("luma-gst-late", "active", True, True, 0),
                ("luma-gst-second", "active", False, False, 0),
            ]
    print("Synthetic Luma and CSV produced equivalent desks after replay, cancellation, return and restart.")


if __name__ == "__main__":
    main()
