"""Read-only, event-scoped venue monitor."""
from pathlib import Path
import sqlite3

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse

from edith_venue.deps import Principal, require_operator
from edith_venue.security import mac_hex, unit_key
from edith_voice.store import control_presence
from pilot import telemetry
from pilot.kube32 import LEASE

WEB = Path(__file__).with_name("web")
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "Permissions-Policy": "camera=(), microphone=()",
           "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; "
                                      "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}


def voice_state(assignment, now):
    if assignment["return_operation"]:
        return "returning"
    if int(assignment["credential_expires_at"]) <= now:
        return "expired"
    if assignment["expires"] is None:
        return "unprovisioned"
    if assignment["expires"] <= now:
        return "expired"
    if assignment["seen"] is None:
        return "waiting"
    return control_presence(assignment["seen"], assignment["sleep_until"], now)


def badge(assignment, reports, secret, now):
    key = unit_key(secret, assignment["device_id"])
    worker = "edith-" + mac_hex(key, b"edith-node-v1")[:20]
    report = reports.get(worker)
    result = {"code": assignment["assignment_id"][:8].upper(), "voice": voice_state(assignment, now),
              "link": "unseen", "age": None, "transport": None, "firmware": None, "storage": None,
              "mv": None, "charging": None}
    # Never inherit a reading from the previous assignment, even at the same venue.
    if report is None or report["observed"] < assignment["issued_at"]:
        return result

    age = now - report["observed"]
    rest = report["rest"]
    result.update(age=int(age), firmware=report["version"], transport=report["transport"])
    if age >= rest + LEASE:
        result["link"] = "overdue"
        return result
    result.update(link="resting" if age < rest else "online", storage=bool(report["storage"]),
                  mv=None if report["mv"] == -1 else report["mv"],
                  charging=None if report["charging"] == -1 else bool(report["charging"]))
    return result


def router(settings, store):
    routes = APIRouter()
    directory = Path(settings.database_path).resolve().parent

    @routes.get("/v1/events/{event_id}/fleet")
    def fleet(response: Response, principal: Principal = Depends(require_operator)):
        response.headers["Cache-Control"] = "no-store"
        now = store.clock()
        try:
            reports = telemetry.latest(directory, now)
        except (sqlite3.Error, OSError):
            reports = None
        event, rows, rooms = store.fleet_snapshot(principal.event_id, now)
        badges = [badge(row, reports or {}, settings.master_secret, now) for row in rows]
        return {"name": event["name"], "status": event["status"], "open_rooms": rooms,
                "monitor": reports is not None, "badges": badges}

    return routes


def pages():
    routes = APIRouter(include_in_schema=False)

    @routes.get("/fleet")
    def dashboard():
        return FileResponse(WEB / "fleet.html", headers=PRIVATE)

    @routes.get("/fleet.css")
    def styles():
        return FileResponse(WEB / "fleet.css", media_type="text/css", headers=PRIVATE)

    @routes.get("/fleet.js")
    def script():
        return FileResponse(WEB / "fleet.js", media_type="text/javascript", headers=PRIVATE)

    return routes
