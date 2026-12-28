"""Batch 14: preview, finalise and the operator export.

Export JSON (shared with the cloud handoff):
  {event_id, version, recipients: [{assignment_id, delivery_email,
                                    contacts: [{name, company?, email?, phone?, linkedin?}]}]}

A contact field is included only when the peer approved it in the encounter receipt AND currently
permits it AND has a value. Both people must be active registrants who still opt in to
networking. Recipients are people (registrants), keyed by their most recent assignment_id; anyone
with no contacts is omitted.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .errors import ApiError
from .receipts import all_encounters
from .security import SHARE_FIELDS, canonical_json, sha256_hex

_VALUE_COLUMN = {"email": "contact_email", "phone": "phone", "linkedin": "linkedin"}


def compute_export(conn: sqlite3.Connection, event_id: str, version: int, *,
                   encounter_ids: set[str] | None = None) -> dict[str, Any]:
    registrants = {
        r["registrant_id"]: r
        for r in conn.execute("SELECT * FROM registrants WHERE event_id = ?", (event_id,))
    }
    owner: dict[str, str] = {}  # assignment_id -> registrant_id
    consent: dict[str, int] = {}  # assignment_id -> permission revision at issue
    latest: dict[str, str] = {}  # registrant_id -> newest assignment_id
    for a in conn.execute(
        "SELECT assignment_id, registrant_id, consent_version FROM assignments WHERE event_id = ?"
        " ORDER BY issued_at, rowid",
        (event_id,),
    ):
        owner[a["assignment_id"]] = a["registrant_id"]
        consent[a["assignment_id"]] = a["consent_version"]
        latest[a["registrant_id"]] = a["assignment_id"]

    contacts: dict[str, dict[str, dict[str, str]]] = {}  # recipient -> peer -> contact
    for enc in all_encounters(conn, event_id):
        if enc.state != "saved" or (encounter_ids is not None and enc.encounter_id not in encounter_ids):
            continue
        a, b = enc.parties
        for me, them in ((a, b), (b, a)):
            rid, pid = owner[me], owner[them]
            recipient, peer = registrants[rid], registrants[pid]
            if rid == pid or not (_eligible(recipient) and _eligible(peer)):
                continue
            contact = contacts.setdefault(rid, {}).setdefault(pid, {"name": peer["name"]})
            if peer["company"]:
                contact["company"] = peer["company"]
            for f in SHARE_FIELDS:
                value = peer[_VALUE_COLUMN[f]]
                if (f in enc.shares.get(them, set()) and peer[f"share_{f}"] and value
                        and consent[them] >= peer[f"{f}_consent_version"]):
                    contact[f] = value

    recipients = []
    for rid in sorted(contacts, key=lambda r: latest[r]):
        people = sorted(contacts[rid].items(), key=lambda kv: (kv[1]["name"].lower(), kv[0]))
        recipients.append(
            {
                "assignment_id": latest[rid],
                "delivery_email": registrants[rid]["delivery_email"],
                "contacts": [c for _, c in people],
            }
        )
    return {"event_id": event_id, "version": version, "recipients": recipients}


def _eligible(r: sqlite3.Row) -> bool:
    return r["status"] == "active" and bool(r["networking_opt_in"])


def blocking_issues(conn: sqlite3.Connection, event_id: str) -> dict[str, Any]:
    held = [e.encounter_id for e in all_encounters(conn, event_id) if e.state == "held"]
    unreturned = conn.execute(
        "SELECT COUNT(*) FROM assignments WHERE event_id = ? AND status = 'active'", (event_id,)
    ).fetchone()[0]
    lost = conn.execute(
        "SELECT COUNT(*) FROM assignments WHERE event_id = ? AND status = 'revoked'", (event_id,)
    ).fetchone()[0]
    return {"held_encounters": held, "unreturned_devices": unreturned, "revoked_not_returned": lost}


def finalise(
    conn: sqlite3.Connection, event_id: str, *, allow_unreturned: bool, now: float
) -> dict[str, Any]:
    """Freeze a new export version and enqueue one delivery job per recipient. Caller owns the tx."""
    issues = blocking_issues(conn, event_id)
    if issues["held_encounters"]:
        raise ApiError(409, "held_encounters", "resolve held encounters before finalising", issues)
    if issues["unreturned_devices"] and not allow_unreturned:
        raise ApiError(
            409, "unreturned_devices", "badges still active; return them or set allow_unreturned", issues
        )
    version = conn.execute(
        "SELECT current_version FROM events WHERE event_id = ?", (event_id,)
    ).fetchone()[0] + 1
    export = compute_export(conn, event_id, version)
    body = canonical_json(export)
    conn.execute(
        "INSERT INTO exports (event_id, version, export_json, content_hash, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (event_id, version, body.decode(), sha256_hex(body), now),
    )
    for recipient in export["recipients"]:
        conn.execute(
            "INSERT INTO delivery_jobs (delivery_key, event_id, version, assignment_id, status,"
            " next_attempt_at) VALUES (?, ?, ?, ?, 'pending', ?)",
            (delivery_key(event_id, recipient["assignment_id"], version), event_id, version,
             recipient["assignment_id"], now),
        )
    conn.execute(
        "INSERT INTO cloud_exports (event_id, version, status, next_attempt_at) VALUES (?, ?, 'pending', ?)",
        (event_id, version, now),
    )
    conn.execute(
        "UPDATE events SET current_version = ?, status = 'finalised' WHERE event_id = ?",
        (version, event_id),
    )
    return {
        "event_id": event_id,
        "version": version,
        "recipients": len(export["recipients"]),
        "contacts": sum(len(r["contacts"]) for r in export["recipients"]),
        "content_hash": sha256_hex(body),
        "warnings": {k: v for k, v in issues.items() if k != "held_encounters" and v},
    }


def delivery_key(event_id: str, assignment_id: str, version: int) -> str:
    return f"{event_id}:{assignment_id}:v{version}"


def load_export(conn: sqlite3.Connection, event_id: str, version: int | None) -> dict[str, Any]:
    if version is None:
        row = conn.execute(
            "SELECT export_json FROM exports WHERE event_id = ? ORDER BY version DESC LIMIT 1",
            (event_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT export_json FROM exports WHERE event_id = ? AND version = ?", (event_id, version)
        ).fetchone()
    if row is None:
        raise ApiError(404, "export_not_found", "no finalised export for that version")
    return json.loads(row["export_json"])
