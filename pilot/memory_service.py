
"""Private check-in and review on the local venue pilot."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from edith_venue.deps import Principal, require_operator_or_device
from edith_venue.errors import ApiError
from pilot.conversation import Conversations, suggestions
from pilot.followups import FollowUps, handbook, spreadsheet


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["status", "enable", "withdraw", "confirm", "dismiss", "delete", "export"]
    meeting: int = 0
    position: int = Field(0, ge=0, le=19)
    owner: Literal["me", "them", "unknown"] = "unknown"
    item: str = Field("", max_length=64)


class MemoryService:
    def __init__(self, stage, extract=suggestions):
        self.stage = stage
        self.path = Path(stage.settings.database_path)
        self.book = FollowUps(self.path.with_name("followups.sqlite3"), stage.settings.master_secret,
                              stage.event, stage.store.clock)
        self.live = stage.room.conversations = Conversations(stage.room, extract=extract)
        self.reviewed = set()
        self.next_cleanup = 0

    def directory(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            return dict(db.execute("""SELECT a.assignment_id,r.name FROM assignments a
                JOIN registrants r ON a.event_id=r.event_id AND a.registrant_id=r.registrant_id
                JOIN events e ON e.event_id=a.event_id
                WHERE a.event_id=? AND a.status='active' AND a.return_operation IS NULL
                AND a.credential_expires_at>? AND r.status='active' AND e.status!='finalised'
                AND r.networking_opt_in=1 AND r.consent_version=a.consent_version""",
                                   (self.stage.event, self.stage.store.clock())))

    async def refresh(self):
        if self.live.enabled:
            try:
                names = await asyncio.to_thread(self.directory)
            except sqlite3.Error:
                names = {}
            for user in self.live.enabled - names.keys():
                self.live.choice(user, False)
        if self.stage.room.clock() >= self.next_cleanup:
            self.next_cleanup = self.stage.room.clock() + 60
            await asyncio.to_thread(self.book.expire)
            self.reviewed = {i for i in self.reviewed if i[1] in self.live.drafts}

    def router(self):
        router = APIRouter()

        @router.post("/v1/events/{event_id}/memory")
        async def memory(body: Review, response: Response,
                         auth: Principal = Depends(require_operator_or_device)):
            response.headers["Cache-Control"] = "no-store"
            if auth.event_id != self.stage.event or auth.kind != "device" or not auth.assignment_id:
                raise ApiError(403, "private", "Use your current badge credential")
            user = auth.assignment_id
            live = self.live
            if body.action == "withdraw":
                live.choice(user, False)
                self.book.withdraw(user)
                return dict(enabled=False, suggestions=[], handbook=handbook([], {}))
            if body.action == "delete":
                self.book.delete(user, body.item)
            names = self.directory()
            if user not in names:
                live.choice(user, False)
                raise ApiError(409, "inactive", "Check the networking assignment")
            if body.action == "enable":
                if not self.stage.room.reader:
                    raise ApiError(409, "model", "Wait for local speech recognition")
                live.choice(user, True)
            if body.action in ("confirm", "dismiss"):
                draft = live.drafts.get(body.meeting)
                identity = user, body.meeting, body.position
                if (not draft or identity in self.reviewed or user not in draft[1]
                        or live.clock() >= draft[0] or body.position >= len(draft[2])
                        or not set(draft[1]) <= (names.keys() & live.enabled)):
                    raise ApiError(409, "expired", "Refresh your suggestions")
                peer = next(p for p in draft[1] if p != user)
                if body.action == "confirm":
                    self.book.save(user, peer, body.meeting, body.position,
                                   draft[2][body.position], body.owner)
                self.reviewed.add(identity)
            drafts = []
            for key, (end, pair, items) in live.drafts.items():
                if user in pair and set(pair) <= (names.keys() & live.enabled) and end > live.clock():
                    peer = next(p for p in pair if p != user)
                    drafts.extend(dict(item, meeting=key, position=i, contact=names[peer])
                                  for i, item in enumerate(items) if (user, key, i) not in self.reviewed)
            book = handbook(self.book.read(user), names)
            if body.action == "export":
                return dict(handbook=book, csv=spreadsheet(book))
            return dict(enabled=user in live.enabled, suggestions=drafts, handbook=book)
        return router
