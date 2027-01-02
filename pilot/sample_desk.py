
"""Disposable, local dashboard rehearsal. Never open a microphone or a badge port."""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json
from pathlib import Path
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, StrictBool

from edith_venue.deps import Principal, require_operator
from edith_venue.errors import ApiError, api_error_handler
from pilot.link import listener, LOCAL
from pilot.sidecar import wait_for_exit
from pilot.stage_service import StageService


EVENT = "sample"
QUESTIONS = (
    "What surprised you most when people tried the first prototype?",
    "Can the badges still work if the venue loses internet?",
    "How do you test battery life during a full day of talks?",
    "Can the badges still work if the venue loses internet?",
    "How would you adapt this for a multilingual audience?",
    "When can we try the next version?",
)
GUESTS = ("Maya Chen", "Idris Lee", "Nora Lim", "Ravi Singh", "Alex Tan", "Zara Wong")


class Silent:
    def start(self):
        pass

    flush = close = start


class Sample(StageService):
    def __init__(self, folder):
        super().__init__(SimpleNamespace(database_path=folder / "sample.db"),
                         SimpleNamespace(clock=time.time), EVENT, folder, Silent())
        self.eligible = True
        self.room.demo = True
        self.room.preference = "board"
        self.names = {f"{n:08X}": name for n, name in enumerate(GUESTS, 1)}
        self.arrivals = None
        for code in self.names:
            self.room.attach(code, lambda _: None)

    def directory(self):
        return self.names.copy(), {key: key for key in self.names}

    def start(self):
        self.background = [asyncio.create_task(self.monitor())]

    def control(self, action, revision):
        ok = super().control(action, revision)
        if ok and action in ("open", "open_board", "open_live"):
            if self.arrivals:
                self.arrivals.cancel()
            self.arrivals = asyncio.create_task(self.deal(action))
        return ok

    async def deal(self, action):
        for i, text in enumerate(QUESTIONS):
            await asyncio.sleep(1 if i == 0 else 2)
            if not self.room.open or self.room.held or not self.room.peers:
                break
            users = list(self.room.peers)
            user = users[i % len(users)]
            if action == "open_live":
                if not self.room.live and not self.room.answering:
                    self.room.receive(user, f"JOIN {i+1}".encode())
                continue
            self.room.post_card(user, text, text.casefold())

    async def shutdown(self):
        if self.arrivals:
            self.arrivals.cancel()
            await asyncio.gather(self.arrivals, return_exceptions=True)
        await super().shutdown()


class Participation(BaseModel):
    included: StrictBool


def sample_app(folder, token):
    stage = Sample(folder)

    @asynccontextmanager
    async def lifespan(app):
        stage.start()
        try:
            yield
        finally:
            await stage.shutdown()

    app = FastAPI(lifespan=lifespan, openapi_url=None)

    async def authorize(event_id: str, authorization: str = Header("")):
        if event_id != EVENT or not hmac.compare_digest(authorization.encode(), b"Bearer " + token.encode()):
            raise HTTPException(403)
        return Principal("operator", EVENT)

    app.dependency_overrides[require_operator] = authorize

    app.add_exception_handler(ApiError, api_error_handler)

    app.include_router(stage.router(), prefix="/venue")
    path = "/venue/v1/events/{event_id}/fleet"

    @app.get(path, dependencies=[Depends(authorize)])
    async def fleet():
        badges = [dict(control=code, code=code, name=name, included=code in stage.room.peers,
                       voice="online", link="online", firmware="Demo", age=0, transport=None,
                       mv=None, charging=None, storage=None) for code, name in stage.names.items()]
        return dict(stage=True, wired=False, available=[], sessions=[], monitor=True, name="Sample event",
                    status="active", open_rooms=int(stage.room.open), badges=badges)

    @app.put(path + "/{code}", dependencies=[Depends(authorize)])
    async def change(code: str, edit: Participation):
        if code not in stage.names:
            raise HTTPException(404)
        if edit.included and code not in stage.room.peers:
            stage.room.attach(code, lambda _: None)
        elif not edit.included:
            stage.room.detach(code)
        return {"included": edit.included}

    return app


def serve():
    if sys.stdin.readline().strip() != "start":
        return
    token = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory(prefix="edith-sample-") as temp:
        config = uvicorn.Config(sample_app(Path(temp), token), proxy_headers=False, access_log=False,
                                log_level="error", use_colors=False)
        with listener(config, LOCAL, 0) as port:
            print(json.dumps(dict(event=EVENT, token=token, url=f"http://{LOCAL}:{port}")), flush=True)
            wait_for_exit()


if __name__ == "__main__":
    serve()
