import asyncio
import hashlib
import hmac
import json
import re
import secrets
import struct
import tempfile
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from collections.abc import Mapping
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from starlette.requests import ClientDisconnect
from pydantic import BaseModel, Field

from .grouping import compatible_question, group_representatives, question_group, suggest_group, wording_group
from .frontend import install_frontend
from .live import approved_groups, stream
from .opus import validate_opus
from .store import OFFLINE_SECONDS, control_presence, receipt, shard_for
from .writes import BadgeWrites

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,90}$")]
MAX_BYTES = 640_044
LEASE_SECONDS = 12
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,90}\Z")


class SessionRequest(BaseModel):
    room: Identifier
    operation: Identifier
    # The live dashboard opts in at room creation. Older private clients
    # keep their existing policy, including when they retry an operation.
    instant: bool = Field(default=False, strict=True)
    window_seconds: int = Field(default=60, ge=60, le=3600, strict=True)
    upload_grace_seconds: int = Field(default=20, ge=20, le=120, strict=True)


class PermitRequest(BaseModel):
    question: Identifier
    started_at: float | None = Field(default=None, allow_inf_nan=False)


class ReviewRequest(BaseModel):
    operation: Identifier
    device: Identifier
    decision: Literal["approve", "reject"]
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    group: Identifier | None = None
    separate: bool | None = None
    representative: str | None = Field(default=None, min_length=1, max_length=4000)


def validate_wav(data):
    if not 46 <= len(data) <= MAX_BYTES:
        raise ValueError("invalid WAV size")
    riff, size, wave, fmt, fmt_size, codec, channels, hz, rate, block, bits, chunk, count = (
        struct.unpack_from("<4sI4s4sIHHIIHH4sI", data)
    )
    if ((riff, wave, fmt, chunk) != (b"RIFF", b"WAVE", b"fmt ", b"data")
            or (fmt_size, codec, channels, hz, rate, block, bits) != (16, 1, 1, 16000, 32000, 2, 16)
            or size != len(data) - 8 or count != len(data) - 44 or count % 2):
        raise ValueError("expected canonical 16 kHz, 16-bit, mono PCM WAV")


def _preload_opus():
    try:
        import av  # noqa: F401
    except ImportError:
        pass  # The optional codec is unnecessary for WAV-only venues.


def opus_pool():
    # Keep Python Ogg validation and native Opus decoding off the HTTP loop.
    # Spawn avoids inheriting SQLite handles or a live server socket.
    pool = ProcessPoolExecutor(max_workers=3, mp_context=multiprocessing.get_context("spawn"))
    # Start the validators before the audience submits its first clip.
    for _ in range(3):
        pool.submit(_preload_opus)
    return pool


def create_app(store, *, staff_token=None, staff_authorize=None, embed=None, minimum_similarity=0.88,
               lifespan=None, codecs=None, screen_token=None):
    if not 0 < minimum_similarity <= 1:
        raise ValueError("minimum_similarity must be in (0, 1]")
    tokens = dict(staff_token) if isinstance(staff_token, Mapping) else None
    screens = dict(screen_token) if isinstance(screen_token, Mapping) else None
    if screen_token is not None:
        staff_values = tokens.values() if tokens is not None else [staff_token]
        for key in screens.values() if screens is not None else [screen_token]:
            if not isinstance(key, str) or len(key) < 24 or key in staff_values:
                raise ValueError("use a separate high-entropy screen token of at least 24 characters")
    if staff_authorize is None:
        configured = tokens.values() if tokens is not None else [staff_token]
        if any(not isinstance(token, str) or len(token) < 24 for token in configured):
            raise ValueError("use a high-entropy staff token of at least 24 characters")
    app = FastAPI(title="Edith voice", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    install_frontend(app, {"live": "Live Q&A", "battery": "Battery trial"})
    active_transfers = 0
    app.state.peak_active_uploads = 0
    write = BadgeWrites(store)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def authenticate_staff(authorization, event):
        kind, _, token = authorization.partition(" ")
        allowed = False
        if kind == "Bearer" and token:
            if staff_authorize is not None:
                allowed = staff_authorize(event, token)
            else:
                expected = tokens.get(event) if tokens is not None else staff_token
                allowed = expected is not None and hmac.compare_digest(token.encode(), expected.encode())
        if not allowed:
            raise HTTPException(401, "staff credential required")

    def authenticate_device(db, event, device, authorization, *, heartbeat=False):
        kind, _, token = authorization.partition(" ")
        if kind != "Bearer" or not store.device(db, event, device, token):
            raise HTTPException(401, "device credential required")
        # Keep presence alive for excluded units, but reject both new permits
        # and the final commit of an upload that raced an operator removal.
        if not heartbeat and not store.included(db, event, device):
            raise HTTPException(403, "badge excluded from Q&A")

    def get_session(db, sid):
        session = db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if session is None:
            raise HTTPException(404, "unknown session")
        return session

    def get_question(db, sid, device, question):
        return db.execute("SELECT * FROM questions WHERE session=? AND device=? AND id=?",
                          (sid, device, question)).fetchone()

    @app.post("/v1/events/{event}/sessions")
    def open_session(event: Identifier, body: SessionRequest, authorization: str = Header("")):
        authenticate_staff(authorization, event)
        with store.transaction(write=True) as db:
            existing = db.execute("SELECT * FROM sessions WHERE event=? AND operation=?",
                                  (event, body.operation)).fetchone()
            if existing:
                if (existing["room"] != body.room or bool(existing["instant"]) != body.instant or
                        existing["deadline"] != existing["opens"] + body.window_seconds or
                        existing["finish"] - existing["deadline"] != body.upload_grace_seconds):
                    raise HTTPException(409, "operation reused")
                return dict(existing)
            now = store.clock()
            if db.execute("SELECT 1 FROM sessions WHERE event=? AND room=? AND finish>?",
                          (event, body.room, now)).fetchone():
                raise HTTPException(409, "session still active")
            sid = secrets.token_urlsafe(18)
            deadline = now + body.window_seconds
            db.execute("""INSERT INTO sessions (id,event,room,opens,deadline,finish,operation,instant)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       (sid, event, body.room, now, deadline, deadline + body.upload_grace_seconds,
                        body.operation, body.instant))
            return dict(get_session(db, sid))

    @app.get("/v1/sessions/{sid}/recovery/{question}")
    def recovery(sid: Identifier, question: Identifier, response: Response, authorization: str = Header(""),
                 x_device: str = Header("")):
        # Reconcile a reboot without reserving upload capacity or reading audio.
        # An absent room in a control snapshot is never an expiry decision.
        with store.transaction() as db:
            session = get_session(db, sid)
            authenticate_device(db, session["event"], x_device, authorization)
            response.headers["Cache-Control"] = "no-store"
            row = db.execute("SELECT session,id,digest,received,shard FROM questions "
                             "WHERE session=? AND device=? AND id=?", (sid, x_device, question)).fetchone()
            return {"room": session["room"], "expired": session["finish"] <= store.clock(),
                    "receipt": receipt(row) if row else None}

    @app.post("/v1/sessions/{sid}/permits")
    async def permit(sid: Identifier, body: PermitRequest, authorization: str = Header(""),
                     x_device: str = Header("")):
        def admit(db):
            session = get_session(db, sid)
            authenticate_device(db, session["event"], x_device, authorization)
            existing = get_question(db, sid, x_device, body.question)
            if existing:
                return {"receipt": receipt(existing)}
            now = store.clock()
            if session["finish"] <= now:
                raise HTTPException(410, "session expired")
            db.execute("DELETE FROM leases WHERE expires<=?", (now,))
            lease = db.execute("SELECT token,expires FROM leases WHERE session=? AND device=? AND question=?",
                               (sid, x_device, body.question)).fetchone()
            if lease:
                return dict(lease)
            if db.execute("SELECT COUNT(*) FROM leases").fetchone()[0] >= store.lease_limit:
                raise HTTPException(429, "upload capacity reached", headers={"Retry-After": "1"})
            if body.started_at is not None and not session["opens"] <= body.started_at < session["deadline"]:
                raise HTTPException(422, "recording start outside session")
            if now >= session["deadline"] and body.started_at is None:
                raise HTTPException(410, "new recordings are closed")
            token = secrets.token_urlsafe(18)
            expires = min(now + LEASE_SECONDS, session["finish"])
            db.execute("INSERT INTO leases VALUES (?,?,?,?,?,NULL)",
                       (token, sid, x_device, body.question, expires))
            return {"token": token, "expires": expires}

        return await write(admit)

    @app.put("/v1/questions/{question}/audio")
    async def upload(question: Identifier, request: Request, x_session: Identifier = Header(),
                     authorization: str = Header(""), x_device: str = Header(""),
                     x_permit: str = Header(""), x_sha256: str = Header("")):
        nonlocal active_transfers
        # Bound replay streams alongside first-time uploads in the single active server.
        if active_transfers >= store.lease_limit:
            raise HTTPException(429, "upload capacity reached", headers={"Retry-After": "1"})
        # Receive and verify replay bytes too, so a changed body cannot masquerade as a retry.
        if not re.fullmatch(r"[0-9a-f]{64}", x_sha256):
            raise HTTPException(400, "X-SHA256 required")
        owner = secrets.token_urlsafe(18)

        def acquire(db):
            session = get_session(db, x_session)
            authenticate_device(db, session["event"], x_device, authorization)
            existing = get_question(db, x_session, x_device, question)
            if existing and existing["digest"] != x_sha256:
                raise HTTPException(409, "submission ID reused")
            if not existing:
                claim = db.execute("""UPDATE leases SET owner=? WHERE token=? AND session=?
                                      AND device=? AND question=? AND expires>? AND owner IS NULL""",
                                   (owner, x_permit, x_session, x_device, question, store.clock()))
                if not claim.rowcount:
                    raise HTTPException(409, "valid unused lease required")
                expiration = db.execute("SELECT expires FROM leases WHERE token=?", (x_permit,)).fetchone()
                return expiration["expires"]
            return None

        active_transfers += 1
        app.state.peak_active_uploads = max(app.state.peak_active_uploads, active_transfers)
        release = False
        try:
            expires = await write(acquire)
            release = expires is not None
            transfer_seconds = max(0, expires - store.clock()) if release else LEASE_SECONDS
            with tempfile.TemporaryFile() as temp:
                size = 0
                digest = hashlib.sha256()
                try:
                    async with asyncio.timeout(transfer_seconds):
                        async for chunk in request.stream():
                            size += len(chunk)
                            if size > MAX_BYTES:
                                raise HTTPException(413, "audio exceeds size limit")
                            temp.write(chunk)
                            digest.update(chunk)
                except TimeoutError:
                    raise HTTPException(408, "upload timed out") from None
                except ClientDisconnect:
                    raise HTTPException(400, "upload interrupted") from None
                if digest.hexdigest() != x_sha256:
                    raise HTTPException(422, "body digest mismatch")
                temp.seek(0)
                data = temp.read()
            try:
                if data.startswith(b"OggS"):
                    if codecs is None:
                        validate_opus(data)
                    else:
                        await asyncio.get_running_loop().run_in_executor(codecs, validate_opus, data)
                else:
                    validate_wav(data)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None

            def persist(db):
                session = get_session(db, x_session)
                authenticate_device(db, session["event"], x_device, authorization)
                existing = get_question(db, x_session, x_device, question)
                if existing:
                    if existing["digest"] != x_sha256:
                        raise HTTPException(409, "submission ID reused")
                    return receipt(existing)
                now = store.clock()
                valid = db.execute("SELECT 1 FROM leases WHERE token=? AND owner=? AND expires>?",
                                   (x_permit, owner, now)).fetchone()
                if not valid:
                    raise HTTPException(410, "lease expired")
                db.execute("""INSERT INTO questions (session,device,id,digest,audio,received,shard)
                              VALUES (?,?,?,?,?,?,?)""",
                           (x_session, x_device, question, x_sha256, data, now,
                            shard_for(session["event"], x_session, x_device, question)))
                db.execute("DELETE FROM leases WHERE token=?", (x_permit,))
                return receipt(get_question(db, x_session, x_device, question))

            result = await write(persist)
            release = False
            return result
        finally:
            active_transfers -= 1
            if release:
                def abandon(db):
                    db.execute("UPDATE leases SET owner=NULL WHERE token=? AND owner=?", (x_permit, owner))
                await write(abandon)

    @app.get("/v1/events/{event}/moderation")
    def moderation(event: Identifier, authorization: str = Header("")):
        authenticate_staff(authorization, event)
        with store.transaction() as db:
            return [dict(row) for row in db.execute("""
                SELECT q.session,q.device,q.id,q.state,q.transcript,q.alternative,q.approved_text,q.group_id,q.received,
                       q.audio IS NOT NULL AS has_audio
                FROM questions q JOIN sessions s ON s.id=q.session WHERE s.event=?
                ORDER BY q.received,q.session,q.device,q.id
                """, (event,))]

    @app.get("/v1/sessions/{sid}/questions/{device}/{question}/audio")
    def original(sid: Identifier, device: Identifier, question: Identifier,
                 authorization: str = Header("")):
        with store.transaction() as db:
            authenticate_staff(authorization, get_session(db, sid)['event'])
            row = get_question(db, sid, device, question)
            if not row or row["audio"] is None:
                raise HTTPException(404, "audio unavailable")
            media_type = "audio/ogg" if row["audio"].startswith(b"OggS") else "audio/wav"
            return Response(row["audio"], media_type=media_type,
                            headers={"Cache-Control": "no-store"})

    @app.post("/v1/sessions/{sid}/questions/{question}/review")
    def review(sid: Identifier, question: Identifier, body: ReviewRequest,
               authorization: str = Header("")):
        fields = body.model_dump()
        for optional in ("separate", "representative"):
            if fields[optional] is None:
                del fields[optional]
        payload = json.dumps([sid, question, fields], sort_keys=True)
        operation_digest = hashlib.sha256(payload.encode()).hexdigest()
        with store.transaction(write=True) as db:
            event = get_session(db, sid)["event"]
            authenticate_staff(authorization, event)
            existing = db.execute("SELECT body FROM reviews WHERE event=? AND operation=?",
                                  (event, body.operation)).fetchone()
            if existing:
                if existing["body"] != operation_digest:
                    raise HTTPException(409, "operation reused")
                return {"accepted": True}
            row = get_question(db, sid, body.device, question)
            if row is None or row["state"] not in ("review", "approved", "rejected"):
                raise HTTPException(409, "question unavailable for review")
            text = (body.text or row["transcript"] or "").strip()
            if body.decision == "approve" and not text:
                raise HTTPException(422, "approved question requires text")
            state = "approved" if body.decision == "approve" else "rejected"
            if body.representative is not None:
                if (state != "approved" or body.separate or not body.group
                        or row["state"] != "review" or text != (row["transcript"] or "").strip()):
                    raise HTTPException(409, "review this question again before grouping")
                members = db.execute("""SELECT group_id,approved_text,device,id FROM questions
                    WHERE session=? AND state='approved' AND group_id=? ORDER BY received,device,id""",
                                     (sid, body.group))
                canonical, _ = group_representatives(members).get(body.group, (None, 0))
                if canonical != body.representative or not compatible_question(text, canonical):
                    raise HTTPException(409, "published question changed or wording differs")
            group = (question_group(body.device, question) if body.separate
                     else body.group or wording_group(text))
            db.execute("""UPDATE questions SET state=?,approved_text=?,group_id=?
                          WHERE session=? AND device=? AND id=?""",
                       (state, text if state == "approved" else None, group, sid, body.device, question))
            db.execute("INSERT INTO reviews VALUES (?,?,?)", (event, body.operation, operation_digest))
            return {"accepted": True}

    @app.get("/v1/sessions/{sid}/questions/{device}/{question}/suggestion")
    def suggestion(sid: Identifier, device: Identifier, question: Identifier, response: Response,
                   authorization: str = Header("")):
        with store.transaction() as db:
            event = get_session(db, sid)["event"]
            authenticate_staff(authorization, event)
            row = get_question(db, sid, device, question)
            if not row or row["state"] != "review":
                raise HTTPException(404, "question awaiting review required")
            rows = db.execute("""
                SELECT group_id,approved_text,device,id FROM questions
                WHERE session=? AND state='approved'
                ORDER BY received,device,id
                """, (sid,))
            candidates = {group: text for group, (text, _) in group_representatives(rows).items()
                          if group and text}
            transcript = row["transcript"]
        response.headers["Cache-Control"] = "no-store"
        if not transcript or not candidates:
            return {"suggestion": None}
        return {"suggestion": suggest_group(embed, transcript, candidates, minimum_similarity)}

    @app.get("/v1/sessions/{sid}/dashboard")
    def dashboard(sid: Identifier, authorization: str = Header("")):
        with store.transaction() as db:
            session = get_session(db, sid)
            authenticate_staff(authorization, session["event"])
            rows = db.execute("""SELECT group_id,approved_text,device,id FROM questions
                                 WHERE session=? AND state='approved'
                                 ORDER BY received,device,id""", (sid,))
            return {"groups": approved_groups(rows, instant=session["instant"])}

    @app.get("/v1/sessions/{sid}/live")
    def live(sid: Identifier, view: Literal["stage", "board", "moderator", "speaker"] = "stage",
             authorization: str = Header(""), compact: bool = False):
        def authorize(event):
            if view != "stage" or screen_token is None:
                return authenticate_staff(authorization, event)
            expected = screens.get(event) if screens is not None else screen_token
            kind, _, token = authorization.partition(" ")
            if kind != "Bearer" or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
                raise HTTPException(401, "screen credential required")

        return stream(store, sid, view == "moderator", authorize, speaker=view == "speaker",
                      board=view == "board", compact=compact and view == "board")

    @app.get("/v1/events/{event}/presence")
    def presence(event: Identifier, authorization: str = Header("")):
        authenticate_staff(authorization, event)
        with store.transaction() as db:
            rows = db.execute("SELECT device,seen,sleep_until,expires FROM devices WHERE event=?",
                              (event,)).fetchall()
            # A heartbeat can commit while this request is waiting for the
            # store. Age the actual snapshot so a fresh report isn't in the future.
            now = store.clock()
        return {row["device"]: control_presence(row["seen"], row["sleep_until"], now)
                for row in rows if row["expires"] > now}

    @app.websocket("/v1/events/{event}/control")
    async def control(socket: WebSocket, event: str):
        device = socket.headers.get("x-device", "")
        auth = socket.headers.get("authorization", "")
        if not ID_PATTERN.fullmatch(event):
            await socket.close(code=1008)
            return

        async def snapshot(sleep_until=None):
            def update(db):
                authenticate_device(db, event, device, auth, heartbeat=True)
                now = store.clock()
                db.execute("UPDATE devices SET seen=?,sleep_until=? WHERE event=? AND device=?",
                           (now, sleep_until, event, device))
                sessions = [dict(row) for row in db.execute("""
                    SELECT id,room,opens,deadline,finish FROM sessions
                    WHERE event=? AND finish>? ORDER BY opens,id
                    """, (event, now))] if store.included(db, event, device) else []
                cursor = hashlib.sha256(json.dumps(sessions).encode()).hexdigest()
                return {"type": "snapshot", "version": 1, "cursor": cursor,
                        "sessions": sessions, "heartbeat_seconds": 5, "offline_seconds": OFFLINE_SECONDS}

            return await write(update)

        try:
            state = await snapshot()
            await socket.accept()
            await socket.send_json(state)
            while True:
                message = await asyncio.wait_for(socket.receive_json(), OFFLINE_SECONDS)
                if not isinstance(message, dict) or message.get("type") != "heartbeat":
                    await socket.close(code=1008)
                    break
                sleep = message.get("sleep_seconds")
                if sleep is not None and (type(sleep) is not int or not 1 <= sleep <= 3600):
                    await socket.close(code=1008)
                    break
                await socket.send_json(await snapshot(store.clock() + sleep if sleep else None))
        except WebSocketDisconnect:
            pass
        except (HTTPException, TimeoutError, ValueError):
            await socket.close(code=1008)

    return app
