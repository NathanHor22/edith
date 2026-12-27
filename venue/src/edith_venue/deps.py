"""Shared FastAPI dependencies. Later routers (Q&A, sync) should reuse these for auth and DB access."""

from __future__ import annotations

import hmac
import sqlite3
from dataclasses import dataclass
from typing import Iterator, Literal

from fastapi import Depends, Header, Path, Request

from .context import AppContext
from .errors import ApiError
from .security import hash_token

EVENT_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{2,63}$"


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_conn(ctx: AppContext = Depends(get_ctx)) -> Iterator[sqlite3.Connection]:
    conn = ctx.connect()
    try:
        yield conn
    finally:
        conn.close()


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "unauthenticated", "Bearer token required")
    token = authorization[len("Bearer ") :].strip()
    if not token or len(token) > 512:
        raise ApiError(401, "unauthenticated", "Bearer token required")
    return token


@dataclass(frozen=True)
class Principal:
    kind: Literal["operator", "device"]
    event_id: str
    assignment_id: str | None = None

    @property
    def label(self) -> str:
        return "operator" if self.kind == "operator" else f"device:{self.assignment_id}"


def require_admin(
    authorization: str | None = Header(default=None),
    ctx: AppContext = Depends(get_ctx),
) -> None:
    token = _bearer(authorization)
    if not hmac.compare_digest(hash_token(token), hash_token(ctx.settings.admin_token)):
        raise ApiError(403, "forbidden", "admin token required")


def _operator(conn: sqlite3.Connection, event_id: str, token: str) -> Principal | None:
    row = conn.execute(
        "SELECT event_id FROM events WHERE operator_token_hash = ?", (hash_token(token),)
    ).fetchone()
    if row is not None and row["event_id"] == event_id:
        return Principal("operator", event_id)
    return None


def require_operator(
    event_id: str = Path(pattern=EVENT_ID_PATTERN),
    authorization: str | None = Header(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> Principal:
    """Operator token for exactly this event. Unknown events and foreign tokens look the same."""
    principal = _operator(conn, event_id, _bearer(authorization))
    if principal is None:
        raise ApiError(403, "forbidden", "operator token for this event required")
    return principal


def require_operator_or_device(
    event_id: str = Path(pattern=EVENT_ID_PATTERN),
    authorization: str | None = Header(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> Principal:
    token = _bearer(authorization)
    principal = _operator(conn, event_id, token)
    if principal is not None:
        return principal
    row = conn.execute(
        "SELECT assignment_id, event_id, status, credential_expires_at FROM assignments"
        " WHERE device_token_hash = ?",
        (hash_token(token),),
    ).fetchone()
    if (
        row is None
        or row["event_id"] != event_id
        or row["status"] != "active"
        or row["credential_expires_at"] <= ctx.now()
    ):
        raise ApiError(403, "forbidden", "valid device or operator credential for this event required")
    return Principal("device", event_id, row["assignment_id"])
