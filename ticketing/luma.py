"""Stage a read-only Luma guest snapshot for Edith's roster import."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://public-api.luma.com"
LIST = "/v1/events/guests/list"
GET = "/v1/events/guests/get"
LIMIT = 5_000
COLUMNS = (
    "external_id", "name", "delivery_email", "status", "networking_opt_in",
    "share_email", "share_phone", "share_linkedin",
)
APPROVALS = {"approved", "session", "pending_approval", "invited", "declined", "waitlist"}
GUEST_ID = re.compile(r"gst-[A-Za-z0-9._-]{1,55}")
LUMA_EVENT = re.compile(r"evt-[A-Za-z0-9_-]{1,96}")
VENUE_EVENT = re.compile(r"[a-z0-9][a-z0-9-]{2,63}")
EMAIL = re.compile(r'[^@\s,;<>"]{1,64}@[^@\s,;<>"]+\.[^@\s,;<>"]+')


class AdapterError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_reader(key):
    opener = build_opener(NoRedirect())
    next_request = 0.0

    def get(path, query):
        nonlocal next_request
        request = Request(
            BASE + path + "?" + urlencode(query),
            headers={"x-luma-api-key": key, "Accept": "application/json"},
        )
        for attempt in range(3):
            time.sleep(max(0.0, next_request - time.monotonic()))
            # Pace within the published 200/minute calendar cap. Other clients can share it.
            next_request = time.monotonic() + 0.32
            try:
                with opener.open(request, timeout=20) as response:
                    data = response.read(8_000_001)
                    if len(data) > 8_000_000:
                        raise AdapterError("Luma response exceeds the local size limit")
                    return json.loads(data)
            except HTTPError as exc:
                if exc.code != 429:
                    raise AdapterError(f"Luma returned HTTP {exc.code}") from None
                value = exc.headers.get("Retry-After", "")
                delay = int(value) if re.fullmatch(r"[0-9]{1,6}", value) else 60
                if attempt == 2 or delay > 120:
                    raise AdapterError("Luma rate limit persists. Wait before retrying") from None
                print("Luma rate limit reached. Waiting before retrying.", file=sys.stderr)
                next_request = time.monotonic() + max(delay, 1)
            except (OSError, URLError, UnicodeError, ValueError):
                raise AdapterError("Luma request failed or response was invalid JSON") from None

    return get


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def guest_identity(raw):
    if not isinstance(raw, dict):
        raise AdapterError("Guest response contains an invalid record")
    guest_id = raw.get("id")
    if not isinstance(guest_id, str) or not GUEST_ID.fullmatch(guest_id):
        raise AdapterError("Guest response contains an invalid guest ID")
    approval = raw.get("approval_status")
    if not isinstance(approval, str) or approval not in APPROVALS:
        raise AdapterError("Guest response contains an unknown approval status")
    ticket_rows = raw.get("event_tickets")
    if not isinstance(ticket_rows, list):
        raise AdapterError("Guest response is missing ticket data")
    tickets = []
    for ticket in ticket_rows:
        ticket_id = ticket.get("id") if isinstance(ticket, dict) else None
        if not isinstance(ticket_id, str) or not ticket_id or ticket_id in tickets:
            raise AdapterError("Guest response contains invalid ticket identifiers")
        tickets.append(ticket_id)
    name = raw.get("user_name")
    if isinstance(name, str):
        name = name.strip()
    if not name:
        parts = (raw.get("user_first_name"), raw.get("user_last_name"))
        name = " ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())
    email = raw.get("user_email")
    return guest_id, approval, tuple(sorted(tickets)), name, email.strip() if isinstance(email, str) else None


def pull(get, event):
    guests = {}
    seen_cursors = set()
    query = {"event_id": event, "pagination_limit": 100, "sort_column": "created_at",
             "sort_direction": "asc"}
    for _ in range(1000):
        page = get(LIST, query.copy())
        if (not isinstance(page, dict) or not isinstance(page.get("entries"), list)
                or type(page.get("has_more")) is not bool):
            raise AdapterError("Luma pagination response does not match its published schema")
        for raw in page["entries"]:
            guest = guest_identity(raw)
            previous = guests.setdefault(guest[0], guest)
            if previous != guest:
                raise AdapterError(f"Conflicting duplicate guest {guest[0]}. Pull again")
        if len(guests) > LIMIT:
            raise AdapterError("Snapshot exceeds the venue's default 5,000 row limit")
        if not page["has_more"]:
            return guests
        cursor = page.get("next_cursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
            raise AdapterError("Luma pagination cursor is missing or repeated")
        seen_cursors.add(cursor)
        query["pagination_cursor"] = cursor
    raise AdapterError("Luma pagination exceeded the local page limit")


def eligibility(get, event, guest):
    guest_id, approval, tickets, _, _ = guest
    if approval != "approved":
        return "inactive", approval
    detail = get(GET, {"event_id": event, "id": guest_id})
    if guest_identity(detail) != guest:
        raise AdapterError(f"Guest {guest_id} changed while reading Luma. Pull again")
    orders = detail.get("event_ticket_orders")
    invalidated = detail.get("is_ticket_key_invalidated")
    if not isinstance(orders, list) or type(invalidated) is not bool:
        raise AdapterError("Luma guest response is missing ticket order details")
    refunds = []
    for order in orders:
        amount = order.get("amount_refunded") if isinstance(order, dict) else None
        if type(amount) not in (int, float) or not 0 <= amount <= 1e18 or not math.isfinite(amount):
            raise AdapterError("Luma ticket order has an invalid refund amount")
        refunds.append(amount)
    if invalidated or any(refunds):
        return "inactive", "refund_or_invalidated_ticket"
    if not tickets:
        return "inactive", "no_current_ticket"
    if len(tickets) > 1:
        return "hold", "multiple_tickets"
    return "active", "approved"


def prior_manifest(previous, luma_event, venue_event):
    scope = {"luma_event": luma_event, "venue_event": venue_event}
    if previous is None:
        return {}
    if (not isinstance(previous, dict) or previous.get("version") != 1
            or previous.get("scope") != scope or previous.get("blocked") is not False
            or not isinstance(previous.get("manifest"), dict)):
        raise AdapterError("Previous bundle is blocked, invalid or belongs to another event")
    for guest, entry in previous["manifest"].items():
        if (not GUEST_ID.fullmatch(guest) or not isinstance(entry, dict)
                or entry.get("status") not in ("active", "cancelled")
                or any(not isinstance(entry.get(k), str) or not re.fullmatch(r"[0-9a-f]{64}", entry[k])
                       for k in ("identity", "tickets"))):
            raise AdapterError("Previous bundle has an invalid guest manifest")
    return previous["manifest"]


def stage(get, luma_event, venue_event, previous=None):
    if not LUMA_EVENT.fullmatch(luma_event) or not VENUE_EVENT.fullmatch(venue_event):
        raise AdapterError("Invalid Luma or venue event ID")
    before = prior_manifest(previous, luma_event, venue_event)
    guests = pull(get, luma_event)
    manifest = before.copy()
    scope = {"luma_event": luma_event, "venue_event": venue_event}
    blocked = False
    flags = []
    rows = []
    for guest_id in sorted(set(guests) | set(before)):
        prior = before.get(guest_id)
        guest = guests.get(guest_id)
        if guest is None:
            if prior["status"] == "active":
                flags.append({"guest_id": guest_id, "reason": "previously_active_guest_missing"})
                blocked = True
            continue
        _, _, tickets, name, email = guest
        state, reason = eligibility(get, luma_event, guest)
        if state == "inactive":
            flags.append({"guest_id": guest_id, "reason": reason})
            if prior is None or prior["status"] == "cancelled":
                continue
        valid_name = (isinstance(name, str) and 0 < len(name) <= 120
                      and not re.search(r"[\x00-\x1f\x7f]", name))
        valid_email = (isinstance(email, str) and len(email) <= 254 and EMAIL.fullmatch(email)
                       and not re.search(r"[\x00-\x1f\x7f]", email))
        identity = digest([name, email])
        ticket_hash = digest(tickets)
        issue = None
        if not valid_name or not valid_email:
            issue = "invalid_identity_for_venue"
        elif prior and prior["identity"] != identity:
            issue = "guest_identity_changed"
        elif state == "hold":
            issue = reason
        elif prior and state == "active":
            if prior["status"] == "cancelled":
                issue = "reinstatement_requires_review"
            elif prior["tickets"] != ticket_hash:
                issue = "ticket_replaced_requires_review"
            else:
                continue
        if issue:
            blocked = True
            flags.append({"guest_id": guest_id, "reason": issue})
            continue
        status = "active" if state == "active" else "cancelled"
        rows.append((f"luma-{guest_id}", name, email, status, "0", "0", "0", "0"))
        manifest[guest_id] = {"status": status, "identity": identity, "tickets": ticket_hash}

    body = None
    if rows and not blocked:
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(COLUMNS)
        writer.writerows(rows)
        csv_text = buffer.getvalue()
        if len(rows) > LIMIT or len(csv_text.encode()) > 2_000_000:
            raise AdapterError("CSV exceeds the venue's default import limits")
        operation_id = "luma-" + digest([scope, before, csv_text])
        body = {"operation_id": operation_id, "csv": csv_text}
    return {
        "version": 1, "scope": scope, "blocked": blocked, "review": flags,
        "manifest": before if blocked else manifest, "import_request": body,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--luma-event", required=True)
    parser.add_argument("--venue-event", required=True)
    parser.add_argument("--previous", type=Path, help="last reviewed and applied bundle")
    parser.add_argument("--out", required=True, type=Path, help="new private JSON handoff file")
    args = parser.parse_args(argv)
    try:
        key = os.environ.get("LUMA_API_KEY")
        if not key:
            raise AdapterError("LUMA_API_KEY is required for network pulls")
        if args.out.exists():
            raise AdapterError("Output already exists. Choose a new path")
        previous = json.loads(args.previous.read_text(encoding="utf-8")) if args.previous else None
        bundle = stage(http_reader(key), args.luma_event, args.venue_event, previous)
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            json.dump(bundle, output, indent=2, ensure_ascii=False)
            output.write("\n")
        print(f"Review records: {len(bundle['review'])}. Staged import: {bundle['import_request'] is not None}.")
        return 2 if bundle["blocked"] else 0
    except AdapterError as exc:
        print(exc, file=sys.stderr)
    except (OSError, ValueError):
        print("Unable to load or write the private handoff file", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
