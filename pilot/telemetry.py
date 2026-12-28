"""Optional, local mirror of the latest verified report per Kube32 worker."""
from contextlib import closing
from pathlib import Path
import sqlite3
from threading import Lock


FILE = "fleet.sqlite3"


class Mirror:
    """One WAL writer shared by all the USB or wireless monitor threads."""

    def __init__(self, directory: Path, transport: str):
        directory = directory.resolve()
        path = directory / FILE
        if (directory.is_relative_to(Path(__file__).resolve().parents[1]) or
                path.resolve().parent != directory or transport not in ("usb", "wifi")):
            raise ValueError("Use the private pilot data directory")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.transport = transport
        self.lock = Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=.25)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS latest (
                    worker TEXT PRIMARY KEY, observed REAL, transport TEXT, rest INTEGER,
                    version TEXT, mv INTEGER, charging INTEGER, storage INTEGER
                )
            """)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()

    def record(self, name, observed, health, rest):
        with self.lock, self.db:
            self.db.execute("""
                INSERT INTO latest VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(worker) DO UPDATE SET
                    observed=excluded.observed, transport=excluded.transport, rest=excluded.rest,
                    version=excluded.version, mv=excluded.mv, charging=excluded.charging,
                    storage=excluded.storage
                WHERE excluded.observed > latest.observed
            """, (name, observed, self.transport, rest, health.version, health.mv,
                  health.charging, health.storage))


def latest(directory: Path, now: float):
    directory = directory.resolve()
    path = directory / FILE
    if path.resolve().parent != directory or not path.is_file():
        return None
    # No credentials, device connections, writes or Kube32 calls on a page refresh.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.25)) as db:
        db.row_factory = sqlite3.Row
        return {r["worker"]: r for r in db.execute(
            "SELECT * FROM latest WHERE observed BETWEEN ? AND ?", (now - 86400, now))}
