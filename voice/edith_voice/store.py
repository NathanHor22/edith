import hashlib
import secrets
import sqlite3
import time
from threading import RLock
from contextlib import contextmanager
from pathlib import Path

SHARDS = 5
OFFLINE_SECONDS = 15


def control_presence(seen, sleep_until, now):
    if sleep_until is not None and sleep_until > now:
        return "sleeping"
    if seen is not None and 0 <= now - seen < OFFLINE_SECONDS:
        return "online"
    return "offline"


class VoiceStore:
    def __init__(self, path, *, lease_limit=25, clock=time.time):
        if not 1 <= lease_limit <= 25:
            raise ValueError("lease_limit must be between 1 and 25")
        self.path = Path(path)
        self.clock = clock
        self.lease_limit = lease_limit
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._db = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA secure_delete=ON")
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS devices (
                    event TEXT, device TEXT, digest TEXT, expires REAL,
                    seen REAL, sleep_until REAL, PRIMARY KEY(event, device)
                );
                CREATE TABLE IF NOT EXISTS qa_exclusions (
                    event TEXT NOT NULL, device TEXT NOT NULL, PRIMARY KEY(event, device)
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, event TEXT NOT NULL, room TEXT NOT NULL,
                    opens REAL NOT NULL, deadline REAL NOT NULL, finish REAL NOT NULL,
                    operation TEXT NOT NULL, instant INTEGER NOT NULL DEFAULT 0, UNIQUE(event, operation)
                );
                CREATE TABLE IF NOT EXISTS leases (
                    token TEXT PRIMARY KEY, session TEXT NOT NULL, device TEXT NOT NULL,
                    question TEXT NOT NULL, expires REAL NOT NULL, owner TEXT,
                    UNIQUE(session, device, question)
                );
                CREATE TABLE IF NOT EXISTS questions (
                    session TEXT NOT NULL, device TEXT NOT NULL, id TEXT NOT NULL,
                    digest TEXT NOT NULL, audio BLOB, received REAL NOT NULL,
                    shard INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
                    work_token TEXT, work_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
                    transcript TEXT, approved_text TEXT, group_id TEXT, alternative TEXT, preview TEXT,
                    PRIMARY KEY(session, device, id)
                );
                CREATE INDEX IF NOT EXISTS queue ON questions(shard, state, received);
                CREATE INDEX IF NOT EXISTS work_ready ON questions(state, work_until, shard);
                CREATE TABLE IF NOT EXISTS reviews (
                    event TEXT, operation TEXT, body TEXT, PRIMARY KEY(event, operation)
                );
            """)
        with self.transaction(write=True) as db:
            if "instant" not in {row["name"] for row in db.execute("PRAGMA table_info(sessions)")}:
                # Previously private drafts must stay private across an upgrade.
                db.execute("ALTER TABLE sessions ADD COLUMN instant INTEGER NOT NULL DEFAULT 0")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(questions)")}
            if "alternative" not in columns:
                db.execute("ALTER TABLE questions ADD COLUMN alternative TEXT")
            if "preview" not in columns:
                db.execute("ALTER TABLE questions ADD COLUMN preview TEXT")

    @contextmanager
    def transaction(self, *, write=False):
        with self._lock, self._db:
            if write:
                self._db.execute("BEGIN IMMEDIATE")
            yield self._db

    def close(self):
        with self._lock:
            self._db.close()

    def board_activity(self, sid):
        # Only the operator's USB desk has device-side recording feedback.
        return {}

    def board_names(self, db, sid, event):
        # A standalone voice worker has no roster. Never use device IDs as labels.
        return None

    def register_device(self, event, device, token, expires):
        if len(token) < 24:
            raise ValueError("use a high-entropy token of at least 24 characters")
        with self.transaction(write=True) as db:
            db.execute("INSERT OR REPLACE INTO devices VALUES (?,?,?,?,NULL,NULL)",
                       (event, device, token_digest(token), expires))

    def revoke_device(self, event, device):
        with self.transaction(write=True) as db:
            db.execute("DELETE FROM devices WHERE event=? AND device=?", (event, device))

    def device(self, db, event, device, token):
        row = db.execute("SELECT * FROM devices WHERE event=? AND device=?",
                         (event, device)).fetchone()
        return (row is not None and row["expires"] > self.clock()
                and secrets.compare_digest(row["digest"], token_digest(token)))

    @staticmethod
    def included(db, event, device):
        return db.execute("SELECT 1 FROM qa_exclusions WHERE event=? AND device=?",
                          (event, device)).fetchone() is None

    def purge(self, *, audio_ttl=7 * 86400, record_ttl=30 * 86400):
        with self.transaction(write=True) as db:
            now = self.clock()
            db.execute("DELETE FROM leases WHERE expires<=?", (now,))
            db.execute("DELETE FROM questions WHERE received<=?", (now - record_ttl,))
            db.execute("""UPDATE questions SET audio=NULL, preview=NULL, work_token=NULL, work_until=NULL,
                          state=CASE WHEN state IN ('queued','working') THEN 'expired' ELSE state END
                          WHERE audio IS NOT NULL AND received<=?""", (now - audio_ttl,))
            db.execute("""DELETE FROM sessions WHERE finish<=?
                          AND NOT EXISTS (SELECT 1 FROM questions WHERE session=sessions.id)""",
                       (now - record_ttl,))
            db.execute("DELETE FROM devices WHERE expires<=?", (now,))
            db.execute("DELETE FROM reviews WHERE NOT EXISTS (SELECT 1 FROM sessions WHERE event=reviews.event)")


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def shard_for(event, session, device, question):
    # Two badges may legitimately use the same local sequence number.
    return int(token_digest(f"{event}/{session}/{device}/{question}")[:8], 16) % SHARDS


def receipt(row):
    return {"session": row["session"], "id": row["id"], "sha256": row["digest"],
            "received": row["received"], "shard": row["shard"]}
