"""Session Q&A feeds. The read-only projector never receives badge names."""
import asyncio
import json
import time
from collections import Counter

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from .grouping import group_representatives

REFRESH_SECONDS = 0.08
KEEPALIVE_SECONDS = 4


def approved_groups(rows, *, instant=False, names=None):
    if instant:
        # Keep the first spelling when a repeat moves back to the top.
        groups = {}
        contributors = {}
        for row in rows:
            key = row["group_id"]
            item = groups.pop(key, None)
            if item is None:
                item = {"text": row["approved_text"], "count": 0}
            item["count"] += 1
            groups[key] = item
            if names is not None:
                # A repeat promotes both the question and its most recent asker.
                # Two badges can legitimately share the same display name.
                people = contributors.setdefault(key, {})
                device = row["device"]
                people.pop(device, None)
                people[device] = names.get(device) or "Guest"
        for key, people in contributors.items():
            groups[key]["names"] = list(reversed(people.values()))
        return list(reversed(groups.values()))
    return [{"text": text, "count": count} for text, count in group_representatives(rows).values()]


def snapshot(db, sid, moderate, *, speaker=False, instant=False, now=None, names=None):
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
    if instant and not moderate:
        groups = approved_groups((row for row in rows if row["state"] == "approved"), instant=True, names=names)
        return {"published": counts["approved"], "groups": groups,
                "transcribing": counts["queued"] + counts["working"]}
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


def changes_since(previous, data, compact):
    changes = {key: value for key, value in data.items() if previous.get(key) != value}
    # A burst of unique questions only adds rows at the front. Repeat counts,
    # reordering, redaction and name changes require an authoritative replacement.
    before, after = previous.get("groups"), changes.get("groups")
    if (compact and before and after and len(after) > len(before)
            and data["published"] > previous["published"] and after[-len(before):] == before):
        del changes["groups"]
        changes.update(prepend=after[:-len(before)], previous=previous["published"])
    return changes


def stream(store, sid, moderate, authorize, *, speaker=False, board=False, compact=False):
    # Authorize before sending HTTP 200, then check for revocation on every read.
    def read():
        with store.transaction() as db:
            session = db.execute("SELECT event,room,deadline,finish,instant FROM sessions WHERE id=?", (sid,)).fetchone()
            if session is None:
                raise HTTPException(404, "unknown session")
            authorize(session["event"])
            names = store.board_names(db, sid, session["event"]) if board and session["instant"] else None
            activity = store.board_activity(sid) if board and session["instant"] else {}
            return {"room": session["room"], "deadline": session["deadline"], "finish": session["finish"], **activity,
                    **snapshot(db, sid, moderate, speaker=speaker, instant=session["instant"], now=store.clock(), names=names)}

    first = read()

    async def frames():
        data, previous, sent = first, {}, 0
        while True:
            changes = changes_since(previous, data, compact)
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
