"""The single background worker: claim with a lease, run, complete.

Processing state (``jobs.proc_state``, ``runs.state``) is separate from
review state (``jobs.review_state``). The worker only ever moves review
state from ``none`` to ``needs_review``; people do the rest.

Crash/restart safety: a claim writes a lease (owner + expiry) in the same
transaction that inserts the run. If the process dies, the lease expires
and the next tick of any worker re-claims the run (``attempts`` + 1).
Completion is fenced on the lease owner, so a worker that lost its lease
cannot overwrite a newer result.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .clock import Clock, iso, parse_iso
from .db import connect, next_seq, tx
from .model import ModelAdapter, NoModel
from .pagewatch import FixtureProvider, clean_text, proposed_draft

log = logging.getLogger("old_phone_agent.worker")


@dataclass
class Claim:
    run_id: int
    job_id: int
    fixture_id: str
    occurrence: str
    late: bool
    attempts: int


class Worker:
    def __init__(
        self,
        db_path: Path | str,
        clock: Clock,
        *,
        provider: FixtureProvider | None = None,
        model: ModelAdapter | None = None,
        lease_seconds: int = 60,
        late_grace_seconds: int = 120,
        owner: str | None = None,
    ) -> None:
        self.db_path = db_path
        self.clock = clock
        self.provider = provider or FixtureProvider()
        self.model = model or NoModel()
        self.lease_seconds = lease_seconds
        self.late_grace_seconds = late_grace_seconds
        self.owner = owner or f"worker-{secrets.token_hex(4)}"

    # ------------------------------------------------------------ claiming

    def claim(self) -> Claim | None:
        now = self.clock()
        lease_until = iso(now + timedelta(seconds=self.lease_seconds))
        conn = connect(self.db_path)
        try:
            with tx(conn):
                # 1. Recover a run whose lease expired (crash or restart).
                row = conn.execute(
                    """SELECT r.id, r.job_id, r.occurrence, r.late, r.attempts, j.fixture_id
                       FROM runs r JOIN jobs j ON j.id = r.job_id
                       WHERE r.state = 'claimed' AND r.lease_expires_at <= ?
                       ORDER BY r.id LIMIT 1""",
                    (iso(now),),
                ).fetchone()
                if row is not None:
                    conn.execute(
                        """UPDATE runs SET lease_owner = ?, lease_expires_at = ?,
                               attempts = attempts + 1 WHERE id = ?""",
                        (self.owner, lease_until, row["id"]),
                    )
                    return Claim(
                        row["id"], row["job_id"], row["fixture_id"], row["occurrence"],
                        bool(row["late"]), row["attempts"] + 1,
                    )
                # 2. Claim the oldest due job.
                job = conn.execute(
                    """SELECT * FROM jobs WHERE proc_state = 'scheduled' AND due_at <= ?
                       ORDER BY due_at, id LIMIT 1""",
                    (iso(now),),
                ).fetchone()
                if job is None:
                    return None
                overdue = (now - parse_iso(job["due_at"])).total_seconds()
                late = overdue > self.late_grace_seconds
                cur = conn.execute(
                    """INSERT OR IGNORE INTO runs (job_id, occurrence, state, lease_owner,
                           lease_expires_at, late, claimed_at)
                       VALUES (?, ?, 'claimed', ?, ?, ?, ?)""",
                    (job["id"], job["due_at"], self.owner, lease_until, int(late), iso(now)),
                )
                if cur.rowcount == 0:
                    # This occurrence already ran; never run it twice.
                    self._advance(conn, job, now, proc_state_if_done="done")
                    return None
                conn.execute(
                    """UPDATE jobs SET proc_state = 'running', late = ?, seq = ?,
                           updated_at = ? WHERE id = ?""",
                    (int(late), next_seq(conn), iso(now), job["id"]),
                )
                return Claim(cur.lastrowid, job["id"], job["fixture_id"], job["due_at"], late, 1)
        finally:
            conn.close()

    def _advance(self, conn, job, now: datetime, proc_state_if_done: str) -> tuple[str, str]:
        """Next state and due time. Missed occurrences (host asleep) are
        skipped: a recurring job runs once now and then resumes its rhythm."""
        if job["every_seconds"]:
            step = timedelta(seconds=job["every_seconds"])
            due = parse_iso(job["due_at"])
            while due <= now:
                due += step
            state, due_at = "scheduled", iso(due)
        else:
            state, due_at = proc_state_if_done, job["due_at"]
        conn.execute(
            "UPDATE jobs SET proc_state = ?, due_at = ?, seq = ?, updated_at = ? WHERE id = ?",
            (state, due_at, next_seq(conn), iso(now), job["id"]),
        )
        return state, due_at

    # ------------------------------------------------------------ running

    def execute(self, claim: Claim) -> dict:
        fixture, diff = self.provider.run(claim.fixture_id)
        result = dict(diff)
        result["provider"] = self.provider.name
        result["checked_at"] = iso(self.clock())
        result["proposed_draft"] = proposed_draft(fixture, diff)
        # Optional model wording. Plain text only; it is shown, never acted on.
        suggestion = None
        if self.model.available():
            raw = self.model.suggest(result["proposed_draft"])
            if raw:
                suggestion = "\n".join(clean_text(line, 500) for line in str(raw).splitlines())[:2000]
        result["model_suggestion"] = suggestion
        result["model"] = self.model.name
        return result

    def complete(self, claim: Claim, result: dict | None, error: str | None = None) -> bool:
        """Finish a run. Returns False if this worker no longer holds the lease."""
        now = self.clock()
        conn = connect(self.db_path)
        try:
            with tx(conn):
                cur = conn.execute(
                    """UPDATE runs SET state = ?, finished_at = ?, error = ?,
                           lease_owner = NULL, lease_expires_at = NULL
                       WHERE id = ? AND state = 'claimed' AND lease_owner = ?""",
                    ("failed" if error else "succeeded", iso(now), error, claim.run_id, self.owner),
                )
                if cur.rowcount == 0:
                    return False
                job = conn.execute("SELECT * FROM jobs WHERE id = ?", (claim.job_id,)).fetchone()
                if job is None:  # deleted (demo reset) while running
                    return True
                if error:
                    conn.execute(
                        """UPDATE jobs SET proc_state = 'failed', result_json = ?, seq = ?,
                               updated_at = ?, last_run_at = ? WHERE id = ?""",
                        (json.dumps({"error": error}), next_seq(conn), iso(now), iso(now), job["id"]),
                    )
                    return True
                result = dict(result or {})
                result["late"] = claim.late
                review = "needs_review" if job["review_state"] == "none" else job["review_state"]
                conn.execute(
                    """UPDATE jobs SET result_json = ?, review_state = ?, revision = revision + 1,
                           last_run_at = ? WHERE id = ?""",
                    (json.dumps(result), review, iso(now), job["id"]),
                )
                self._advance(conn, job, now, proc_state_if_done="done")
                return True
        finally:
            conn.close()

    def tick(self, max_runs: int = 10) -> int:
        """Claim and run due work. Returns the number of runs completed."""
        done = 0
        for _ in range(max_runs):
            claim = self.claim()
            if claim is None:
                break
            try:
                result = self.execute(claim)
            except Exception as exc:  # keep the worker alive; record the failure
                log.exception("run %s failed", claim.run_id)
                self.complete(claim, None, error=clean_text(str(exc), 200) or "error")
            else:
                self.complete(claim, result)
            done += 1
        return done


class WorkerThread(threading.Thread):
    def __init__(self, worker: Worker, interval: float = 1.0) -> None:
        super().__init__(name="opa-worker", daemon=True)
        self.worker = worker
        self.interval = interval
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.worker.tick()
            except Exception:  # pragma: no cover - logged, retried next tick
                log.exception("worker tick failed")
            self.stop_event.wait(self.interval)

    def stop(self) -> None:
        self.stop_event.set()
        self.join(timeout=5)
