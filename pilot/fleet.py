"""Event-scoped venue monitor and reversible Q&A participation."""
from pathlib import Path
import sqlite3
import time

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StrictBool

from edith_venue.deps import Principal, require_operator
from edith_venue.errors import ApiError
from edith_venue.security import mac_hex, unit_key
from edith_voice.frontend import install_frontend
from edith_voice.store import control_presence
from pilot import telemetry
from pilot.kube32 import LEASE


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


class Participation(BaseModel):
    included: StrictBool
    name: str | None = Field(default=None, max_length=48)


def control_id(secret, event, assignment):
    # Display codes are only eight characters. Never address a write by that
    # prefix, or expose the full assignment id to the operator screen.
    return mac_hex(secret, f"edith-fleet-qa-v1\n{event}\n{assignment}".encode())[:32]


def router(settings, store):
    routes = APIRouter()
    directory = Path(settings.database_path).resolve().parent

    @routes.get("/v1/events/{event_id}/fleet")
    def fleet(response: Response, principal: Principal = Depends(require_operator)):
        response.headers["Cache-Control"] = "no-store"
        try:
            reports = telemetry.latest(directory, store.clock())
        except (sqlite3.Error, OSError):
            reports = None
        event, rows, rooms, now = store.fleet_snapshot(principal.event_id)
        usb = store.usb_desk
        wired = usb is not None and usb.event == principal.event_id
        ports, available = usb.snapshot() if wired else ({}, [])
        stage = getattr(store, "stage_event", None) == principal.event_id
        presence = getattr(store, "stage_presence", None) if stage else None
        fresh = bool(presence and time.monotonic() - presence[0] < 3)
        badges = []
        for row in rows:
            item = badge(row, reports or {}, settings.master_secret, now)
            assignment = row["assignment_id"]
            item.update(control=control_id(settings.master_secret, principal.event_id, assignment),
                        included=bool(row["included"]))
            if stage and item["voice"] not in ("expired", "returning"):
                # A stage socket supersedes the legacy voice heartbeat.
                item["voice"] = ("online" if fresh and assignment in presence[2] else
                                 "reconnecting" if fresh and assignment in presence[3] else "offline")
            if assignment in ports:
                # A real serial key response establishes the connection only.
                # Don't manufacture a battery, firmware or Kube32 reading.
                port, label = ports[assignment]
                item.update(port=port, name=label, transport="usb",
                            link="online" if item["voice"] == "online" else "overdue",
                            age=None if row["seen"] is None else int(now - row["seen"]))
            badges.append(item)
        sessions = [{"room": r["room"], "id": r["id"] if r["instant"] else None,
                     "open": r["deadline"] > now} for r in rooms]
        return {"name": event["name"], "status": event["status"], "sessions": sessions,
                **({"stage": True} if stage else {}),
                "open_rooms": sum(s["open"] for s in sessions) + int(fresh and presence[1]), "wired": wired, "available": available,
                **({"reader": usb.reader_state} if wired else {}),
                "monitor": reports is not None or wired, "badges": badges}

    @routes.put("/v1/events/{event_id}/fleet/{control}")
    def participation(control: str, body: Participation, response: Response,
                      principal: Principal = Depends(require_operator)):
        event = principal.event_id
        response.headers["Cache-Control"] = "no-store"
        if control.startswith("usb-"):
            # Never accept a browser-supplied port name or arbitrary serial command.
            usb = store.usb_desk
            label = (body.name or "").strip()
            if label and not label.isprintable():
                raise ApiError(422, "invalid_name", "Choose a printable badge name")
            if not (body.included and usb and usb.event == event and usb.add(control, label)):
                raise ApiError(404, "unknown_port", "This USB badge is no longer available")
            return {"included": True}
        with store.transaction(write=True) as db:
            rows = db.execute("""
                SELECT a.assignment_id FROM venue.assignments a
                JOIN venue.devices d ON d.current_assignment_id=a.assignment_id AND d.device_id=a.device_id
                WHERE a.event_id=? AND a.status='active' AND a.return_operation IS NULL
                  AND CAST(a.credential_expires_at AS INTEGER)>?
            """, (event, store.clock()))
            device = next((r[0] for r in rows if control_id(settings.master_secret, event, r[0]) == control), None)
            if not device:
                raise ApiError(404, "unknown_badge", "No active badge for this event")
            if body.included:
                db.execute("DELETE FROM qa_exclusions WHERE event=? AND device=?", (event, device))
            else:
                db.execute("INSERT OR IGNORE INTO qa_exclusions VALUES (?,?)", (event, device))
                db.execute("DELETE FROM leases WHERE device=? AND session IN (SELECT id FROM sessions WHERE event=?)",
                           (device, event))
        return {"included": body.included}

    return routes


def pages():
    routes = APIRouter(include_in_schema=False)

    install_frontend(routes, {"fleet": "Venue monitor"})
    return routes
