"""Batch 14: per-recipient delivery to a test inbox, and optional cloud export, both with retry.

Jobs are claimed under a lease in one transaction, sent outside it, then settled. A crash while
sending leaves a 'sending' job whose lease expires and is retried with the same delivery key;
transports must treat that key as an idempotency key. Logs carry counts and codes, never
addresses or contact content.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import urllib.error
import urllib.request
from urllib.parse import quote
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from .context import AppContext
from .db import transaction
from .export import compute_export, load_export

log = logging.getLogger("edith_venue.delivery")

FORMULA_PREFIXES = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


class DeliveryError(Exception):
    """Raise with permanent=True when retrying cannot help (e.g. rejected address)."""

    def __init__(self, code: str, permanent: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.permanent = permanent


@dataclass(frozen=True)
class EmailMessage:
    delivery_key: str
    event_id: str
    to_address: str
    subject: str
    body: str
    csv: str


class DeliveryTransport(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class CloudSink(Protocol):
    def put_export(self, payload: dict[str, Any], idempotency_key: str) -> None: ...


class TestInboxTransport:
    """Writes messages to the local test_inbox table. The only transport shipped in V1."""

    __test__ = False  # not a pytest test class

    def __init__(self, connect: Callable[[], sqlite3.Connection], clock: Callable[[], float]) -> None:
        self._connect = connect
        self._clock = clock

    def send(self, message: EmailMessage) -> None:
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    "INSERT OR IGNORE INTO test_inbox (delivery_key, event_id, to_address, subject,"
                    " body, csv, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (message.delivery_key, message.event_id, message.to_address, message.subject,
                     message.body, message.csv, self._clock()),
                )
        finally:
            conn.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpCloudSink:
    """POSTs a finalised export to the cloud event service. Disabled unless configured."""

    def __init__(self, url: str, token: str | None, timeout: float = 10.0) -> None:
        self._url, self._token, self._timeout = url, token, timeout
        self._client = urllib.request.build_opener(_NoRedirect())

    def put_export(self, payload: dict[str, Any], idempotency_key: str) -> None:
        headers = {"Content-Type": "application/json", "Idempotency-Key": idempotency_key}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        event = quote(payload["event_id"], safe="")
        endpoint = self._url.replace("{event_id}", event)
        request = urllib.request.Request(
            endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST"
        )
        try:
            with self._client.open(request, timeout=self._timeout):
                return
        except urllib.error.HTTPError as exc:
            permanent = 400 <= exc.code < 500 and exc.code not in (408, 409, 425, 429)
            raise DeliveryError(f"http_{exc.code}", permanent=permanent) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise DeliveryError("network_error") from None


def escape_cell(value: str) -> str:
    unsafe = value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(FORMULA_PREFIXES)
    return "'" + value if unsafe else value


def render_message(event_name: str, event_id: str, key: str, recipient: dict[str, Any]) -> EmailMessage:
    lines = [f"Here are the people you connected with at {event_name}.", ""]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["name", "company", "email", "phone", "linkedin"])
    for c in recipient["contacts"]:
        detail = ", ".join(c[k] for k in ("company", "email", "phone", "linkedin") if k in c)
        lines.append(f"- {c['name']}" + (f" ({detail})" if detail else ""))
        writer.writerow([escape_cell(c.get(k, "")) for k in ("name", "company", "email", "phone", "linkedin")])
    lines += ["", "You received this because you confirmed these connections on your Edith badge."]
    return EmailMessage(
        delivery_key=key,
        event_id=event_id,
        to_address=recipient["delivery_email"],
        subject=f"Your connections from {event_name}",
        body="\n".join(lines),
        csv=out.getvalue(),
    )


def _backoff(ctx: AppContext, attempts: int) -> float:
    s = ctx.settings
    return min(s.retry_base_seconds * (2 ** max(attempts - 1, 0)), s.retry_max_seconds)


_DUE = "(status = 'pending' AND next_attempt_at <= ?) OR (status = 'sending' AND lease_expires_at <= ?)"


def run_deliveries(conn: sqlite3.Connection, ctx: AppContext, event_id: str, limit: int) -> dict[str, int]:
    now = ctx.now()
    with transaction(conn):
        jobs = conn.execute(
            f"SELECT * FROM delivery_jobs WHERE event_id = ? AND ({_DUE})"
            " ORDER BY next_attempt_at, delivery_key LIMIT ?",
            (event_id, now, now, limit),
        ).fetchall()
        for job in jobs:
            conn.execute(
                "UPDATE delivery_jobs SET status = 'sending', attempts = attempts + 1,"
                " lease_expires_at = ? WHERE delivery_key = ?",
                (now + ctx.settings.send_lease_seconds, job["delivery_key"]),
            )
        event_name = conn.execute("SELECT name FROM events WHERE event_id = ?", (event_id,)).fetchone()[0]

    counts = {"sent": 0, "retrying": 0, "failed": 0}
    exports: dict[int, dict[str, dict[str, Any]]] = {}
    current = {r["assignment_id"]: r for r in compute_export(conn, event_id, 0)["recipients"]} if jobs else {}
    for job in jobs:
        version = job["version"]
        if version not in exports:
            data = load_export(conn, event_id, version)
            exports[version] = {r["assignment_id"]: r for r in data["recipients"]}
        message = render_message(event_name, event_id, job["delivery_key"], exports[version][job["assignment_id"]])
        attempts = job["attempts"] + 1
        try:
            if exports[version][job["assignment_id"]] != current.get(job["assignment_id"]):
                raise DeliveryError("finalisation_stale", permanent=True)
            ctx.transport.send(message)
            outcome, error = "sent", None
        except DeliveryError as exc:
            error = exc.code
            outcome = "failed" if exc.permanent or attempts >= ctx.settings.max_delivery_attempts else "retrying"
        except Exception as exc:  # transport bug or unexpected failure: retry, keep only the type
            error = type(exc).__name__
            outcome = "failed" if attempts >= ctx.settings.max_delivery_attempts else "retrying"
        _settle(conn, "delivery_jobs", "delivery_key = ?", (job["delivery_key"],), outcome, error,
                ctx.now() + _backoff(ctx, attempts), done_column="sent_at", done_status="sent", now=ctx.now())
        counts[outcome] += 1
    log.info("delivery run event=%s sent=%d retrying=%d failed=%d", event_id, *counts.values())
    return counts


def run_cloud_exports(conn: sqlite3.Connection, ctx: AppContext, event_id: str) -> dict[str, int]:
    assert ctx.cloud_sink is not None
    now = ctx.now()
    with transaction(conn):
        jobs = conn.execute(
            f"SELECT * FROM cloud_exports WHERE event_id = ? AND ({_DUE}) ORDER BY version",
            (event_id, now, now),
        ).fetchall()
        for job in jobs:
            conn.execute(
                "UPDATE cloud_exports SET status = 'sending', attempts = attempts + 1,"
                " lease_expires_at = ? WHERE event_id = ? AND version = ?",
                (now + ctx.settings.send_lease_seconds, event_id, job["version"]),
            )
    counts = {"done": 0, "retrying": 0, "failed": 0}
    for job in jobs:
        attempts = job["attempts"] + 1
        payload = load_export(conn, event_id, job["version"])
        try:
            if payload != compute_export(conn, event_id, job["version"]):
                raise DeliveryError("finalisation_stale", permanent=True)
            ctx.cloud_sink.put_export(payload, f"{event_id}:v{job['version']}")
            outcome, error = "done", None
        except DeliveryError as exc:
            error = exc.code
            outcome = "failed" if exc.permanent or attempts >= ctx.settings.max_delivery_attempts else "retrying"
        except Exception as exc:
            error = type(exc).__name__
            outcome = "failed" if attempts >= ctx.settings.max_delivery_attempts else "retrying"
        _settle(conn, "cloud_exports", "event_id = ? AND version = ?", (event_id, job["version"]), outcome,
                error, ctx.now() + _backoff(ctx, attempts), done_column="done_at", done_status="done", now=ctx.now())
        counts[outcome] += 1
    log.info("cloud export run event=%s done=%d retrying=%d failed=%d", event_id, *counts.values())
    return counts


def _settle(
    conn: sqlite3.Connection,
    table: str,
    where: str,
    args: tuple[Any, ...],
    outcome: str,
    error: str | None,
    next_at: float,
    *,
    done_column: str,
    done_status: str,
    now: float,
) -> None:
    with transaction(conn):
        if outcome in ("sent", "done"):
            conn.execute(
                f"UPDATE {table} SET status = ?, {done_column} = ?, lease_expires_at = NULL,"
                f" last_error = NULL WHERE {where}",
                (done_status, now, *args),
            )
        elif outcome == "failed":
            conn.execute(
                f"UPDATE {table} SET status = 'failed', lease_expires_at = NULL, last_error = ? WHERE {where}",
                (error, *args),
            )
        else:
            conn.execute(
                f"UPDATE {table} SET status = 'pending', lease_expires_at = NULL, last_error = ?,"
                f" next_attempt_at = ? WHERE {where}",
                (error, next_at, *args),
            )


def retry_failed(conn: sqlite3.Connection, table: str, event_id: str, now: float) -> int:
    """Operator action: put permanently failed jobs back in the queue with a fresh attempt budget."""
    assert table in ("delivery_jobs", "cloud_exports")
    with transaction(conn):
        cur = conn.execute(
            f"UPDATE {table} SET status = 'pending', attempts = 0, next_attempt_at = ?"
            " WHERE event_id = ? AND status = 'failed'",
            (now, event_id),
        )
        return cur.rowcount


def job_summary(conn: sqlite3.Connection, table: str, event_id: str) -> dict[str, Any]:
    assert table in ("delivery_jobs", "cloud_exports")
    key = "assignment_id" if table == "delivery_jobs" else "version"
    rows = conn.execute(
        f"SELECT version, {key} AS target, status, attempts, next_attempt_at, last_error FROM {table}"
        " WHERE event_id = ? ORDER BY version, target",
        (event_id,),
    ).fetchall()
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    jobs = [dict(r) for r in rows]
    if table == "cloud_exports":
        for j in jobs:
            j.pop("target")
    else:
        for j in jobs:
            j["assignment_id"] = j.pop("target")
    return {"counts": counts, "jobs": jobs}
