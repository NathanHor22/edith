"""Authorize an offline, assignment-bound topic shortlist for a connected badge."""

import re
import sqlite3
from typing import Annotated

from pydantic import Field

from .assignments import verify_badge
from .context import AppContext
from .errors import ApiError
from .schemas import BadgeProof
from .security import mac_hex


class ShortlistRequest(BadgeProof):
    payload: Annotated[str, Field(min_length=1, max_length=195)]


def authorize_shortlist(conn: sqlite3.Connection, ctx: AppContext, event_id: str,
                        assignment: str, request: ShortlistRequest) -> dict[str, str]:
    badge, key = verify_badge(conn, ctx, event_id, assignment, request)
    if (request.state != "bound" or badge["status"] != "active"
            or badge["return_operation"] or badge["credential_expires_at"] <= ctx.now() + 10):
        raise ApiError(409, "shortlist_unavailable", "use a checked-in badge with an active assignment")
    payload = request.payload
    if payload != "-":
        width = 39
        if (not 0 < len(payload) <= 5 * width or len(payload) % width
                or not re.fullmatch(r"(?:[0-9a-f]{32}[0-9]{4}[0-4][0-8][0-9ab]){1,5}", payload)):
            raise ApiError(422, "invalid_shortlist", "use the compact badge shortlist format")
        rows = [payload[n:n + width] for n in range(0, len(payload), width)]
        peers = {row[:32] for row in rows}
        codes = {row[32:36] for row in rows}
        if assignment in peers or len(peers) != len(rows) or len(codes) != len(rows) or "0000" in codes:
            raise ApiError(422, "invalid_shortlist", "use distinct peers and introduction codes")
        ids = sorted(peers | {assignment})
        placeholders = ",".join("?" * len(ids))
        count = conn.execute(
            "SELECT count(*) FROM assignments a JOIN registrants r"
            " ON a.event_id=r.event_id AND a.registrant_id=r.registrant_id"
            f" WHERE a.event_id=? AND a.assignment_id IN ({placeholders})"
            " AND a.status='active' AND r.status='active' AND r.networking_opt_in=1"
            " AND a.consent_version=r.consent_version AND a.return_operation IS NULL"
            " AND a.credential_expires_at>?",
            (event_id, *ids, ctx.now() + 10),
        ).fetchone()[0]
        if count != len(ids):
            raise ApiError(409, "shortlist_consent", "refresh the roster and include eligible assignments")
    message = "\n".join(("edith-shortlist-v1", request.nonce, assignment, payload))
    return {"grant": mac_hex(key, message.encode("ascii"))}
