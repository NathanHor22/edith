"""Batch 11: check-in by binding one registrant to one badge, revocation, return and reassignment.

States: active -> revoked (lost badge, wrong person, cancelled ticket) -> returned, or
active -> returned. A device becomes reusable only after a verified (or explicitly forced) return.
"""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

from .context import AppContext
from .errors import ApiError
from .security import (
    SHARE_FIELDS,
    device_token,
    hash_token,
    receipt_key,
    verify_mac,
    wipe_message,
)

PACKAGE_VERSION = 1


def get_assignment(conn: sqlite3.Connection, event_id: str, assignment_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM assignments WHERE event_id = ? AND assignment_id = ?",
        (event_id, assignment_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "assignment_not_found", "no such assignment in this event")
    return row


def assign(
    conn: sqlite3.Connection, ctx: AppContext, event_id: str, registrant_id: str, device_id: str
) -> str:
    """Caller owns the transaction. Returns the new assignment_id."""
    now = ctx.now()
    registrant = conn.execute(
        "SELECT status, consent_version FROM registrants WHERE event_id = ? AND registrant_id = ?",
        (event_id, registrant_id),
    ).fetchone()
    if registrant is None:
        raise ApiError(404, "registrant_not_found", "no such registrant in this event")
    if registrant["status"] != "active":
        raise ApiError(409, "registrant_cancelled", "registration is cancelled")
    active = conn.execute(
        "SELECT assignment_id FROM assignments WHERE event_id = ? AND registrant_id = ?"
        " AND status = 'active'",
        (event_id, registrant_id),
    ).fetchone()
    if active is not None:
        raise ApiError(
            409,
            "registrant_already_assigned",
            "registrant already holds an active badge; revoke it first",
            {"assignment_id": active["assignment_id"]},
        )
    device = conn.execute(
        "SELECT current_assignment_id FROM devices WHERE device_id = ?", (device_id,)
    ).fetchone()
    if device is not None and device["current_assignment_id"] is not None:
        # Deliberately does not say which event holds it.
        raise ApiError(409, "device_busy", "device has not been returned and wiped")

    assignment_id = secrets.token_hex(16)
    token = device_token(ctx.settings.master_secret, event_id, assignment_id)
    conn.execute(
        "INSERT INTO devices (device_id, current_assignment_id) VALUES (?, ?)"
        " ON CONFLICT (device_id) DO UPDATE SET current_assignment_id = excluded.current_assignment_id",
        (device_id, assignment_id),
    )
    conn.execute(
        "INSERT INTO assignments (assignment_id, event_id, registrant_id, device_id, status,"
        " consent_version, device_token_hash, issued_at, credential_expires_at)"
        " VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)",
        (
            assignment_id,
            event_id,
            registrant_id,
            device_id,
            registrant["consent_version"],
            hash_token(token),
            now,
            now + ctx.settings.credential_ttl_seconds,
        ),
    )
    conn.execute(
        "UPDATE registrants SET checked_in_at = COALESCE(checked_in_at, ?)"
        " WHERE event_id = ? AND registrant_id = ?",
        (now, event_id, registrant_id),
    )
    return assignment_id


def build_package(conn: sqlite3.Connection, ctx: AppContext, event_id: str, assignment_id: str) -> dict[str, Any]:
    """Signed provisioning package. Rebuilt on demand so secrets are never persisted."""
    a = get_assignment(conn, event_id, assignment_id)
    if a["status"] != "active":
        raise ApiError(409, "assignment_not_active", "only active assignments can be provisioned")
    r = conn.execute(
        "SELECT name, company, role, share_email, share_phone, share_linkedin"
        " FROM registrants WHERE event_id = ? AND registrant_id = ?",
        (event_id, a["registrant_id"]),
    ).fetchone()
    master = ctx.settings.master_secret
    package = {
        "package_version": PACKAGE_VERSION,
        "event_id": event_id,
        "assignment_id": assignment_id,
        "device_id": a["device_id"],
        "issued_at": int(a["issued_at"]),
        "expires_at": int(a["credential_expires_at"]),
        "card": {"name": r["name"], "company": r["company"], "role": r["role"]},
        "consent_version": a["consent_version"],
        "share": [f for f in SHARE_FIELDS if r[f"share_{f}"]],
        "credentials": {
            "device_token": device_token(master, event_id, assignment_id),
            "receipt_key": receipt_key(master, event_id, assignment_id, a["device_id"]).hex(),
        },
    }
    return {
        "package": package,
        "signature": ctx.signer.sign(package),
        "key_id": ctx.signer.key_id,
    }


def revoke(conn: sqlite3.Connection, event_id: str, assignment_id: str, reason: str, now: float) -> dict[str, Any]:
    a = get_assignment(conn, event_id, assignment_id)
    if a["status"] != "active":
        raise ApiError(409, "assignment_not_active", f"assignment is {a['status']}")
    conn.execute(
        "UPDATE assignments SET status = 'revoked', revoked_at = ?, revoke_reason = ?"
        " WHERE assignment_id = ?",
        (now, reason, assignment_id),
    )
    # The device stays bound until it is physically returned and wiped.
    return {"assignment_id": assignment_id, "status": "revoked"}


def revoke_active_for_registrant(
    conn: sqlite3.Connection, event_id: str, registrant_id: str, reason: str, now: float
) -> int:
    rows = conn.execute(
        "SELECT assignment_id FROM assignments WHERE event_id = ? AND registrant_id = ?"
        " AND status = 'active'",
        (event_id, registrant_id),
    ).fetchall()
    for row in rows:
        revoke(conn, event_id, row["assignment_id"], reason, now)
    return len(rows)


def return_device(
    conn: sqlite3.Connection,
    ctx: AppContext,
    event_id: str,
    assignment_id: str,
    *,
    operation_id: str,
    journal_receipt_ids: list[str],
    wipe_proof: str | None,
    force_reason: str | None,
) -> dict[str, Any]:
    """Caller owns the transaction. Receipts in the return body must be stored beforehand."""
    a = get_assignment(conn, event_id, assignment_id)
    if a["status"] == "returned":
        raise ApiError(409, "already_returned", "assignment was already returned")

    # The journal may also hold peer receipts the badge carried, so check the whole event.
    wanted = sorted(set(journal_receipt_ids))
    stored: set[str] = set()
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        stored.update(
            row["receipt_id"]
            for row in conn.execute(
                f"SELECT receipt_id FROM receipts WHERE event_id = ? AND receipt_id IN"
                f" ({','.join('?' * len(chunk))})",
                (event_id, *chunk),
            )
        )
    missing = [rid for rid in wanted if rid not in stored]
    key = receipt_key(ctx.settings.master_secret, event_id, assignment_id, a["device_id"])
    wipe_ok = wipe_proof is not None and verify_mac(
        key, wipe_message(event_id, assignment_id, a["device_id"], operation_id), wipe_proof
    )
    if force_reason is None:
        if missing:
            raise ApiError(
                409,
                "unaccounted_receipts",
                "device journal holds receipts the venue has not stored",
                {"missing": missing},
            )
        if not wipe_ok:
            raise ApiError(422, "wipe_not_verified", "wipe proof is missing or invalid")

    now = ctx.now()
    conn.execute(
        "UPDATE assignments SET status = 'returned', returned_at = ?, return_forced_reason = ?"
        " WHERE assignment_id = ?",
        (now, force_reason, assignment_id),
    )
    conn.execute(
        "UPDATE devices SET current_assignment_id = NULL WHERE device_id = ? AND current_assignment_id = ?",
        (a["device_id"], assignment_id),
    )
    return {
        "assignment_id": assignment_id,
        "status": "returned",
        "previous_status": a["status"],
        "device_id": a["device_id"],
        "forced": force_reason is not None,
        "wipe_verified": wipe_ok,
        "unaccounted_receipt_ids": missing,
    }
