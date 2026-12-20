"""Job, decision and note operations. Every write is one atomic transaction."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime

from .clock import iso
from .db import get_meta, next_seq, tx
from .pagewatch import FIXTURES, clean_text

MAX_NOTE = 4000


class NotFound(Exception):
    pass


class Conflict(Exception):
    def __init__(self, message: str, job: dict | None = None) -> None:
        super().__init__(message)
        self.job = job


class Invalid(Exception):
    pass


# ---------------------------------------------------------------- serialise

def handoff_text(row: sqlite3.Row, result: dict | None) -> str:
    """Plain-text task for a manual handoff. Built only from cleaned text."""
    page = row["title"].replace("Page watch: ", "", 1)
    lines = ["Task: help me review a page-watch result.", f"Page: {page}"]
    if not result:
        lines.append("Status: not checked yet.")
        return "\n".join(lines)
    lines.append(f"Checked: {result.get('checked_at', '')}")
    lines.append(f"What changed: {result.get('summary', '')}")
    for h in result.get("headings_removed", []):
        lines.append(f'Removed heading: "{h}"')
    if result.get("price_unchanged"):
        lines.append(f"Price unchanged: {result.get('price_after')}")
    else:
        lines.append(
            f"Price changed: {result.get('price_before')} -> {result.get('price_after')}"
        )
    lines.append("Draft I am considering:")
    lines.append(result.get("proposed_draft", ""))
    lines.append("Question: is this draft clear and accurate? Suggest a shorter version.")
    return "\n".join(lines)


def job_to_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    result = json.loads(row["result_json"]) if row["result_json"] else None
    draft = conn.execute(
        "SELECT body, created_at FROM drafts WHERE job_id = ?", (row["id"],)
    ).fetchone()
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "fixture_id": row["fixture_id"],
        "is_demo": bool(row["is_demo"]),
        "due_at": row["due_at"],
        "every_seconds": row["every_seconds"],
        "proc_state": row["proc_state"],
        "review_state": row["review_state"],
        "late": bool(row["late"]),
        "revision": row["revision"],
        "seq": row["seq"],
        "result": result,
        "draft": dict(draft) if draft else None,
        "handoff_text": handoff_text(row, result),
        "handoff_note": row["handoff_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_run_at": row["last_run_at"],
    }


def get_job(conn: sqlite3.Connection, job_id: int) -> dict:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise NotFound(f"job {job_id} not found")
    return job_to_dict(conn, row)


# ---------------------------------------------------------------- jobs

def create_job(
    conn: sqlite3.Connection,
    *,
    fixture_id: str,
    due_at: datetime,
    request_id: str,
    now: datetime,
    every_seconds: int | None = None,
    is_demo: bool = False,
) -> tuple[dict, bool]:
    """Create a page-watch job. A retry with the same request id returns the
    existing job and ``created=False``."""
    fixture = FIXTURES.get(fixture_id)
    if fixture is None:
        raise Invalid(f"unknown fixture_id: {fixture_id}")
    if every_seconds is not None and every_seconds < 60:
        raise Invalid("every_seconds must be at least 60")
    with tx(conn):
        existing = conn.execute(
            "SELECT * FROM jobs WHERE client_request_id = ?", (request_id,)
        ).fetchone()
        if existing is not None:
            return job_to_dict(conn, existing), False
        seq = next_seq(conn)
        cur = conn.execute(
            """INSERT INTO jobs (kind, fixture_id, title, client_request_id, is_demo,
                   due_at, every_seconds, seq, created_at, updated_at)
               VALUES ('page_watch', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                fixture_id,
                fixture.title,
                request_id,
                1 if is_demo else 0,
                iso(due_at),
                every_seconds,
                seq,
                iso(now),
                iso(now),
            ),
        )
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (cur.lastrowid,)).fetchone()
        return job_to_dict(conn, row), True


def list_jobs(conn: sqlite3.Connection, after: int, epoch: str | None, limit: int = 100) -> dict:
    current_epoch = get_meta(conn, "epoch")
    reset = bool(epoch) and epoch != current_epoch
    if reset:
        after = 0
    rows = conn.execute(
        "SELECT * FROM jobs WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit)
    ).fetchall()
    jobs = [job_to_dict(conn, r) for r in rows]
    cursor = jobs[-1]["seq"] if jobs else after
    return {
        "jobs": jobs,
        "cursor": cursor,
        "epoch": current_epoch,
        "reset": reset,
        "more": len(rows) == limit,
    }


# ---------------------------------------------------------------- decisions

def decide(
    conn: sqlite3.Connection,
    *,
    job_id: int,
    device_id: int,
    action: str,
    expected_revision: int,
    request_id: str,
    now: datetime,
) -> dict:
    """Save or dismiss a job's proposed draft.

    Atomic: one ``BEGIN IMMEDIATE`` transaction. A retry with the same
    request id returns the current job unchanged. A stale revision, or a job
    that is no longer awaiting review, raises Conflict (HTTP 409).
    """
    if action not in ("save_draft", "dismiss"):
        raise Invalid("action must be save_draft or dismiss")
    with tx(conn):
        prior = conn.execute(
            "SELECT job_id, device_id FROM decisions WHERE request_id = ?", (request_id,)
        ).fetchone()
        if prior is not None:
            if prior["job_id"] != job_id or prior["device_id"] != device_id:
                raise Conflict("request id already used for another decision")
            return get_job(conn, job_id)
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise NotFound(f"job {job_id} not found")
        if row["revision"] != expected_revision:
            raise Conflict("job changed since you loaded it", job_to_dict(conn, row))
        if row["review_state"] != "needs_review":
            raise Conflict("job is not awaiting review", job_to_dict(conn, row))
        cur = conn.execute(
            """INSERT INTO decisions (job_id, device_id, request_id, action,
                   expected_revision, created_at) VALUES (?, ?, ?, ?, ?, ?)""",
            (job_id, device_id, request_id, action, expected_revision, iso(now)),
        )
        if action == "save_draft":
            result = json.loads(row["result_json"] or "{}")
            body = result.get("proposed_draft") or ""
            conn.execute(
                "INSERT INTO drafts (job_id, decision_id, body, created_at) VALUES (?, ?, ?, ?)",
                (job_id, cur.lastrowid, body, iso(now)),
            )
            new_state = "draft_saved"
        else:
            new_state = "dismissed"
        conn.execute(
            """UPDATE jobs SET review_state = ?, revision = revision + 1, seq = ?,
                   updated_at = ? WHERE id = ?""",
            (new_state, next_seq(conn), iso(now), job_id),
        )
        return get_job(conn, job_id)


def save_note(conn: sqlite3.Connection, *, job_id: int, note: str, now: datetime) -> dict:
    """Store the user's pasted answer as a note. Never changes any state."""
    text = _clean_multiline(note)
    with tx(conn):
        row = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise NotFound(f"job {job_id} not found")
        conn.execute(
            "UPDATE jobs SET handoff_note = ?, seq = ?, updated_at = ? WHERE id = ?",
            (text or None, next_seq(conn), iso(now), job_id),
        )
        return get_job(conn, job_id)


def _clean_multiline(note: str) -> str:
    lines = [clean_text(line, MAX_NOTE) for line in note.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip()[:MAX_NOTE]


# ---------------------------------------------------------------- demo data

DEMO_FIXTURE = "toy-shop-train"


def create_demo_job(conn: sqlite3.Connection, now: datetime) -> dict:
    """A page-watch job on the bundled fictional shop, due immediately."""
    job, _ = create_job(
        conn, fixture_id=DEMO_FIXTURE, due_at=now,
        request_id=f"demo-{secrets.token_hex(8)}", now=now, is_demo=True,
    )
    return job


def reset_demo(conn: sqlite3.Connection) -> int:
    """Delete demo jobs and everything hanging off them (runs, decisions,
    drafts). Devices, pairing codes and non-demo jobs are untouched."""
    with tx(conn):
        cur = conn.execute("DELETE FROM jobs WHERE is_demo = 1")
        conn.execute(
            "UPDATE meta SET value = ? WHERE key = 'epoch'", (secrets.token_hex(8),)
        )
        return cur.rowcount
