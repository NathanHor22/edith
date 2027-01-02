"""Loopback-only launcher for the venue and voice pilot."""

from __future__ import annotations

import argparse
import sqlite3
import time
from contextlib import asynccontextmanager, closing, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Callable

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header, Response

from edith_venue import db
from edith_venue.app import create_app as create_venue
from edith_venue.assignments import get_assignment
from edith_venue.config import Settings
from edith_venue.deps import Principal, get_conn, require_operator
from edith_venue.errors import ApiError
from edith_venue.routers.assignments import AssignmentId
from edith_venue.security import mac_hex
from edith_voice import VoiceStore, create_app as create_voice
from edith_voice.api import opus_pool
from edith_voice.store import token_digest
from pilot import fleet


class PilotVoiceStore(VoiceStore):
    """Use the venue assignment as the authority for voice credential lifetime."""

    def __init__(self, path: Path, venue_path: Path, *, clock: Callable[[], float]) -> None:
        if path.resolve() == venue_path.resolve():
            raise ValueError("Venue and voice need separate database files")
        self._linked = False
        # USB discovery is only installed by the disposable local desk.
        self.usb_desk = None
        super().__init__(path, clock=clock)
        try:
            with super().transaction() as conn:
                conn.execute("ATTACH DATABASE ? AS venue", (str(venue_path.resolve()),))
        except BaseException:
            self.close()
            raise
        self._linked = True

    @contextmanager
    def transaction(self, *, write=False):
        if not self._linked:
            with super().transaction(write=write) as conn:
                yield conn
            return
        # BEGIN IMMEDIATE locks both databases. Venue withdrawal and the final
        # voice upload auth check therefore cannot pass each other at commit.
        with super().transaction(write=True) as conn:
            conn.execute("""
                DELETE FROM main.devices
                WHERE NOT EXISTS (
                    SELECT 1 FROM venue.assignments a
                    WHERE a.event_id = main.devices.event
                      AND a.assignment_id = main.devices.device
                      AND a.status = 'active' AND CAST(a.credential_expires_at AS INTEGER) > ?
                )
            """, (self.clock(),))
            conn.execute("""
                DELETE FROM main.leases
                WHERE NOT EXISTS (
                    SELECT 1 FROM main.devices d JOIN main.sessions s ON s.event = d.event
                    WHERE d.device = main.leases.device AND s.id = main.leases.session
                )
            """)
            yield conn

    def board_activity(self, sid):
        if self.usb_desk is None:
            return {}
        return {"capture": self.usb_desk.activity(sid)}

    def board_names(self, db, sid, event):
        # Use the same name printed on the card. Only join current assignments
        # that actually submitted a visible question, never the hardware serial.
        return dict(db.execute("""
            SELECT DISTINCT q.device, r.name
            FROM main.questions q
            JOIN venue.assignments a ON a.assignment_id=q.device AND a.event_id=?
            JOIN venue.registrants r ON r.event_id=a.event_id AND r.registrant_id=a.registrant_id
            WHERE q.session=? AND q.state='approved' AND a.status='active'
              AND a.return_operation IS NULL AND a.credential_expires_at>? AND r.status='active'
        """, (event, sid, self.clock())))

    def fleet_snapshot(self, event):
        # A dashboard refresh must not run the normal credential/lease cleanup
        # or take a write lock on either the venue or voice database.
        with super().transaction() as conn:
            conn.execute("BEGIN")
            info = conn.execute("SELECT name,status FROM venue.events WHERE event_id=?", (event,)).fetchone()
            badges = conn.execute("""
                SELECT a.assignment_id, a.device_id, a.issued_at, a.credential_expires_at,
                       a.return_operation, v.expires, v.seen, v.sleep_until,
                       x.device IS NULL AS included
                FROM venue.assignments a
                JOIN venue.devices d ON d.device_id=a.device_id AND d.current_assignment_id=a.assignment_id
                LEFT JOIN main.devices v ON v.event=a.event_id AND v.device=a.assignment_id
                LEFT JOIN main.qa_exclusions x ON x.event=a.event_id AND x.device=a.assignment_id
                WHERE a.event_id=? AND a.status='active'
                ORDER BY a.issued_at,a.assignment_id
            """, (event,)).fetchall()
            now = self.clock()
            rooms = conn.execute("""
                SELECT id,room,instant,deadline,finish FROM main.sessions
                WHERE event=? AND opens<=? AND finish>? ORDER BY room
            """, (event, now, now)).fetchall()
            return info, badges, rooms, now

    def register_device(self, event, device, token, expires):
        # Re-reading the same assignment must preserve heartbeat state.
        with self.transaction(write=True) as conn:
            current = conn.execute("""
                SELECT 1 FROM venue.assignments WHERE event_id = ? AND assignment_id = ?
                  AND status = 'active' AND CAST(credential_expires_at AS INTEGER) > ?
            """, (event, device, self.clock())).fetchone()
            if current is None:
                raise ApiError(409, "assignment_not_active", "voice requires an active assignment")
            conn.execute("""
                INSERT INTO main.devices (event, device, digest, expires)
                VALUES (?, ?, ?, ?) ON CONFLICT (event, device) DO UPDATE SET
                    digest = excluded.digest, expires = excluded.expires
            """, (event, device, token_digest(token), expires))


def voice_credentials(settings: Settings, store: PilotVoiceStore) -> APIRouter:
    router = APIRouter(prefix="/v1/events/{event_id}")

    @router.post("/assignments/{assignment_id}/voice")
    def provision_voice(
        response: Response,
        assignment_id: str = AssignmentId,
        principal: Principal = Depends(require_operator),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict:
        assignment = get_assignment(conn, principal.event_id, assignment_id)
        # The signed badge package exposes whole seconds, including on a real
        # clock that has a fractional issue time.
        expires = int(assignment["credential_expires_at"])
        if assignment["status"] != "active" or expires <= store.clock():
            raise ApiError(409, "assignment_not_active", "voice requires an active assignment")

        event = principal.event_id
        # Purpose-separated credentials cannot authenticate against venue receipt routes.
        token = "edv_" + mac_hex(settings.master_secret, f"edith-pilot-voice-v1\n{event}\n{assignment_id}".encode())
        store.register_device(event, assignment_id, token, expires)
        response.headers["Cache-Control"] = "no-store"
        return {"event_id": event, "device": assignment_id, "token": token, "expires": expires}

    return router


def create_app(settings: Settings, voice_path: Path, *, clock=time.time, screen_token=None, codecs=None) -> FastAPI:
    settings = replace(settings, cloud_export_url=None, cloud_export_token=None)
    venue_path = Path(settings.database_path).resolve()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Migrate venue first, then let the voice store attach the existing DB.
        venue = create_venue(settings, clock=clock)
        store = PilotVoiceStore(voice_path, venue_path, clock=clock)
        app.state.voice_store = store
        start = len(app.routes)
        stage = None
        try:
            from pilot.stage_service import StageService
            stage = StageService.configured(settings, store)
            if stage:
                store.stage_event = stage.event
                venue.include_router(stage.router())

                @venue.get("/v1/stage/connection")
                def stage_connection(response: Response, authorization: str | None = Header(default=None),
                                     conn: sqlite3.Connection = Depends(get_conn)):
                    # Resolve only the configured stage, using the same operator
                    # check as its controls. Never enumerate events on this PC.
                    response.headers["Cache-Control"] = "no-store"
                    principal = require_operator(stage.event, authorization, conn)
                    return {"event": principal.event_id}

                stage.start()
            venue.include_router(voice_credentials(settings, store))
            venue.include_router(fleet.router(settings, store))
            app.include_router(fleet.pages())

            def staff_authorize(event: str, token: str) -> bool:
                if not token.startswith("eop_") or len(token) > 512:
                    return False
                with closing(db.connect(str(venue_path))) as conn:
                    try:
                        require_operator(event_id=event, authorization=f"Bearer {token}", conn=conn)
                    except ApiError:
                        return False
                return True

            voice = create_voice(store, staff_authorize=staff_authorize, screen_token=screen_token,
                                 codecs=codecs)
            app.mount("/venue", venue)
            app.mount("/voice", voice)
            yield
        finally:
            if stage:
                await stage.shutdown()
            del app.routes[start:]
            del app.state.voice_store
            store.close()

    return FastAPI(title="Edith local pilot", lifespan=lifespan)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8781)
    parser.add_argument("--data-dir", type=Path, required=True, help="absolute local directory for pilot SQLite files")
    args = parser.parse_args()
    if not args.data_dir.is_absolute() or not 1 <= args.port <= 65535:
        parser.error("use an absolute data directory and a port between 1 and 65535")
    data_dir = args.data_dir.resolve()
    repo = Path(__file__).resolve().parents[1]
    if data_dir.is_relative_to(repo):
        parser.error("the data directory must be outside the repository")
    data_dir.mkdir(parents=True, exist_ok=True)
    venue_path = data_dir / "venue.sqlite3"
    voice_path = data_dir / "voice.sqlite3"
    if any(path.resolve().parent != data_dir for path in (venue_path, voice_path)):
        parser.error("database paths must stay inside the data directory")
    settings = replace(Settings.from_env(), database_path=str(venue_path))
    # Keep Ogg validation off the same loop that renews badge control.
    with opus_pool() as codecs:
        uvicorn.run(
            create_app(settings, voice_path, codecs=codecs),
            host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False,
        )


if __name__ == "__main__":
    main()
