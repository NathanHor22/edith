"""One optional, local venue stage. The USB trial never enables this service."""
import asyncio
import os
from pathlib import Path
import time
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

from edith_venue.deps import Principal, require_operator
from edith_venue.errors import ApiError
from pilot import questions, wireless
from pilot.stage import Playback, Room, serve_badge


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["status", "open", "next", "mute", "close"]
    revision: int = 0


class StageService:
    def __init__(self, settings, store, event, folder, output, model=None):
        self.settings, self.store = settings, store
        self.event, self.folder, self.model = event, Path(folder), model
        self.room = Room(output)
        self.tasks = {}
        self.background = []
        self.seen = 0
        self.error = ""
        self.loading = bool(model)
        self.eligible = False

    @classmethod
    def configured(cls, settings, store):
        event = os.environ.get("EDITH_STAGE_EVENT")
        if not event:
            return None
        folder = Path(os.environ["EDITH_STAGE_PROFILES"]).resolve(strict=True)
        if not folder.is_dir() or folder.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Use a private profile folder outside the checkout")
        output = os.environ.get("EDITH_STAGE_OUTPUT") or None
        if output and output.isdecimal():
            output = int(output)
        return cls(settings, store, event, folder, Playback(output), os.getenv("EDITH_STAGE_MODEL"))

    def candidates(self):
        event, badges, sessions, now = self.store.fleet_snapshot(self.event)
        if not event or event["status"] == "finalised" or sessions:
            return None
        issued = {r["device_id"]: r for r in badges if r["included"] and
                  not r["return_operation"] and r["credential_expires_at"] > now}
        radios = {}
        for path in self.folder.glob("edith-*.wifi"):
            _, link, key = wireless.Link.read(path, self.settings.master_secret)
            badge = issued.get(link.device)
            if badge and not link.rest and (not link.expires or link.expires > now):
                user = badge["assignment_id"]
                radios[user] = questions.Radio(link, user, key, int(badge["credential_expires_at"]))
        return radios

    async def refresh(self):
        while True:
            try:
                radios = await asyncio.to_thread(self.candidates)
                self.error = ""
            except Exception:
                radios = None
                self.error = "Check the venue and signed badge profiles."
            self.eligible = radios is not None
            if radios is None and self.room.open:
                self.room.control("close", 0)
            radios = radios or {}
            removed = []
            for user, (radio, task) in list(self.tasks.items()):
                if task.done() or radios.get(user) != radio:
                    task.cancel()
                    removed.append(task)
                    del self.tasks[user]
            await asyncio.gather(*removed, return_exceptions=True)
            for user, radio in radios.items():
                if user not in self.tasks:
                    self.tasks[user] = radio, asyncio.create_task(serve_badge(self.room, radio))
            await asyncio.sleep(1)

    async def monitor(self):
        while True:
            if self.room.open and time.monotonic() - self.seen > 6:
                self.room.control("close", 0)
            self.room.tick()
            await asyncio.sleep(.05)

    async def load(self):
        from edith_voice.worker import LocalWhisper
        try:
            self.room.reader = await asyncio.to_thread(
                LocalWhisper, self.model, device=os.getenv("EDITH_STAGE_DEVICE", "cpu"))
        except Exception:
            self.room.reader = None
        finally:
            self.loading = False

    def start(self):
        self.background = [asyncio.create_task(self.refresh()), asyncio.create_task(self.monitor())]
        if self.model:
            self.background.append(asyncio.create_task(self.load()))

    async def shutdown(self):
        self.room.control("close", 0)
        for task in self.background:
            task.cancel()
        await asyncio.gather(*self.background, return_exceptions=True)
        tasks = [t for _, t in self.tasks.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def router(self):
        routes = APIRouter()

        @routes.post("/v1/events/{event_id}/stage")
        async def command(body: Command, response: Response, principal: Principal = Depends(require_operator)):
            if principal.event_id != self.event:
                raise ApiError(404, "unknown_stage", "Check event")
            response.headers["Cache-Control"] = "no-store"
            self.seen = time.monotonic()
            if body.action == "open" and not (self.eligible and self.room.peers):
                raise ApiError(409, "not_ready", "Connect a badge first")
            if body.action != "status":
                try:
                    accepted = self.room.control(body.action, body.revision)
                except Exception:
                    self.room.control("close", 0)
                    raise ApiError(503, "output_failed", "Check audio output") from None
                if not accepted:
                    raise ApiError(409, "old_action", "Room state changed")
            return dict(self.room.snapshot(), error=self.error, loading=self.loading)
        return routes
