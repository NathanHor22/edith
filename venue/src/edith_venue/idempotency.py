"""Operation IDs: replaying the same request returns the stored result; changed content is a conflict."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .db import transaction
from .errors import ApiError
from .security import canonical_json, sha256_hex

Result = tuple[int, dict[str, Any]]


def run_idempotent(
    conn: sqlite3.Connection,
    *,
    scope: str,
    operation_id: str,
    request: dict[str, Any],
    now: float,
    action: Callable[[], Result],
) -> Result:
    """Run `action` once per (scope, operation_id) inside one write transaction.

    Failures (ApiError) roll back and are not stored, so a client may retry the same ID after
    the blocking condition is fixed. Stored responses must not contain secrets.
    """
    request_hash = sha256_hex(canonical_json(request))
    with transaction(conn):
        row = conn.execute(
            "SELECT request_hash, status_code, response_json FROM operations"
            " WHERE scope = ? AND operation_id = ?",
            (scope, operation_id),
        ).fetchone()
        if row is not None:
            if row["request_hash"] != request_hash:
                raise ApiError(
                    409, "operation_conflict", "operation_id was already used with different content"
                )
            return row["status_code"], json.loads(row["response_json"])
        status, body = action()
        conn.execute(
            "INSERT INTO operations (scope, operation_id, request_hash, status_code,"
            " response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (scope, operation_id, request_hash, status, json.dumps(body), now),
        )
        return status, body
