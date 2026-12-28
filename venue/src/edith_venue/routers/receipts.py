from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from ..context import AppContext
from ..db import transaction
from ..deps import Principal, get_conn, get_ctx, require_operator, require_operator_or_device
from ..errors import ApiError
from ..idempotency import run_idempotent
from ..receipts import all_encounters, encounter_view, process_batch
from ..schemas import ReceiptBatchIn, ResolveIn

router = APIRouter(prefix="/v1/events/{event_id}")


@router.post("/receipts")
def submit_receipts(
    body: ReceiptBatchIn,
    principal: Principal = Depends(require_operator_or_device),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    """Reconcile a batch. Every record gets a durable result; the badge deletes only acknowledged
    ones (accepted, held or duplicate) and keeps rejected ones for staff."""
    if len(body.receipts) > ctx.settings.max_receipts_per_request:
        raise ApiError(413, "too_many_receipts", f"at most {ctx.settings.max_receipts_per_request} per request")
    with transaction(conn):
        if principal.kind == "device" and not conn.execute(
            "SELECT 1 FROM assignments WHERE event_id = ? AND assignment_id = ?"
            " AND status = 'active' AND credential_expires_at > ?",
            (principal.event_id, principal.assignment_id, ctx.now()),
        ).fetchone():
            raise ApiError(403, "forbidden", "valid device or operator credential for this event required")
        results = process_batch(conn, ctx, principal.event_id, principal, body.receipts)
    return {"results": results}


@router.get("/encounters")
def list_encounters(
    state: str | None = Query(default=None, pattern=r"^(pending|saved|held|revoked|rejected)$"),
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    views = all_encounters(conn, principal.event_id)
    return {"encounters": [v.public() for v in views if state is None or v.state == state]}


@router.post("/encounters/{encounter_id}/resolve")
def resolve_encounter(
    body: ResolveIn,
    encounter_id: str = Path(pattern=r"^[0-9a-f]{32}$"),
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    """Staff decision on a held encounter: release (treat as saved if both approved) or reject."""
    e = principal.event_id
    now = ctx.now()

    def action() -> tuple[int, dict]:
        exists = conn.execute(
            "SELECT 1 FROM encounters WHERE event_id = ? AND encounter_id = ?", (e, encounter_id)
        ).fetchone()
        if exists is None:
            raise ApiError(404, "encounter_not_found", "no such encounter")
        if encounter_view(conn, e, encounter_id).state != "held":
            raise ApiError(409, "encounter_not_held", "only held encounters can be resolved")
        conn.execute(
            "UPDATE encounters SET resolution = ?, resolved_at = ? WHERE event_id = ? AND encounter_id = ?",
            (body.decision, now, e, encounter_id),
        )
        return 200, encounter_view(conn, e, encounter_id).public()

    status, result = run_idempotent(
        conn,
        scope=e,
        operation_id=body.operation_id,
        request={"op": "resolve", "encounter_id": encounter_id, "decision": body.decision},
        now=now,
        action=action,
    )
    return JSONResponse(result, status_code=status)
