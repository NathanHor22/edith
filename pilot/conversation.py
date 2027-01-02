
"""Volatile two-badge meeting state, confined to the venue event loop."""
from array import array
import asyncio
from dataclasses import dataclass, field
import re
import secrets
import sys
import unicodedata

from pilot.note_summary import ACTION, highlights
from pilot.stage import FRAME, transcribe


def evidence_key(words):
    return " ".join(unicodedata.normalize("NFC", words).casefold().split()).rstrip(".!\u3002\uff01")


def suggestions(text):
    """A single mono stream provides no evidence about the speaker's identity."""
    seen = set()
    for item in highlights(" ".join(text.split())):
        words = item["words"]
        if (len(words) > 240 or len(words) < 4 or
                re.search(r'\b(?:he|she|they|said|heard|told|katanya|dia)\b|他说|她说|["“”]', words, re.I)):
            continue
        if item["kind"] == "promise" and not ACTION.search(words):
            continue
        # Quoted promises and cancellations should not survive as next steps.
        if re.search(r"\b(?:seandainya|sekiranya|belum|barangkali|suppose|would|could|"
                     r"hypothetically|instead|cancel|forgot|says|heard|asked|tanya|kata)\b"
                     r"|\u5982\u679c|\u53ef\u80fd|\u8bf4|\u5047\u5982|\u6682\u65f6|\u4e0d\u8981", words, re.I):
            continue
        key = evidence_key(words)
        if key not in seen:
            seen.add(key)
            yield dict(item, owner="unknown")


def grounded(extract, text):
    """Any optional reviewer may only select from verbatim candidate evidence."""
    candidates = list(suggestions(text))
    if extract is suggestions:
        return candidates
    selected = list(extract(text))
    return [item for item in candidates if item in selected]


@dataclass
class Meeting:
    pair: tuple
    key: int
    start: float
    lit: dict = field(default_factory=dict)
    saved: set = field(default_factory=set)
    last_lease: float = 0
    active: bool = False
    finished: bool = False
    audio: bytearray = field(default_factory=bytearray)
    voiced: int = 0
    silence: int = 0
    frames: int = 0
    jobs: set = field(default_factory=set)
    items: list = field(default_factory=list)
    lead: bytearray = field(default_factory=bytearray)


class Conversations:
    """Device identities come only from authenticated, currently issued sockets.

    A reciprocal signed introduction, two event choices, and two visible
    indicators are required. No API or operator command can grant a mic.
    """
    def __init__(self, room, *, capacity=2, extract=suggestions):
        self.room, self.clock = room, room.clock
        self.capacity = capacity
        self.extract = extract
        self.review_worker = asyncio.Lock()
        self.enabled = set()
        self.pending, self.by_user, self.sessions, self.drafts = {}, {}, {}, {}
        self.used = set()
        self.inflight = set()
        self.next_key = secrets.randbelow(2**31) + 1

    def choice(self, user, enabled):
        if enabled:
            self.enabled.add(user)
            self.attach(user)
        else:
            self.enabled.discard(user)
            self.disconnect(user)
            self.room.tell(user, "MEMOFF")
            for key, (_, pair, _) in list(self.drafts.items()):
                if user in pair:
                    del self.drafts[key]
            for s in list(self.sessions.values()):
                if user in s.pair:
                    self.drop(s)

    def attach(self, user):
        if user in self.enabled and self.room.reader and not self.room.open:
            self.room.tell(user, "MEMREADY")

    def disconnect(self, user):
        for who, (peer, _, _) in list(self.pending.items()):
            if user in (who, peer):
                del self.pending[who]
        if user in self.by_user:
            self.drop(self.by_user[user])

    def interrupt(self):
        self.pending.clear()
        for s in list(self.sessions.values()):
            self.drop(s)

    def link(self, user, peer, proof):
        now = self.clock()
        if (user == peer or proof in self.used or self.room.open or not self.room.reader or
                any(p not in self.enabled or p not in self.room.peers or p in self.by_user
                    for p in (user, peer))):
            return
        other = self.pending.get(peer)
        if not other or other[:2] != (user, proof) or now >= other[2]:
            self.pending[user] = (peer, proof, now + 4)
            return
        self.pending.pop(user, None)
        self.pending.pop(peer)
        self.used.add(proof)
        if (len(self.sessions) >= self.capacity or len(self.inflight) >= 2*self.capacity
                or self.next_key >= 2**32):
            return
        pair = tuple(sorted((user, peer)))
        s = Meeting(pair, self.next_key, now)
        self.next_key += 1
        self.sessions[s.key] = s
        for p in pair:
            self.by_user[p] = s
            self.room.tell(p, f"LIGHT {s.key}")

    def release(self, s):
        for p in s.pair:
            if self.by_user.get(p) is s:
                del self.by_user[p]
                self.room.tell(p, f"DARK {s.key}")

    def drop(self, s):
        self.sessions.pop(s.key, None)
        self.release(s)
        s.audio.clear()
        s.lead.clear()
        s.items.clear()
        # A running native inference may finish. No late result can be used.

    def finish(self, s):
        if len(s.saved) != 2 or self.clock() - s.start < 25:
            self.drop(s)
            return
        self.release(s)
        s.finished = True
        self.segment(s)
        self.present(s)

    def present(self, s):
        if s.finished and not s.jobs and self.sessions.pop(s.key, None) is s and s.items:
            self.drafts[s.key] = (self.clock() + 1800, s.pair, list(s.items))
            s.items.clear()

    def valid(self, s, now):
        return (now < s.start + 180 and not self.room.open and all(
            now - s.lit.get(p, s.start) < 1.5 and p in self.enabled and p in self.room.peers
            for p in s.pair))

    def tick(self):
        now = self.clock()
        for p, (_, _, end) in list(self.pending.items()):
            if now >= end:
                del self.pending[p]
        for key, (end, _, _) in list(self.drafts.items()):
            if now >= end:
                del self.drafts[key]
        for s in list(self.sessions.values()):
            if s.finished:
                if now >= s.start + 210:
                    self.drop(s)
            elif not self.valid(s, now):
                if now >= s.start + 180 and len(s.saved) == 2:
                    self.finish(s)
                else:
                    self.drop(s)
            elif s.active and now - s.last_lease >= .45:
                self.room.tell(s.pair[0], f"LEASE {s.key}")
                s.last_lease = now

    def receive(self, user, msg):
        if m := re.fullmatch(rb"PAIRED ([0-9a-f]{32}) ([0-9a-f]{32})", msg):
            self.link(user, m[1].decode(), m[2].decode())
            return True
        s = self.by_user.get(user)
        now = self.clock()
        if len(msg) == FRAME + 5 and msg[:1] == b"M":
            if (s and s.active and user == s.pair[0] and self.valid(s, now)
                    and s.key == int.from_bytes(msg[1:5], "big")):
                self.frame(s, msg[5:])
            return True
        m = re.fullmatch(rb"(LIT|SAVED|DROP|END) ([0-9]{1,10})", msg)
        if not m:
            return False
        if not s or int(m[2]) != s.key:
            return True
        if m[1] == b"DROP" or not self.valid(s, now):
            self.drop(s)
        elif m[1] == b"END":
            self.finish(s)
        elif m[1] == b"SAVED":
            s.saved.add(user)
        else:
            s.lit[user] = now
            if len(s.lit) == 2 and not s.active:
                s.active = True
                s.last_lease = now
                self.room.tell(s.pair[0], f"LISTEN {s.key}")
        return True

    def frame(self, s, pcm):
        # Energy gate only. Never infer identity from level or capture device.
        s.frames += 1
        if s.frames > 50 * (self.clock() - s.start) + 50:
            self.drop(s)
            return
        data = array("h", pcm)
        if sys.byteorder != "little":
            data.byteswap()
        loud = sum(x*x for x in data) > len(data) * 350**2
        # Keep only the last 160 ms while waiting for speech. This protects
        # quiet consonants at onset without retaining the preceding silence.
        if not loud and not s.audio:
            s.lead.extend(pcm)
            del s.lead[:-8*FRAME]
            return
        if loud:
            if not s.audio:
                s.audio.extend(s.lead)
                s.lead.clear()
            s.voiced += 1
            s.silence = 0
        else:
            s.silence += 1
        if loud or s.audio:
            s.audio.extend(pcm)
        if s.silence >= 25 or len(s.audio) >= 500 * FRAME:
            self.segment(s)

    def segment(self, s):
        s.lead.clear()
        if s.voiced >= 15:
            if len(s.jobs) >= 2 or len(self.inflight) >= 2*self.capacity:
                self.drop(s)
                return
            job = asyncio.create_task(self.process(s, s.audio))
            s.jobs.add(job)
            self.inflight.add(job)
            job.add_done_callback(self.inflight.discard)
        else:
            s.audio.clear()
        s.audio = bytearray()
        s.silence = s.voiced = 0

    async def process(self, s, audio):
        try:
            async with self.room.worker:
                if s.key not in self.sessions:
                    return
                if not await self.room.can_decode() or s.key not in self.sessions:
                    self.drop(s)
                    return
                text = await asyncio.to_thread(transcribe, self.room.reader, audio)
                audio.clear()
                if s.key not in self.sessions:
                    return
            async with self.review_worker:
                if s.key not in self.sessions:
                    return
                items = await asyncio.to_thread(grounded, self.extract, text)
                if s.key in self.sessions:
                    for item in items:
                        if len(s.items) < 20 and all(evidence_key(prior["words"]) != evidence_key(item["words"])
                                                   for prior in s.items):
                            s.items.append(item)
        except Exception:
            self.drop(s)
        finally:
            audio.clear()
            s.jobs.discard(asyncio.current_task())
            self.present(s)
