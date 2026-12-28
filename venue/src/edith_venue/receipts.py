"""Batch 11: reconcile badge receipts into encounters.

Rules
- A receipt is verified with the signer's own derived device key, so either badge (or staff at
  return) may carry it. Same receipt_id + same content is a duplicate; different content is a
  conflict. Each record gets its own durable result.
- An encounter is bound to the first pair of assignments seen. A receipt naming another pair marks
  the encounter as conflicted and holds it for staff review.
- Any verified revoke from either party wins, whatever order receipts arrive in.
- An approval signed by an assignment that is no longer active when it arrives is held for staff.
- Saved = both parties approved and nothing is held, conflicted, rejected or revoked.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any, Iterable

from pydantic import ValidationError

from .context import AppContext
from .deps import Principal
from .schemas import ReceiptIn
from .security import (
    canonical_json, compact_receipt_key, receipt_key, receipt_message, sha256_hex, unit_key, verify_mac,
)


@dataclass
class EncounterView:
    encounter_id: str
    parties: tuple[str, str]
    state: str  # pending | saved | held | revoked | rejected
    conflict: bool
    resolution: str | None
    # Fields each party approved sharing in this encounter (intersection over its approvals).
    shares: dict[str, set[str]] = field(default_factory=dict)
    held_reasons: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {
            "encounter_id": self.encounter_id,
            "parties": list(self.parties),
            "state": self.state,
            "conflict": self.conflict,
            "resolution": self.resolution,
            "held_reasons": self.held_reasons,
        }


def _reject(receipt_id: Any, reason: str) -> dict[str, Any]:
    rid = receipt_id if isinstance(receipt_id, str) and len(receipt_id) <= 64 else None
    return {"receipt_id": rid, "status": "rejected", "reason": reason}


def process_receipt(
    conn: sqlite3.Connection, ctx: AppContext, event_id: str, principal: Principal, raw: dict[str, Any]
) -> dict[str, Any]:
    """Validate, verify and store one receipt. Caller owns the transaction."""
    try:
        r = ReceiptIn.model_validate(raw)
    except ValidationError:
        return _reject(raw.get("receipt_id"), "invalid_format")
    if r.event_id != event_id:
        return _reject(r.receipt_id, "event_mismatch")
    if r.peer_assignment_id == r.assignment_id:
        return _reject(r.receipt_id, "invalid_peer")

    signer = conn.execute(
        "SELECT status, device_id, consent_version FROM assignments"
        " WHERE event_id = ? AND assignment_id = ?",
        (event_id, r.assignment_id),
    ).fetchone()
    if signer is None:
        return _reject(r.receipt_id, "unknown_assignment")
    peer = conn.execute(
        "SELECT 1 FROM assignments WHERE event_id = ? AND assignment_id = ?",
        (event_id, r.peer_assignment_id),
    ).fetchone()
    if peer is None:
        return _reject(r.receipt_id, "unknown_peer")
    if principal.kind == "device" and principal.assignment_id not in (r.assignment_id, r.peer_assignment_id):
        return _reject(r.receipt_id, "not_a_party")

    # An operator can retrieve the assignment package. Its key must never
    # substitute for a wearer's approval on an enrolled physical badge.
    if r.kind == "approve" and signer["device_id"].startswith("ed33-"):
        unit = unit_key(ctx.settings.master_secret, signer["device_id"])
        key = compact_receipt_key(unit, event_id, r.assignment_id)
    else:
        key = receipt_key(ctx.settings.master_secret, event_id, r.assignment_id, signer["device_id"])
    message = receipt_message(**r.model_dump(exclude={"mac"}))
    if not verify_mac(key, message, r.mac):
        return _reject(r.receipt_id, "bad_signature")
    if r.kind == "approve" and r.consent_version != signer["consent_version"]:
        return _reject(r.receipt_id, "consent_version_mismatch")

    content_hash = sha256_hex(canonical_json(r.model_dump()))
    existing = conn.execute(
        "SELECT content_hash, status FROM receipts WHERE event_id = ? AND receipt_id = ?",
        (event_id, r.receipt_id),
    ).fetchone()
    if existing is not None:
        if existing["content_hash"] != content_hash:
            return _reject(r.receipt_id, "receipt_id_conflict")
        return {
            "receipt_id": r.receipt_id,
            "status": "duplicate",
            "stored_status": existing["status"],
            "encounter_state": encounter_view(conn, event_id, r.encounter_id).state,
        }

    now = ctx.now()
    pair = tuple(sorted((r.assignment_id, r.peer_assignment_id)))
    enc = conn.execute(
        "SELECT party_low, party_high FROM encounters WHERE event_id = ? AND encounter_id = ?",
        (event_id, r.encounter_id),
    ).fetchone()
    if enc is None:
        conn.execute(
            "INSERT INTO encounters (event_id, encounter_id, party_low, party_high, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (event_id, r.encounter_id, pair[0], pair[1], now),
        )
    elif (enc["party_low"], enc["party_high"]) != pair:
        conn.execute(
            "UPDATE encounters SET conflict = 1 WHERE event_id = ? AND encounter_id = ?",
            (event_id, r.encounter_id),
        )
        return _reject(r.receipt_id, "encounter_party_mismatch")

    # Undo always counts. A new approval from an inactive badge needs staff review.
    status = "accepted" if r.kind == "revoke" or signer["status"] == "active" else "held"
    conn.execute(
        "INSERT INTO receipts (event_id, receipt_id, encounter_id, assignment_id, peer_assignment_id,"
        " kind, consent_version, share, mac, content_hash, status, submitted_by, received_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            event_id,
            r.receipt_id,
            r.encounter_id,
            r.assignment_id,
            r.peer_assignment_id,
            r.kind,
            r.consent_version,
            ",".join(r.share),
            r.mac,
            content_hash,
            status,
            principal.label,
            now,
        ),
    )
    return {
        "receipt_id": r.receipt_id,
        "status": status,
        "encounter_state": encounter_view(conn, event_id, r.encounter_id).state,
    }


def process_batch(
    conn: sqlite3.Connection,
    ctx: AppContext,
    event_id: str,
    principal: Principal,
    records: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    results = []
    acknowledged = []
    for raw in records:
        result = process_receipt(conn, ctx, event_id, principal, raw if isinstance(raw, dict) else {})
        results.append(result)
        if "encounter_state" in result:
            acknowledged.append((raw["encounter_id"], result))

    states = {}
    for encounter_id, result in acknowledged:
        if encounter_id not in states:
            states[encounter_id] = encounter_view(conn, event_id, encounter_id).state
        # A batch can carry both approvals and an undo. Report its committed
        # outcome consistently, even for a duplicate preceding the undo.
        result["encounter_state"] = states[encounter_id]
    return results


def _views(conn: sqlite3.Connection, event_id: str, encounter_id: str | None) -> list[EncounterView]:
    where, args = "event_id = ?", [event_id]
    if encounter_id is not None:
        where += " AND encounter_id = ?"
        args.append(encounter_id)
    encounters = conn.execute(
        f"SELECT * FROM encounters WHERE {where} ORDER BY created_at, encounter_id", args
    ).fetchall()
    receipts: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(f"SELECT * FROM receipts WHERE {where}", args):
        receipts.setdefault(row["encounter_id"], []).append(row)
    return [_derive_state(e, receipts.get(e["encounter_id"], [])) for e in encounters]


def _derive_state(enc: sqlite3.Row, rows: list[sqlite3.Row]) -> EncounterView:
    parties = (enc["party_low"], enc["party_high"])
    view = EncounterView(
        encounter_id=enc["encounter_id"],
        parties=parties,
        state="pending",
        conflict=bool(enc["conflict"]),
        resolution=enc["resolution"],
    )
    approvals: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        if row["kind"] == "revoke":
            view.state = "revoked"
        else:
            approvals.setdefault(row["assignment_id"], []).append(row)
    for party, items in approvals.items():
        sets = [set(filter(None, i["share"].split(","))) for i in items]
        view.shares[party] = set.intersection(*sets)
    if view.state == "revoked":
        return view
    if enc["resolution"] == "reject":
        view.state = "rejected"
        return view
    released = enc["resolution"] == "release"
    if view.conflict and not released:
        view.held_reasons.append("party_conflict")
    if any(i["status"] == "held" for items in approvals.values() for i in items) and not released:
        view.held_reasons.append("inactive_signer")
    if view.held_reasons:
        view.state = "held"
    elif all(p in approvals for p in parties):
        view.state = "saved"
    return view


def encounter_view(conn: sqlite3.Connection, event_id: str, encounter_id: str) -> EncounterView:
    return _views(conn, event_id, encounter_id)[0]


def all_encounters(conn: sqlite3.Connection, event_id: str) -> list[EncounterView]:
    return _views(conn, event_id, None)
