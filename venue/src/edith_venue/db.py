"""SQLite (WAL) storage. One connection per request; writes use BEGIN IMMEDIATE."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

# Append new migrations; never edit an applied one. PRAGMA user_version tracks progress.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE events (
        event_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'finalised')),
        operator_token_hash TEXT NOT NULL UNIQUE,
        current_version INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );

    CREATE TABLE operations (
        scope TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        status_code INTEGER NOT NULL,
        response_json TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY (scope, operation_id)
    );

    CREATE TABLE registrants (
        event_id TEXT NOT NULL REFERENCES events (event_id),
        registrant_id TEXT NOT NULL,
        name TEXT NOT NULL,
        company TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT '',
        delivery_email TEXT NOT NULL,
        contact_email TEXT NOT NULL DEFAULT '',
        phone TEXT NOT NULL DEFAULT '',
        linkedin TEXT NOT NULL DEFAULT '',
        share_email INTEGER NOT NULL DEFAULT 0,
        share_phone INTEGER NOT NULL DEFAULT 0,
        share_linkedin INTEGER NOT NULL DEFAULT 0,
        networking_opt_in INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
        profile_json TEXT NOT NULL DEFAULT '{}',
        consent_version INTEGER NOT NULL DEFAULT 1,
        checked_in_at REAL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (event_id, registrant_id)
    );

    CREATE TABLE devices (
        device_id TEXT PRIMARY KEY,
        current_assignment_id TEXT
    );

    CREATE TABLE assignments (
        assignment_id TEXT PRIMARY KEY,
        event_id TEXT NOT NULL,
        registrant_id TEXT NOT NULL,
        device_id TEXT NOT NULL REFERENCES devices (device_id),
        status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'returned')),
        consent_version INTEGER NOT NULL,
        device_token_hash TEXT NOT NULL UNIQUE,
        issued_at REAL NOT NULL,
        credential_expires_at REAL NOT NULL,
        revoked_at REAL,
        revoke_reason TEXT,
        returned_at REAL,
        return_forced_reason TEXT,
        FOREIGN KEY (event_id, registrant_id) REFERENCES registrants (event_id, registrant_id)
    );
    CREATE UNIQUE INDEX assignments_one_active
        ON assignments (event_id, registrant_id) WHERE status = 'active';
    CREATE INDEX assignments_event ON assignments (event_id, status);

    CREATE TABLE encounters (
        event_id TEXT NOT NULL,
        encounter_id TEXT NOT NULL,
        party_low TEXT NOT NULL,
        party_high TEXT NOT NULL,
        conflict INTEGER NOT NULL DEFAULT 0,
        resolution TEXT CHECK (resolution IN ('release', 'reject')),
        resolved_at REAL,
        created_at REAL NOT NULL,
        PRIMARY KEY (event_id, encounter_id)
    );

    CREATE TABLE receipts (
        event_id TEXT NOT NULL,
        receipt_id TEXT NOT NULL,
        encounter_id TEXT NOT NULL,
        assignment_id TEXT NOT NULL,
        peer_assignment_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('approve', 'revoke')),
        consent_version INTEGER NOT NULL,
        share TEXT NOT NULL,
        mac TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('accepted', 'held')),
        submitted_by TEXT NOT NULL,
        received_at REAL NOT NULL,
        PRIMARY KEY (event_id, receipt_id)
    );
    CREATE INDEX receipts_encounter ON receipts (event_id, encounter_id);

    CREATE TABLE exports (
        event_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        export_json TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY (event_id, version)
    );

    CREATE TABLE delivery_jobs (
        delivery_key TEXT PRIMARY KEY,
        event_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        assignment_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL,
        lease_expires_at REAL,
        last_error TEXT,
        sent_at REAL
    );
    CREATE INDEX delivery_jobs_due ON delivery_jobs (event_id, status, next_attempt_at);

    CREATE TABLE test_inbox (
        delivery_key TEXT PRIMARY KEY,
        event_id TEXT NOT NULL,
        to_address TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        csv TEXT NOT NULL,
        created_at REAL NOT NULL
    );

    CREATE TABLE cloud_exports (
        event_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'done', 'failed')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL,
        lease_expires_at REAL,
        last_error TEXT,
        done_at REAL,
        PRIMARY KEY (event_id, version)
    );
    """,
    """
    ALTER TABLE assignments ADD COLUMN return_operation TEXT;
    ALTER TABLE assignments ADD COLUMN return_deadline REAL;
    """,
]


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    # FULL: an acknowledged receipt survives power loss, not only an application crash.
    conn.execute("PRAGMA synchronous = FULL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for index in range(current, len(MIGRATIONS)):
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _split(MIGRATIONS[index]):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {index + 1}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return len(MIGRATIONS)


def _split(script: str) -> list[str]:
    return [part.strip() for part in script.split(";") if part.strip()]


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
