from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from pydantic import Field

from ..context import AppContext
from ..db import transaction
from ..deps import EVENT_ID_PATTERN, Principal, get_conn, get_ctx, require_admin, require_operator
from ..errors import ApiError
from ..idempotency import run_idempotent
from ..roster import import_roster, list_registrants, parse_roster, set_sharing
from ..schemas import CreateEventIn, ImportRosterIn, OperationId, RegistrantId, ShareField, Strict
from ..security import hash_token, new_operator_token

router = APIRouter(prefix="/v1")


@router.get("/health")
def health(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    return {"status": "ok", "schema_version": version}


@router.get("/trust-anchor")
def trust_anchor(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Public key badges pin at provisioning to verify signed packages."""
    return {"algorithm": "ed25519", "key_id": ctx.signer.key_id, "public_key": ctx.signer.public_key_hex}


@router.post("/events", status_code=201, dependencies=[Depends(require_admin)])
def create_event(
    body: CreateEventIn, conn: sqlite3.Connection = Depends(get_conn), ctx: AppContext = Depends(get_ctx)
) -> dict:
    """Create an isolated event. The operator token is returned once and stored only as a hash."""
    token = new_operator_token()
    with transaction(conn):
        if conn.execute("SELECT 1 FROM events WHERE event_id = ?", (body.event_id,)).fetchone():
            raise ApiError(409, "event_exists", "event already exists; rotate its token instead")
        conn.execute(
            "INSERT INTO events (event_id, name, operator_token_hash, created_at) VALUES (?, ?, ?, ?)",
            (body.event_id, body.name, hash_token(token), ctx.now()),
        )
    return {"event_id": body.event_id, "name": body.name, "operator_token": token}


@router.post("/events/{event_id}/operator-token", dependencies=[Depends(require_admin)])
def rotate_operator_token(
    event_id: str = Path(pattern=EVENT_ID_PATTERN), conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    token = new_operator_token()
    with transaction(conn):
        cur = conn.execute(
            "UPDATE events SET operator_token_hash = ? WHERE event_id = ?", (hash_token(token), event_id)
        )
        if cur.rowcount == 0:
            raise ApiError(404, "event_not_found", "no such event")
    return {"event_id": event_id, "operator_token": token}


@router.get("/events/{event_id}")
def get_event(
    principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    e = principal.event_id
    event = conn.execute("SELECT event_id, name, status, current_version FROM events WHERE event_id = ?", (e,)).fetchone()
    counts = {
        row["status"]: row["n"]
        for row in conn.execute(
            "SELECT status, COUNT(*) AS n FROM assignments WHERE event_id = ? GROUP BY status", (e,)
        )
    }
    registrants = conn.execute("SELECT COUNT(*) FROM registrants WHERE event_id = ?", (e,)).fetchone()[0]
    return {**dict(event), "registrants": registrants, "assignments": counts}


@router.post("/events/{event_id}/roster/import")
def import_csv(
    body: ImportRosterIn,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    if len(body.csv.encode()) > ctx.settings.max_csv_bytes:
        raise ApiError(413, "csv_too_large", f"CSV larger than {ctx.settings.max_csv_bytes} bytes")
    rows = parse_roster(body.csv, max_rows=ctx.settings.max_csv_rows)
    now = ctx.now()
    status, result = run_idempotent(
        conn,
        scope=principal.event_id,
        operation_id=body.operation_id,
        request={"op": "roster_import", "csv": body.csv},
        now=now,
        action=lambda: (200, import_roster(conn, principal.event_id, rows, now)),
    )
    return JSONResponse(result, status_code=status)


@router.get("/events/{event_id}/registrants")
def registrants(
    principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    return {"registrants": list_registrants(conn, principal.event_id)}


class SharingIn(Strict):
    operation_id: OperationId
    consent_version: Annotated[int, Field(ge=1)]
    networking_opt_in: bool
    share: Annotated[set[ShareField], Field(max_length=3)]


@router.post("/events/{event_id}/registrants/{registrant_id}/sharing")
def update_sharing(
    registrant_id: RegistrantId,
    body: SharingIn,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    """Record the guest's choices independently of CSV reimport or badge assignment."""
    event_id, now, share = principal.event_id, ctx.now(), sorted(body.share)
    status, result = run_idempotent(
        conn,
        scope=event_id,
        operation_id=body.operation_id,
        request={"op": "set_sharing", "registrant_id": registrant_id,
                 **body.model_dump(exclude={"share", "operation_id"}), "share": share},
        now=now,
        action=lambda: (200, set_sharing(
            conn, event_id, registrant_id, body.consent_version, body.networking_opt_in, share, now,
        )),
    )
    return JSONResponse(result, status_code=status)
