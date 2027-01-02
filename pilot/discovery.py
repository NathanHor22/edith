"""Short-lived BLE aliases. A reciprocal sighting is never a verified meeting."""
from contextlib import closing
from pathlib import Path
import hashlib
import secrets
import sqlite3

from pilot.followups import FollowUps


def directory(stage):
    with closing(sqlite3.connect(stage.settings.database_path, timeout=1)) as db:
        return dict(db.execute("""SELECT a.assignment_id,r.name FROM assignments a
            JOIN registrants r ON a.event_id=r.event_id AND a.registrant_id=r.registrant_id
            JOIN events e ON e.event_id=a.event_id
            WHERE a.event_id=? AND a.status='active' AND a.return_operation IS NULL
            AND a.credential_expires_at>? AND r.status='active' AND e.status!='finalised'
            AND r.networking_opt_in=1 AND r.consent_version=a.consent_version""",
                               (stage.event, stage.store.clock())))


class History:
    """Only store event-scoped pseudonyms. No raw ads, names or audio."""
    def __init__(self, path, secret, event, clock):
        self.book = FollowUps(Path(path).with_name("proximity.sqlite3"), secret, event, clock)
        with closing(self.book.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS nearby(
                a BLOB, b BLOB, first INTEGER, last INTEGER, PRIMARY KEY(a,b))""")

    def save(self, pairs):
        now = int(self.book.clock())
        rows = [(*sorted(map(self.book.tag, pair)), now, now) for pair in pairs]
        with closing(self.book.connect()) as db, db:
            db.execute("BEGIN")
            db.execute("DELETE FROM nearby WHERE last<=?", (now-7*86400,))
            db.executemany("""INSERT INTO nearby VALUES(?,?,?,?)
                ON CONFLICT(a,b) DO UPDATE SET last=max(last,excluded.last)""", rows)

    def withdraw(self, user):
        key = self.book.tag(user)
        with closing(self.book.connect()) as db:
            db.execute("DELETE FROM nearby WHERE a=? OR b=?", (key, key))

    def read(self, user, names):
        if user not in names:
            return []
        tags = {self.book.tag(k): v for k, v in names.items() if k != user}
        key = self.book.tag(user)
        with closing(self.book.connect()) as db:
            rows = db.execute("""SELECT a,b,first,last FROM nearby
                WHERE (a=? OR b=?) AND last>? ORDER BY last DESC""",
                              (key, key, self.book.clock()-7*86400))
            return [dict(name=tags[other], first=first, last=last)
                    for a, b, first, last in rows if (other := b if a == key else a) in tags]


class Discovery:
    """Single event loop. Bound state by connected wearers, not all possible pairs."""
    def __init__(self, room, history):
        self.room, self.history = room, history
        self.tokens, self.users, self.renew = {}, {}, {}
        self.observed, self.runs, self.pending = {}, {}, set()
        self.excluded = set()
        self.rotate = 0
        self.next_flush = 0
        self.valid_until = 0

    def disconnect(self, user):
        if user in self.tokens:
            self.users.pop(self.tokens.pop(user))
            self.renew.pop(user)
            self.room.tell(user, "REST")
        self.reset(user)

    def reset(self, user):
        previous = self.observed.pop(user, None)
        self.runs.pop(user, None)
        if previous:
            peer = previous[0]
            if self.runs.get(peer, (None,))[0] == user:
                self.runs.pop(peer)
            if self.observed.get(peer, (None,))[0] == user:
                self.observed.pop(peer)

    def sync(self, allowed):
        now = self.room.clock()
        active = (self.room.peers.keys() & allowed) - self.excluded if not self.room.open else set()
        self.valid_until = now + 4
        rotate = now >= self.rotate
        if rotate:
            self.rotate = now + 120
        for user in list(self.tokens):
            if rotate or user not in active:
                self.disconnect(user)
        for user in active:
            if user not in self.tokens:
                token = secrets.token_bytes(8)
                while token in self.users:
                    token = secrets.token_bytes(8)
                self.tokens[user] = token
                self.users[token] = user
                self.renew[user] = 0
            if now >= self.renew[user]:
                self.room.tell(user, "SCOUT " + self.tokens[user].hex())
                self.renew[user] = now + 5

    def receive(self, user, msg):
        now = self.room.clock()
        if (self.room.open or now >= self.valid_until or len(msg) != 20 or
                msg[:4] != b"NEAR" or self.tokens.get(user) != msg[4:12]):
            return
        peer = self.users.get(msg[12:])
        if not peer or peer == user or now - self.observed.get(user, (None, -10))[1] < 4:
            return
        prev = self.observed.get(user)
        if prev and prev[0] != peer:
            self.reset(user)
        self.observed[user] = peer, now
        other, last = self.observed.get(peer, (None, -10))
        if other != user or now-last > 6:
            return
        # Both wearers must contribute a fresh sample to every interval.
        pair = tuple(sorted((user, peer)))
        a, b = pair
        run = self.runs.get(a)
        if not run or run[0] != b or now-run[2] > 11:
            run = b, now, -10, 0
        if last <= run[2] or now-run[2] < 4:
            return
        self.runs[a] = b, run[1], now, run[3]+1
        if run[3] == 2:
            # Only an already provisioned shortlist can resolve this one-use hint.
            # A fresh nonce prevents tracking a peer across other badges.
            for wearer, candidate in ((a, b), (b, a)):
                nonce = secrets.token_hex(8)
                digest = hashlib.sha256((nonce + candidate).encode()).hexdigest()[:32]
                self.room.tell(wearer, f"HINT {nonce}{digest}")
        if now-run[1] >= 30 and run[3]+1 >= 6:
            self.pending.add(pair)

    async def flush(self, eligible):
        import asyncio
        now = self.room.clock()
        pairs = {pair for pair in self.pending if all(k in eligible for k in pair)}
        self.pending.clear()
        if not pairs and now < self.next_flush:
            return
        try:
            await asyncio.to_thread(self.history.save, pairs)
        except sqlite3.Error:
            self.pending.update(pairs)
            raise
        self.next_flush = now + 3600
