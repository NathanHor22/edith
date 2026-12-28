"""Batch 13: CSV roster import keyed by (event, external guest ID).

Import is all-or-nothing: any invalid row rejects the file with per-row errors. Rows absent from a
later file are left untouched (a refund must be expressed as status=cancelled, never by omission).
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from . import assignments
from .errors import ApiError

REQUIRED = ("external_id", "name", "delivery_email")
OPTIONAL = (
    "company",
    "role",
    "contact_email",
    "phone",
    "linkedin",
    "share_email",
    "share_phone",
    "share_linkedin",
    "networking_opt_in",
    "status",
    "industry",
    "current_work",
    "needs",
    "offers",
    "event_goal",
)
PROFILE_FIELDS = ("industry", "current_work", "needs", "offers", "event_goal")
# Changing any of these bumps the registrant's consent_version.
CONSENT_FIELDS = (
    "contact_email",
    "phone",
    "linkedin",
    "share_email",
    "share_phone",
    "share_linkedin",
    "networking_opt_in",
)

_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_EMAIL = re.compile(r"^[^@\s,;<>\"]{1,64}@[^@\s,;<>\"]+\.[^@\s,;<>\"]+$")
_PHONE = re.compile(r"^\+?[0-9 ()-]{6,24}$")
_LINKEDIN = re.compile(r"^https://(www\.)?linkedin\.com/[A-Za-z0-9/_%.-]{1,180}$")
_TRUE = {"1", "true", "yes", "y"}
_FALSE = {"", "0", "false", "no", "n"}


@dataclass
class Row:
    registrant_id: str
    name: str
    delivery_email: str
    company: str = ""
    role: str = ""
    contact_email: str = ""
    phone: str = ""
    linkedin: str = ""
    share_email: int = 0
    share_phone: int = 0
    share_linkedin: int = 0
    networking_opt_in: int = 1
    status: str = "active"
    profile: dict[str, str] = field(default_factory=dict)


def parse_roster(text: str, *, max_rows: int) -> list[Row]:
    text = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing = [h for h in REQUIRED if h not in headers]
    unknown = [h for h in headers if h not in REQUIRED and h not in OPTIONAL]
    if missing or unknown or len(set(headers)) != len(headers):
        raise ApiError(
            422,
            "invalid_csv_header",
            "CSV header is invalid",
            {"missing": missing, "unknown": unknown, "duplicate": len(set(headers)) != len(headers)},
        )
    reader.fieldnames = headers

    rows: list[Row] = []
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line, raw in enumerate(reader, start=2):
        if len(rows) + len(errors) >= max_rows:
            raise ApiError(413, "too_many_rows", f"at most {max_rows} rows per import")
        if None in raw:
            errors.append({"line": line, "errors": ["too many columns"]})
            continue
        values = {k: (v or "").strip() for k, v in raw.items()}
        row_errors: list[str] = []
        row = _parse_row(values, row_errors)
        if row is not None and row.registrant_id in seen:
            row_errors.append("duplicate external_id in file")
        if row_errors:
            errors.append({"line": line, "errors": row_errors})
        elif row is not None:
            seen.add(row.registrant_id)
            rows.append(row)
    if errors:
        raise ApiError(422, "invalid_csv_rows", "CSV contains invalid rows", errors[:100])
    if not rows:
        raise ApiError(422, "empty_csv", "CSV has no rows")
    return rows


def _parse_row(v: dict[str, str], errors: list[str]) -> Row | None:
    def text(name: str, limit: int, required: bool = False) -> str:
        value = v.get(name, "")
        if required and not value:
            errors.append(f"{name} is required")
        if len(value) > limit:
            errors.append(f"{name} longer than {limit}")
        return value

    def flag(name: str, default: int) -> int:
        value = v.get(name, "").lower()
        if name not in v or (value == "" and default == 1):
            return default
        if value in _TRUE:
            return 1
        if value in _FALSE:
            return 0
        errors.append(f"{name} must be true/false")
        return default

    rid = text("external_id", 64, required=True)
    if rid and not _ID.match(rid):
        errors.append("external_id may contain only letters, digits, '.', '_' and '-'")
    row = Row(
        registrant_id=rid,
        name=text("name", 120, required=True),
        delivery_email=text("delivery_email", 254, required=True),
        company=text("company", 120),
        role=text("role", 120),
        contact_email=text("contact_email", 254),
        phone=text("phone", 24),
        linkedin=text("linkedin", 200),
        share_email=flag("share_email", 0),
        share_phone=flag("share_phone", 0),
        share_linkedin=flag("share_linkedin", 0),
        networking_opt_in=flag("networking_opt_in", 1),
        status=(v.get("status") or "active").lower(),
        profile={k: text(k, 1000) for k in PROFILE_FIELDS if v.get(k)},
    )
    for name in ("delivery_email", "contact_email"):
        value = getattr(row, name)
        if value and not _EMAIL.match(value):
            errors.append(f"{name} is not a valid address")
    if row.phone and not _PHONE.match(row.phone):
        errors.append("phone is not valid")
    if row.linkedin and not _LINKEDIN.match(row.linkedin):
        errors.append("linkedin must be an https://linkedin.com/ URL")
    for share, value in (
        ("share_email", row.contact_email),
        ("share_phone", row.phone),
        ("share_linkedin", row.linkedin),
    ):
        if getattr(row, share) and not value:
            errors.append(f"{share} is set but the value is empty")
    if row.status not in ("active", "cancelled"):
        errors.append("status must be active or cancelled")
    return row


def import_roster(conn: sqlite3.Connection, event_id: str, rows: list[Row], now: float) -> dict[str, Any]:
    """Upsert rows. Caller owns the transaction."""
    summary = {"created": 0, "updated": 0, "unchanged": 0, "consent_changed": 0, "revoked_assignments": 0}
    for row in rows:
        existing = conn.execute(
            "SELECT * FROM registrants WHERE event_id = ? AND registrant_id = ?",
            (event_id, row.registrant_id),
        ).fetchone()
        values = {
            "name": row.name,
            "company": row.company,
            "role": row.role,
            "delivery_email": row.delivery_email,
            "contact_email": row.contact_email,
            "phone": row.phone,
            "linkedin": row.linkedin,
            "share_email": row.share_email,
            "share_phone": row.share_phone,
            "share_linkedin": row.share_linkedin,
            "networking_opt_in": row.networking_opt_in,
            "status": row.status,
            "profile_json": json.dumps(row.profile, sort_keys=True),
        }
        if existing is None:
            conn.execute(
                "INSERT INTO registrants (event_id, registrant_id, consent_version, updated_at, "
                + ", ".join(values)
                + ") VALUES (?, ?, 1, ?, "
                + ", ".join("?" for _ in values)
                + ")",
                (event_id, row.registrant_id, now, *values.values()),
            )
            summary["created"] += 1
            continue
        if all(existing[k] == v for k, v in values.items()):
            summary["unchanged"] += 1
            continue
        consent_version = existing["consent_version"]
        if any(existing[k] != values[k] for k in CONSENT_FIELDS):
            consent_version += 1
            summary["consent_changed"] += 1
        conn.execute(
            "UPDATE registrants SET "
            + ", ".join(f"{k} = ?" for k in values)
            + ", consent_version = ?, updated_at = ? WHERE event_id = ? AND registrant_id = ?",
            (*values.values(), consent_version, now, event_id, row.registrant_id),
        )
        summary["updated"] += 1
        if row.status == "cancelled" and existing["status"] != "cancelled":
            summary["revoked_assignments"] += assignments.revoke_active_for_registrant(
                conn, event_id, row.registrant_id, "registration_cancelled", now
            )
    return summary


def list_registrants(conn: sqlite3.Connection, event_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT r.registrant_id, r.name, r.status, r.consent_version, r.checked_in_at,"
        " r.networking_opt_in, r.share_email, r.share_phone, r.share_linkedin,"
        " r.contact_email <> '' AS has_email, r.phone <> '' AS has_phone,"
        " r.linkedin <> '' AS has_linkedin,"
        " (SELECT a.assignment_id FROM assignments a WHERE a.event_id = r.event_id"
        "   AND a.registrant_id = r.registrant_id AND a.status = 'active') AS active_assignment_id"
        " FROM registrants r WHERE r.event_id = ? ORDER BY r.registrant_id",
        (event_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def set_sharing(
    conn: sqlite3.Connection, event_id: str, registrant_id: str, expected_version: int,
    networking_opt_in: bool, share: list[str], now: float,
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM registrants WHERE event_id = ? AND registrant_id = ?",
        (event_id, registrant_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "registrant_not_found", "no such registrant in this event")
    if row["status"] != "active":
        raise ApiError(409, "registrant_cancelled", "registration is cancelled")
    if row["consent_version"] != expected_version:
        raise ApiError(409, "consent_changed", "reload the guest before changing their permissions")
    values = {"email": "contact_email", "phone": "phone", "linkedin": "linkedin"}
    if share and not networking_opt_in:
        raise ApiError(422, "networking_disabled", "enable networking to share contact fields")
    missing = [field for field in share if not row[values[field]]]
    if missing:
        raise ApiError(422, "contact_field_missing", "guest has no value for a selected field", missing)

    flags = {f"share_{field}": field in share for field in values}
    flags["networking_opt_in"] = networking_opt_in
    version = expected_version
    if any(row[key] != value for key, value in flags.items()):
        version += 1
        conn.execute(
            "UPDATE registrants SET networking_opt_in = ?, share_email = ?, share_phone = ?,"
            " share_linkedin = ?, consent_version = ?, updated_at = ?"
            " WHERE event_id = ? AND registrant_id = ?",
            (networking_opt_in, flags["share_email"], flags["share_phone"], flags["share_linkedin"],
             version, now, event_id, registrant_id),
        )
    return {"registrant_id": registrant_id, "consent_version": version, **flags}
