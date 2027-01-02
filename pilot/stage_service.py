"""One optional, local venue stage. The USB trial never enables this service."""
import asyncio
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import time
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from edith_venue.deps import Principal, require_operator
from edith_venue.errors import ApiError
from pilot import questions, wireless, programme_import
from pilot.programme import Programme
from pilot.stage import Playback, Room, serve_badge


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["status", "open", "choose_live", "choose_board", "open_live", "open_board", "next", "mute", "close", "end_board", "preview", "programme", "begin", "extend", "finish"]
    text: str = ""
    name: str = ""
    day: str = ""
    offset: int = 0
    version: int = 0
    revision: int = 0
    after: str = Field(default="", max_length=128)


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
        self.programme = Programme(Path(settings.database_path).with_name("programme.sqlite3"), event) if settings else None
        self.room.speaker_action = self.speaker
        self.delivered = {}
        self.last_sync = 0
        self.last_peers = {}
        self.next_presence = 0
        self.memory = None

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
        stage = cls(settings, store, event, folder, Playback(output), os.getenv("EDITH_STAGE_MODEL"))
        if os.getenv("EDITH_STAGE_MEMORY") == "1":
            from pilot.memory_service import MemoryService
            if filename := os.getenv("EDITH_MEMORY_GGUF"):
                from pilot.evidence import EvidenceFilter
                stage.memory = MemoryService(stage, EvidenceFilter.load(filename))
            else:
                stage.memory = MemoryService(stage)
        from pilot.discovery import Discovery, History
        stage.room.discovery = Discovery(stage.room, History(
            settings.database_path, settings.master_secret, event, store.clock))
        return stage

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

    def networking(self):
        plan = self.programme
        return (plan and plan.running and plan.current["kind"] == "break"
                and "registration" not in plan.current["title"].lower()
                and plan.seconds_left(int(self.store.clock())) > 0
                and not self.room.open and time.monotonic() - self.seen < 6)

    async def discover(self, radios):
        from pilot.discovery import directory
        scout = self.room.discovery
        if not scout:
            return
        allowed = set()
        try:
            if radios and (self.networking() or scout.pending):
                allowed = (await asyncio.to_thread(directory, self)).keys() & radios.keys()
            scout.sync(allowed if self.networking() else set())
            await scout.flush(allowed)
        except sqlite3.Error:
            scout.sync(set())
            self.error = "Networking paused. Check local storage."

    async def refresh(self):
        while True:
            try:
                radios = await asyncio.to_thread(self.candidates)
                if self.memory:
                    await self.memory.refresh()
                self.error = ""
            except Exception:
                radios = None
                self.error = "Check the venue and signed badge profiles."
            self.eligible = radios is not None
            if radios is None and self.room.open:
                self.room.control("close", 0)
            radios = radios or {}
            if self.room.preference == "board":
                try:
                    self.refresh_names(await asyncio.to_thread(self.directory))
                except (ValueError, sqlite3.Error):
                    self.room.names = {}
            await self.discover(radios)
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

    def directory(self):
        names, owners = {}, {}
        with closing(sqlite3.connect(self.settings.database_path)) as conn:
            rows = conn.execute("""SELECT a.assignment_id,r.name FROM assignments a JOIN registrants r
                ON a.event_id=r.event_id AND a.registrant_id=r.registrant_id
                WHERE a.event_id=? AND a.status='active' AND a.return_operation IS NULL
                AND a.credential_expires_at>? AND r.status='active'""", (self.event, self.store.clock()))
            for owner, name in rows:
                code = owner[:8].upper()
                if code in names:
                    raise ValueError("Ambiguous badge code")
                names[code] = name
                owners[code] = owner
        return names, owners

    def refresh_names(self, directory):
        names, owners = directory
        self.room.names = {owner: names[code] for code, owner in owners.items()}

    def distribute(self, now):
        if not self.programme or not self.programme.state["version"]:
            return
        plan = self.programme
        version = plan.state["version"]
        rows = plan.packets(now)
        for user in set(self.delivered) - self.room.peers.keys():
            del self.delivered[user]
        for user, send in self.room.peers.items():
            cue = plan.cue(now, user)
            role = cue.split()[0]
            old = self.delivered.get(user)
            if not old or old[:2] != (send, version):
                for row in rows:
                    send(row)
                send("BEGAN" if plan.running else "PENDING")
            if not old or old != (send, version, role) or now % 20 == 0:
                send(cue)
            self.delivered[user] = (send, version, role)

    def sync_intake(self, now):
        left = self.programme.seconds_left(now) if self.programme else None
        self.room.intake(left is not None and left < 20)

    def control(self, action, revision):
        if not self.room.control(action, revision):
            return False
        if action in ("open", "open_live", "open_board") and self.programme:
            now = int(self.store.clock())
            try:
                self.programme.qa_handoff(now)
                self.sync_intake(now)
            except Exception:
                self.room.control("close", 0)
                raise
        return True

    def speaker(self, user, action, version):
        plan = self.programme
        if not plan or not plan.current or plan.current["owner"] != user or version != plan.state["version"]:
            return
        try:
            if action in ("begin", "finish"):
                if action == "finish" and self.room.pending_board:
                    self.room.tell(user, "RETRY")
                    return
                plan.act(action, version, int(self.store.clock()), user)
                if action == "finish" and self.room.open:
                    self.room.control("close", 0)
            elif plan.running and self.eligible and time.monotonic() - self.seen < 5:
                if action == "qa" and not self.room.open:
                    mode = self.room.preference
                    if mode == "board" and not self.room.peers.keys() <= self.room.names.keys():
                        self.room.tell(user, "RETRY")
                        return
                    self.control("open_" + mode, self.room.revision)
                elif action == "next" and self.room.answering:
                    self.room.control("next", self.room.revision)
        except (RuntimeError, ValueError, sqlite3.Error):
            self.room.tell(user, "RETRY")

    async def monitor(self):
        while True:
            if self.room.open and time.monotonic() - self.seen > 6:
                self.room.control("close", 0)
            self.room.tick()
            if self.store is not None and time.monotonic() >= self.next_presence:
                stamp = time.monotonic()
                self.next_presence = stamp + .5
                self.last_peers = {k: t for k, t in self.last_peers.items() if stamp-t < 15}
                self.last_peers.update(dict.fromkeys(self.room.peers, stamp))
                # Publish one immutable snapshot for the HTTP worker.
                self.store.stage_presence = (stamp, self.room.open, frozenset(self.room.peers),
                                             frozenset(self.last_peers))
            if self.programme:
                now = int(self.store.clock())
                if now != self.last_sync:
                    self.last_sync = now
                    self.sync_intake(now)
                    self.distribute(now)
            await asyncio.sleep(.05)

    async def load(self):
        from edith_voice.worker import local_model
        try:
            device = os.getenv("EDITH_STAGE_DEVICE", "cpu")
            slots = int(os.getenv("EDITH_STAGE_BATCH", "8" if device == "cuda" else "1"))
            if slots not in range(1, 17):
                raise ValueError("Choose one to sixteen slots")
            if device == "cuda" and os.getenv("EDITH_STAGE_COOLING") == "1":
                from threading import Event
                from edith_voice.cooling import Cooling
                self.room.cooling = (Cooling(0, 78, 68), Event())
            self.room.reader = await asyncio.to_thread(
                local_model, self.model, device=device, workers=slots, batch_size=slots)
            self.room.worker = asyncio.Semaphore(slots)
            if self.memory:
                for user in self.room.peers:
                    self.memory.live.attach(user)
        except Exception:
            self.room.reader = None
        finally:
            self.loading = False

    def start(self):
        self.background = [asyncio.create_task(self.refresh()), asyncio.create_task(self.monitor())]
        if self.model:
            self.background.append(asyncio.create_task(self.load()))

    async def shutdown(self):
        if self.room.cooling:
            self.room.cooling[1].set()
        if self.memory:
            self.memory.live.interrupt()
            self.memory.live.drafts.clear()
        self.room.control("close", 0)
        for task in self.background:
            task.cancel()
        await asyncio.gather(*self.background, return_exceptions=True)
        tasks = [t for _, t in self.tasks.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if hasattr(self.room.reader, "close"):
            await asyncio.to_thread(self.room.reader.close)

    def router(self):
        routes = APIRouter()
        if self.memory:
            routes.include_router(self.memory.router())

        @routes.post("/v1/events/{event_id}/stage")
        async def command(body: Command, response: Response, principal: Principal = Depends(require_operator)):
            if principal.event_id != self.event:
                raise ApiError(404, "unknown_stage", "Check event")
            response.headers["Cache-Control"] = "no-store"
            self.seen = time.monotonic()
            if body.action == "status" and body.after:
                await self.room.wait_for_change(body.after)
            if body.action in ("open", "open_live", "open_board") and not (self.eligible and self.room.peers):
                raise ApiError(409, "not_ready", "Connect a badge first")
            if body.action in ("open_board", "choose_board"):
                if not (self.room.reader or self.room.demo):
                    raise ApiError(409, "model", "Wait for local transcription")
                try:
                    self.refresh_names(await asyncio.to_thread(self.directory))
                except (ValueError, sqlite3.Error):
                    raise ApiError(409, "roster", "Check badge assignments") from None
                if body.action == "open_board" and not self.room.peers.keys() <= self.room.names.keys():
                    raise ApiError(409, "roster", "Check badge assignments")
            now = int(self.store.clock())
            plan = self.programme
            if body.action in ("preview", "programme"):
                if len(body.text) > 5600000 or len(body.name) > 255:
                    raise ApiError(413, "too_large", "Use a smaller document")
                try:
                    text = body.text.strip()
                    names, owners = await asyncio.to_thread(self.directory)
                    if body.action == "preview":
                        if body.name:
                            text = await asyncio.to_thread(programme_import.extract, body.name, text)
                        elif text.startswith(("https://", "evt-")) and "\n" not in text:
                            draft = await asyncio.to_thread(programme_import.luma_preview, text, names)
                            return dict(draft, version=plan.state["version"])
                    preview = programme_import.preview(text, names)
                    if body.action == "preview":
                        return dict(preview, version=plan.state["version"])
                    if body.version != plan.state["version"] or self.room.open:
                        raise ApiError(409, "schedule_changed", "Refresh the agenda")
                    plan.replace(body.day, body.offset, preview["rows"], owners)
                except ApiError:
                    raise
                except Exception:
                    raise ApiError(422, "invalid_agenda", "Check the timed sessions or paste text") from None
            elif body.action in ("begin", "finish", "extend"):
                if body.action == "finish" and self.room.pending_board:
                    raise ApiError(409, "questions_pending", "Wait for questions to finish")
                try:
                    plan.act(body.action, body.version, now)
                    if body.action == "finish" and self.room.open:
                        self.room.control("close", 0)
                except ValueError:
                    raise ApiError(409, "schedule_changed", "Refresh the agenda") from None
            elif body.action != "status":
                try:
                    action = body.action
                    # A card can arrive between the last screen update and End.
                    # Keep the final result visible until the host sees it.
                    if action == "end_board" and body.after and body.after != self.room.cursor():
                        action = "wrap_board"
                    accepted = self.control(action, body.revision)
                except Exception:
                    self.room.control("close", 0)
                    raise ApiError(503, "output_failed", "Check audio output") from None
                if not accepted:
                    raise ApiError(409, "old_action", "Room state changed")
            return dict(self.room.snapshot(), error=self.error, loading=self.loading, eligible=self.eligible,
                        programme=plan.snapshot(now))
        return routes
