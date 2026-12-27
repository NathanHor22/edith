from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from .. import delivery
from ..context import AppContext
from ..deps import Principal, get_conn, get_ctx, require_operator
from ..errors import ApiError
from ..export import blocking_issues, compute_export, finalise, load_export
from ..idempotency import run_idempotent
from ..schemas import FinaliseIn, RunJobsIn

router = APIRouter(prefix="/v1/events/{event_id}")


@router.get("/preview")
def preview(principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """What finalise would freeze right now, plus anything that blocks it."""
    return {"export": compute_export(conn, principal.event_id, 0), "issues": blocking_issues(conn, principal.event_id)}


@router.post("/finalise")
def finalise_event(
    body: FinaliseIn,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> JSONResponse:
    now = ctx.now()
    status, result = run_idempotent(
        conn,
        scope=principal.event_id,
        operation_id=body.operation_id,
        request={"op": "finalise", "allow_unreturned": body.allow_unreturned},
        now=now,
        action=lambda: (200, finalise(conn, principal.event_id, allow_unreturned=body.allow_unreturned, now=now)),
    )
    return JSONResponse(result, status_code=status)


@router.get("/exports/latest")
def latest_export(principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Operator-only: the finalised export JSON (cloud handoff format)."""
    return load_export(conn, principal.event_id, None)


@router.get("/exports/{version}")
def export_version(
    version: int = Path(ge=1),
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    return load_export(conn, principal.event_id, version)


@router.post("/deliveries/run")
def run_deliveries(
    body: RunJobsIn | None = None,
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    return delivery.run_deliveries(conn, ctx, principal.event_id, (body or RunJobsIn()).limit)


@router.post("/deliveries/retry-failed")
def retry_failed_deliveries(
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    return {"requeued": delivery.retry_failed(conn, "delivery_jobs", principal.event_id, ctx.now())}


@router.get("/deliveries")
def list_deliveries(principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return delivery.job_summary(conn, "delivery_jobs", principal.event_id)


@router.get("/test-inbox")
def test_inbox(principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    rows = conn.execute(
        "SELECT delivery_key, to_address, subject, body, csv, created_at FROM test_inbox"
        " WHERE event_id = ? ORDER BY delivery_key",
        (principal.event_id,),
    ).fetchall()
    return {"messages": [dict(r) for r in rows]}


@router.post("/cloud-export/run")
def run_cloud_export(
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    if ctx.cloud_sink is None:
        raise ApiError(409, "cloud_export_disabled", "no cloud export endpoint is configured")
    return delivery.run_cloud_exports(conn, ctx, principal.event_id)


@router.post("/cloud-export/retry-failed")
def retry_failed_cloud(
    principal: Principal = Depends(require_operator),
    conn: sqlite3.Connection = Depends(get_conn),
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    return {"requeued": delivery.retry_failed(conn, "cloud_exports", principal.event_id, ctx.now())}


@router.get("/cloud-export")
def cloud_export_status(principal: Principal = Depends(require_operator), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return delivery.job_summary(conn, "cloud_exports", principal.event_id)
