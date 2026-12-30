"""Private, session-scoped live Q&A feeds. Only approved wording reaches a screen."""
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from .grouping import group_representatives

WEB = Path(__file__).with_name("web") / "dist"
REFRESH_SECONDS = 0.08
KEEPALIVE_SECONDS = 4


def dashboard_page():
    if not all((WEB / name).is_file() for name in ("live.js", "live.css")):
        raise HTTPException(503, "Dashboard missing. Run npm ci and npm run build in voice/dashboard.")
    return HTMLResponse("""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Edith · Live Q&amp;A</title><link rel="stylesheet" href="live.css">
<script src="live.js" defer></script></head><body><div id="root"></div></body></html>""", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; media-src blob:; "
                                   "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        "Permissions-Policy": "microphone=(), camera=()",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    })


def install_pages(app):
    app.get("/live", include_in_schema=False)(dashboard_page)

    @app.get("/live.css", include_in_schema=False)
    def styles():
        return FileResponse(WEB / "live.css", media_type="text/css")

    @app.get("/live.js", include_in_schema=False)
    def javascript():
        return FileResponse(WEB / "live.js", media_type="text/javascript")


def approved_groups(rows):
    return [{"text": text, "count": count} for text, count in group_representatives(rows).values()]


def snapshot(db, sid, moderate, *, speaker=False, now=None):
    # One statement sees a consistent commit even during cross-process GPU writes.
    # Never read BLOBs. Identifiers are used internally to find canonical group wording.
    columns = ""
    if moderate or speaker:
        columns = ", CASE WHEN state='review' THEN transcript END AS draft"
    if moderate:
        columns += ", CASE WHEN state='review' THEN alternative END AS alternative"
    if speaker:
        columns += ", CASE WHEN state='working' THEN preview END AS preview, work_until"
        if now is None:
            now = time.time()
    rows = db.execute(f"""SELECT state, group_id, approved_text, device, id{columns} FROM questions
                          WHERE session=? ORDER BY received, device, id""", (sid,)).fetchall()
    counts = Counter(row["state"] for row in rows)
    if speaker:
        # A private lectern can see new questions even while the moderator
        # is busy. No identifiers, alternative drafts or rejected text.
        feed = []
        for row in reversed(rows):
            if row["preview"] and (row["work_until"] or 0) > now:
                feed.append({"text": row["preview"], "approved": False, "preview": True})
            elif row["state"] in ("review", "approved"):
                approved = row["state"] == "approved"
                feed.append({"text": row["approved_text"] if approved else row["draft"],
                             "approved": approved})
            if len(feed) == 500:
                break
        return {"received": len(rows), "published": counts["approved"], "feed": feed}
    groups = approved_groups(row for row in rows if row["state"] == "approved")
    # Frequent questions first, latest submission first on ties.
    groups.reverse()
    groups.sort(key=lambda group: -group["count"])
    data = {"published": counts["approved"], "groups": groups}
    if moderate:
        waiting = []
        for row in rows:
            if row["state"] == "review":
                waiting.append({"device": row["device"], "id": row["id"], "text": row["draft"]})
                if row["alternative"]:
                    waiting[-1]["alternative"] = row["alternative"]
                if len(waiting) == 20:
                    break
        data.update(received=len(rows), transcribing=counts["queued"] + counts["working"], pending=counts["review"],
                    unavailable=counts["failed"] + counts["expired"], queue=waiting)
    return data


def stream(store, sid, moderate, authorize, *, speaker=False):
    # Authorize before sending HTTP 200, then check for revocation on every read.
    def read():
        with store.transaction() as db:
            session = db.execute("SELECT event,room,deadline,finish FROM sessions WHERE id=?", (sid,)).fetchone()
            if session is None:
                raise HTTPException(404, "unknown session")
            authorize(session["event"])
            return {"room": session["room"], "deadline": session["deadline"], "finish": session["finish"],
                    **snapshot(db, sid, moderate, speaker=speaker, now=store.clock())}

    first = read()

    async def frames():
        data, previous, sent = first, {}, 0
        while True:
            # A slow client skips intermediate frames. Each changed field replaces
            # the entire field, so retries and reconnects never increment a counter.
            changes = {key: value for key, value in data.items() if previous.get(key) != value}
            if changes or time.monotonic() - sent >= KEEPALIVE_SECONDS:
                frame = {"type": "update" if previous else "snapshot", "now": store.clock(), **changes}
                yield json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
                previous = data
                sent = time.monotonic()
            await asyncio.sleep(REFRESH_SECONDS)
            try:
                data = await asyncio.to_thread(read)
            except HTTPException:
                yield b'{"type":"closed"}\n'
                return

    return StreamingResponse(frames(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})
