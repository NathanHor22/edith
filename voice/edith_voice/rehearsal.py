"""Isolated Q&A rehearsal. Never mount this app in a real venue."""
import asyncio
import io
import os
import secrets
import wave
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from .api import MAX_BYTES, create_app, validate_wav
from .frontend import app_page
from .grouping import question_group
from .store import VoiceStore


BATTERY = "How long does the badge battery last?"
WIFI = "Can the badge work without Wi-Fi?"
# Seven synthetic readings from the CPU rehearsal, including one misheard word.
SAMPLES = (BATTERY, WIFI, "How long does the batch battery last?", BATTERY,
           WIFI, "Where are the recordings stored?", BATTERY)
PUBLISHED = {1: 1, 2: 2, 4: 1, 5: 2, 7: 1}


class Practice(BaseModel):
    replay: bool


def read_clip(path):
    """Remove any extra metadata chunks written by the Windows speech fixture."""
    data = io.BytesIO()
    with wave.open(str(path)) as src, wave.open(data, "wb") as out:
        out.setparams(src.getparams())
        out.writeframes(src.readframes(320001))
    if len(data.getvalue()) > MAX_BYTES:
        raise ValueError("Rehearsal clips must be at most 20 seconds")
    validate_wav(data.getvalue())
    return data.getvalue()


def app():
    folder = os.environ.get("EDITH_REHEARSAL_CLIPS")
    model = os.environ.get("EDITH_REHEARSAL_MODEL")
    clips = [read_clip(Path(folder) / f"badge-{i}.wav") for i in range(1, 8)] if folder else []
    reader = None
    if model:
        if not clips:
            raise ValueError("Local replay requires EDITH_REHEARSAL_CLIPS")
        from .worker import LocalWhisper
        reader = LocalWhisper(model, device="cpu")

    # Rehearsal credentials can only address this disposable store. Neither
    # EDITH_VOICE_DB nor production staff/screen credentials are used here.
    store = VoiceStore(":memory:")
    staff, screen = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    tasks = set()
    inference = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            store.close()

    server = create_app(store, staff_token={"sample": staff}, screen_token={"sample": screen},
                        lifespan=lifespan)

    @server.get("/rehearsal", include_in_schema=False)
    def rehearsal():
        return app_page("live", "Q&A rehearsal")

    @server.get("/", include_in_schema=False)
    def index():
        return RedirectResponse("rehearsal")

    async def replay(sid):
        for i, sample in enumerate(SAMPLES):
            if reader:
                async with inference:
                    try:
                        text = await asyncio.to_thread(reader, clips[i])
                    except Exception:
                        text = ""
            else:
                await asyncio.sleep(0.65)
                text = sample
            with store.transaction(write=True) as db:
                updated = db.execute("""UPDATE questions SET state=?, transcript=?
                    WHERE session=? AND id=? AND state='queued'""",
                    ("review" if text.strip() else "failed", text or None, sid, f"q{i+1}"))
                if not updated.rowcount:
                    return

    @server.post("/practice", include_in_schema=False)
    async def practice(options: Practice):
        if options.replay and len(tasks) >= 2:
            raise HTTPException(429, "A rehearsal is already running")
        sid = secrets.token_urlsafe(12)
        now = store.clock()
        with store.transaction(write=True) as db:
            # Bound memory even if the demo is left open and refreshed all day.
            for row in db.execute("SELECT id FROM sessions ORDER BY opens DESC LIMIT -1 OFFSET 7").fetchall():
                db.execute("DELETE FROM questions WHERE session=?", (row["id"],))
                db.execute("DELETE FROM sessions WHERE id=?", (row["id"],))
            db.execute("DELETE FROM reviews WHERE rowid NOT IN (SELECT rowid FROM reviews ORDER BY rowid DESC LIMIT 256)")
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)",
                       (sid, "sample", "Hall-A", now, now + 60, now + 105, sid))
            for i, sample in enumerate(SAMPLES, 1):
                root = None if options.replay else PUBLISHED.get(i)
                group = question_group(f"badge-{root}", f"q{root}") if root else None
                state = "queued" if options.replay else "approved" if root else "review"
                db.execute("""INSERT INTO questions
                    (session,device,id,digest,audio,received,shard,state,transcript,approved_text,group_id)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (
                    sid, f"badge-{i}", f"q{i}", "synthetic", clips[i-1] if clips else None,
                    now, 0, state, None if options.replay else sample, sample if root else None, group))
        if options.replay:
            task = asyncio.create_task(replay(sid))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        return {"id": sid, "staff": staff, "screen": screen, "audio": bool(clips),
                "inference": bool(options.replay and reader)}

    return server
