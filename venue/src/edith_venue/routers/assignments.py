from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from .. import assignments as svc
from ..context import AppContext
from ..db import transaction
from ..deps import Principal, get_conn, get_ctx, require_operator
from ..errors import ApiError
from ..idempotency import run_idempotent
from ..receipts import process_batch
from ..recommendations import ShortlistRequest, authorize_shortlist
from ..schemas import AssignIn, BadgeChallenge, LinkTrial, ReturnIn, RevokeIn

router = APIRouter(prefix="/v1/events/{event_id}")

AssignmentId = Path(pattern=r"^[0-9a-f]{32}$")


@router.post("/assignments", status_code=201)
def create_assignment(
    body: AssignIn,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    """Check in: bind one registrant to one badge and return its signed package.

    The stored idempotent result holds only the assignment_id; the package (with credentials) is
    rebuilt from derived keys, so a retry returns the same credentials without persisting them.
    """
    e = principal.event_id
    status, result = run_idempotent(
        conn,
        scope=e,
        operation_id=body.operation_id,
        request={"op": "assign", "registrant_id": body.registrant_id, "device_id": body.device_id},
        now=ctx.now(),
        action=lambda: (201, {"assignment_id": svc.assign(conn, ctx, e, body.registrant_id, body.device_id)}),
    )
    a = svc.get_assignment(conn, e, result["assignment_id"])
    if a["status"] != "active":
        return JSONResponse({"assignment_id": a["assignment_id"], "status": a["status"]}, status_code=200)
    return JSONResponse(svc.build_package(conn, ctx, e, a["assignment_id"]), status_code=status)


@router.get("/assignments/{assignment_id}/package")
def get_package(
    assignment_id: str = AssignmentId,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    """Re-provision an active badge (for example after a failed transfer)."""
    return svc.build_package(conn, ctx, principal.event_id, assignment_id)


@router.post("/assignments/{assignment_id}/badge")
def authorize_badge(
    body: BadgeChallenge,
    assignment_id: str = AssignmentId,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    with transaction(conn):
        result = svc.authorize_badge(conn, ctx, principal.event_id, assignment_id, body)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/link-trials")
def authorize_link(
    body: LinkTrial,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    with transaction(conn):
        result = svc.link_trial(conn, ctx, principal.event_id, body)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/assignments/{assignment_id}/shortlist")
def authorize_badge_shortlist(
    body: ShortlistRequest,
    assignment_id: str = AssignmentId,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    with transaction(conn):
        result = authorize_shortlist(conn, ctx, principal.event_id, assignment_id, body)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get("/assignments")
def list_assignments(
    principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)
) -> dict:
    rows = conn.execute(
        "SELECT assignment_id, registrant_id, device_id, status, consent_version, issued_at,"
        " revoked_at, revoke_reason, returned_at, return_forced_reason FROM assignments"
        " WHERE event_id = ? ORDER BY issued_at, rowid",
        (principal.event_id,),
    ).fetchall()
    return {"assignments": [dict(r) for r in rows]}


@router.post("/assignments/{assignment_id}/revoke")
def revoke_assignment(
    body: RevokeIn,
    assignment_id: str = AssignmentId,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    now = ctx.now()
    status, result = run_idempotent(
        conn,
        scope=principal.event_id,
        operation_id=body.operation_id,
        request={"op": "revoke", "assignment_id": assignment_id, "reason": body.reason},
        now=now,
        action=lambda: (200, svc.revoke(conn, principal.event_id, assignment_id, body.reason, now)),
    )
    return JSONResponse(result, status_code=status)


@router.post("/assignments/{assignment_id}/return")
def return_assignment(
    body: ReturnIn,
    assignment_id: str = AssignmentId,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    """Staff return: upload the badge journal, account for every receipt, verify the wipe."""
    e = principal.event_id
    svc.get_assignment(conn, e, assignment_id)
    if len(body.receipts) > ctx.settings.max_receipts_per_request:
        raise ApiError(413, "too_many_receipts", "split the journal upload")
    # Receipts are stored in their own transaction so they survive a refused return.
    with transaction(conn):
        results = process_batch(conn, ctx, e, principal, body.receipts)
    status, result = run_idempotent(
        conn,
        scope=e,
        operation_id=body.operation_id,
        request={"op": "return", "assignment_id": assignment_id, **body.model_dump(exclude={"operation_id"})},
        now=ctx.now(),
        action=lambda: (
            200,
            svc.return_device(
                conn,
                ctx,
                e,
                assignment_id,
                operation_id=body.operation_id,
                journal_receipt_ids=body.journal_receipt_ids,
                wipe_proof=body.wipe_proof,
                force_reason=body.force_reason,
            ),
        ),
    )
    return JSONResponse({**result, "receipt_results": results}, status_code=status)
