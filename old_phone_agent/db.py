"""SQLite schema and connection helpers.

Every request and every worker step opens its own connection. Writes run in
``BEGIN IMMEDIATE`` transactions so SQLite serialises writers; that is what
makes claims, decisions and idempotent creates atomic.
"""

from __future__ import annotations

import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id                INTEGER PRIMARY KEY,
    kind              TEXT NOT NULL,
    fixture_id        TEXT NOT NULL,
    title             TEXT NOT NULL,
    client_request_id TEXT NOT NULL UNIQUE,
    is_demo           INTEGER NOT NULL DEFAULT 0,
    due_at            TEXT NOT NULL,
    every_seconds     INTEGER,
    proc_state        TEXT NOT NULL DEFAULT 'scheduled'
                      CHECK (proc_state IN ('scheduled', 'running', 'done', 'failed')),
    review_state      TEXT NOT NULL DEFAULT 'none'
                      CHECK (review_state IN ('none', 'needs_review', 'draft_saved', 'dismissed')),
    late              INTEGER NOT NULL DEFAULT 0,
    result_json       TEXT,
    handoff_note      TEXT,
    revision          INTEGER NOT NULL DEFAULT 1,
    seq               INTEGER NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    last_run_at       TEXT
);
CREATE INDEX IF NOT EXISTS jobs_seq ON jobs (seq);
CREATE INDEX IF NOT EXISTS jobs_due ON jobs (proc_state, due_at);

CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY,
    job_id           INTEGER NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    occurrence       TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('claimed', 'succeeded', 'failed')),
    lease_owner      TEXT,
    lease_expires_at TEXT,
    attempts         INTEGER NOT NULL DEFAULT 1,
    late             INTEGER NOT NULL DEFAULT 0,
    claimed_at       TEXT NOT NULL,
    finished_at      TEXT,
    error            TEXT,
    UNIQUE (job_id, occurrence)
);

CREATE TABLE IF NOT EXISTS devices (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('viewer', 'reviewer')),
    token_hash   TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL,
    last_seen_at TEXT,
    revoked_at   TEXT
);

CREATE TABLE IF NOT EXISTS pairing_codes (
    id         INTEGER PRIMARY KEY,
    code_hash  TEXT NOT NULL UNIQUE,
    role       TEXT NOT NULL CHECK (role IN ('viewer', 'reviewer')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at    TEXT,
    device_id  INTEGER REFERENCES devices (id)
);

CREATE TABLE IF NOT EXISTS decisions (
    id                INTEGER PRIMARY KEY,
    job_id            INTEGER NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    device_id         INTEGER NOT NULL REFERENCES devices (id),
    request_id        TEXT NOT NULL UNIQUE,
    action            TEXT NOT NULL CHECK (action IN ('save_draft', 'dismiss')),
    expected_revision INTEGER NOT NULL,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
    id          INTEGER PRIMARY KEY,
    job_id      INTEGER NOT NULL UNIQUE REFERENCES jobs (id) ON DELETE CASCADE,
    decision_id INTEGER NOT NULL REFERENCES decisions (id) ON DELETE CASCADE,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(path), timeout=30, isolation_level=None, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db(path: Path | str) -> None:
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(p)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        with tx(conn):
            conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('seq', '0')")
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('epoch', ?)",
                (secrets.token_hex(8),),
            )
    finally:
        conn.close()


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """A write transaction that takes SQLite's write lock up front."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def next_seq(conn: sqlite3.Connection) -> int:
    """Monotonic change counter used as the GET /jobs cursor. Call inside tx()."""
    conn.execute("UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'seq'")
    row = conn.execute("SELECT value FROM meta WHERE key = 'seq'").fetchone()
    return int(row["value"])


def get_meta(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else ""
