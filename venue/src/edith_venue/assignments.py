"""Batch 11: check-in by binding one registrant to one badge, revocation, return and reassignment.

States: active -> revoked (lost badge, wrong person, cancelled ticket) -> returned, or
active -> returned. A device becomes reusable only after a verified (or explicitly forced) return.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from typing import Any

from .context import AppContext
from .errors import ApiError
from .schemas import BadgeChallenge, BadgeProof, LinkTrial
from .security import (
    SHARE_FIELDS,
    device_token,
    hash_token,
    mac_hex,
    receipt_key,
    sha256_hex,
    unit_key,
    verify_mac,
    wipe_message,
)

PACKAGE_VERSION = 1


def verify_badge(conn: sqlite3.Connection, ctx: AppContext, event_id: str, assignment_id: str,
                 request: BadgeProof) -> tuple[sqlite3.Row, bytes]:
    """Verify the actual board before authorizing this one display or wipe transaction."""
    a = get_assignment(conn, event_id, assignment_id)
    device = a["device_id"]
    if not re.fullmatch(r"ed33-[0-9a-f]{24}", device):
        raise ApiError(409, "not_enrolled", "use an enrolled compact badge")
    key = unit_key(ctx.settings.master_secret, device)
    proof = "\n".join(("edith-id-v1", device, assignment_id, request.challenge, request.nonce, request.state))
    if not verify_mac(key, proof.encode(), request.proof):
        raise ApiError(403, "wrong_badge", "connected badge could not be verified")
    return a, key


def link_trial(conn: sqlite3.Connection, ctx: AppContext, event_id: str, request: LinkTrial) -> dict[str, str]:
    """One supervised radio trial. No long-term key or guest data goes on the air."""
    if request.central.assignment_id == request.peripheral.assignment_id:
        raise ApiError(409, "same_badge", "two distinct badges required")
    if request.save and not request.meeting:
        raise ApiError(422, "meeting_required", "saving requires a meeting")
    # Public advertising alias, single-use SC passkey, then three independent
    # 16-byte confirmations for the encrypted write / read / write exchange.
    ticket = secrets.token_hex(8) + f"{secrets.randbelow(1_000_000):06d}" + secrets.token_hex(48)
    result = {"ticket": ticket}
    purpose = "edith-save-v1" if request.save else "edith-meet-v1" if request.meeting else "edith-link-v1"
    for role, peer in (("C", request.central), ("P", request.peripheral)):
        a, key = verify_badge(conn, ctx, event_id, peer.assignment_id, peer)
        if (peer.state != "bound" or a["status"] != "active" or a["return_operation"]
                or a["credential_expires_at"] - ctx.now() < (155 if request.meeting else 90)):
            raise ApiError(409, "link_unavailable", "both badges must have live assignments")
        message = "\n".join((purpose, peer.nonce, peer.assignment_id, role, ticket))
        if request.save:
            other = request.peripheral if role == "C" else request.central
            r = conn.execute(
                "SELECT consent_version, share_email, share_phone, share_linkedin FROM registrants"
                " WHERE event_id = ? AND registrant_id = ? AND status = 'active' AND networking_opt_in = 1",
                (event_id, a["registrant_id"]),
            ).fetchone()
            if not r or r["consent_version"] != a["consent_version"] or not 1 <= r["consent_version"] <= 0xffffffff:
                raise ApiError(409, "consent_changed", "check the attendee's active consent")
            mask = sum(1 << i for i, field in enumerate(SHARE_FIELDS) if r[f"share_{field}"])
            context = f"{other.assignment_id}{r['consent_version']:08x}{mask}"
            result[role + "_context"] = context
            message += "\n" + context
        result[role] = mac_hex(key, message.encode())
    return result


def authorize_badge(conn: sqlite3.Connection, ctx: AppContext, event_id: str, assignment_id: str,
                    request: BadgeChallenge) -> dict[str, Any]:
    a, key = verify_badge(conn, ctx, event_id, assignment_id, request)
    device = a["device_id"]
    if request.action == "inspect":
        return {"device_id": device, "state": request.state, "status": a["status"]}
    if a["status"] == "returned":
        raise ApiError(409, "already_returned", "assignment was already returned")
    if request.action == "read":
        if request.index is None:
            raise ApiError(422, "missing_index", "specify a receipt index")
        message = "\n".join(("edith-read-v1", request.nonce, event_id, assignment_id, f"{request.index:02d}"))
        return {"grant": mac_hex(key, message.encode())}
    if request.action == "wipe":
        # The unit recomputes this exact inventory before accepting the wipe.
        # A grant for an empty or truncated queue cannot erase a pending row.
        ids = request.inventory
        if ids:
            stored = conn.execute(
                "SELECT count(*) FROM receipts WHERE event_id = ? AND assignment_id = ?"
                " AND kind = 'approve' AND receipt_id IN (" + ",".join("?" for _ in ids) + ")",
                (event_id, assignment_id, *ids),
            ).fetchone()[0]
            if stored != len(ids):
                raise ApiError(409, "unaccounted_receipts", "sync the badge before returning it")
        operation = "return-" + secrets.token_hex(16)
        conn.execute("UPDATE assignments SET return_operation = ?, return_deadline = ? WHERE assignment_id = ?",
                     (operation, ctx.now() + 60, assignment_id))
        message = "\n".join(("edith-clear-v1", request.nonce, event_id, assignment_id, operation))
        if ids:
            message += "\n" + sha256_hex("".join(ids))
        return {"grant": mac_hex(key, message.encode()), "operation_id": operation}
    # Reserve the entire board challenge lifetime so a delayed request cannot extend the lease.
    seconds = min(86400, int(a["credential_expires_at"] - ctx.now()) - 10)
    if (a["status"] != "active" or a["return_operation"] or seconds < 12 or
            request.state not in ("empty", "expired") or not request.pixels_sha256):
        raise ApiError(409, "cannot_issue", "check badge state, assignment and expiry")
    message = "\n".join(("edith-show-v1", request.nonce, assignment_id, str(seconds), request.pixels_sha256))
    return {"seconds": seconds, "grant": mac_hex(key, message.encode())}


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
    if device_id.startswith("ed33-") and not re.fullmatch(r"ed33-[0-9a-f]{24}", device_id):
        raise ApiError(422, "bad_hardware_id", "expected the enrolled unit ID")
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
    physical = a["device_id"].startswith("ed33-")
    key = (unit_key(ctx.settings.master_secret, a["device_id"]) if physical else
           receipt_key(ctx.settings.master_secret, event_id, assignment_id, a["device_id"]))
    wipe_ok = wipe_proof is not None and verify_mac(
        key, wipe_message(event_id, assignment_id, a["device_id"], operation_id), wipe_proof
    )
    if physical and force_reason is not None:
        raise ApiError(409, "physical_return_required", "enrolled badges require a verified return")
    if physical and (operation_id != a["return_operation"] or ctx.now() >= a["return_deadline"]):
        raise ApiError(422, "stale_wipe", "request a fresh return at the desk")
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
        "UPDATE assignments SET status = 'returned', returned_at = ?, return_forced_reason = ?,"
        " return_operation = NULL, return_deadline = NULL"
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
