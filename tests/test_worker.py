"""Worker: claims, leases, restart recovery and host-sleep (late) handling.

The clock is injected; nothing here sleeps for real.
"""

from old_phone_agent.worker import Worker
from conftest import create_demo


def _worker(settings, clock, owner_id):
    return Worker(settings.db_path, clock, lease_seconds=60, late_grace_seconds=120, owner=owner_id)


def test_restart_recovery_reclaims_expired_lease(settings, clock, owner, db):
    job = create_demo(owner, clock, request_id="recover-job-1")
    crashed = _worker(settings, clock, "worker-before-restart")
    claim = crashed.claim()
    assert claim is not None
    # Process dies here: the run stays 'claimed' with a lease.
    assert db.execute("SELECT state FROM runs").fetchone()[0] == "claimed"
    assert db.execute("SELECT proc_state FROM jobs").fetchone()[0] == "running"

    restarted = _worker(settings, clock, "worker-after-restart")
    assert restarted.tick() == 0, "lease still valid: nobody may steal it"

    clock.advance(61)
    assert restarted.tick() == 1
    run = db.execute("SELECT state, attempts FROM runs").fetchone()
    assert tuple(run) == ("succeeded", 2)
    j = owner.get("/jobs").json()["jobs"][0]
    assert j["id"] == job["id"]
    assert j["proc_state"] == "done"
    assert j["review_state"] == "needs_review"
    assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_stale_worker_cannot_overwrite_after_losing_lease(settings, clock, owner, db):
    create_demo(owner, clock, request_id="fence-job-001")
    slow = _worker(settings, clock, "slow-worker")
    claim = slow.claim()
    clock.advance(61)
    fresh = _worker(settings, clock, "fresh-worker")
    assert fresh.tick() == 1
    # The slow worker wakes up and tries to finish its old claim.
    assert slow.complete(claim, {"summary": "stale"}) is False
    result = owner.get("/jobs").json()["jobs"][0]["result"]
    assert result["summary"] == "Heading removed"


def test_overdue_job_after_sleep_runs_once_and_is_late(settings, clock, owner, db):
    create_demo(owner, clock, request_id="sleepy-job-01")
    clock.advance(hours=3)  # host was asleep past the due time
    w = _worker(settings, clock, "w1")
    assert w.tick() == 1
    assert w.tick() == 0
    job = owner.get("/jobs").json()["jobs"][0]
    assert job["late"] is True
    assert job["result"]["late"] is True
    assert db.execute("SELECT COUNT(*), SUM(late) FROM runs").fetchone()[:] == (1, 1)


def test_on_time_job_is_not_late(settings, clock, owner):
    create_demo(owner, clock, request_id="prompt-job-01")
    clock.advance(30)
    assert _worker(settings, clock, "w1").tick() == 1
    assert owner.get("/jobs").json()["jobs"][0]["late"] is False


def test_recurring_job_skips_missed_occurrences(settings, clock, owner, db):
    """Hourly job; host sleeps 5 h. It runs once (late), then resumes hourly."""
    create_demo(owner, clock, request_id="hourly-job-01", every_seconds=3600)
    start = clock()
    clock.advance(hours=5, minutes=10)
    w = _worker(settings, clock, "w1")
    assert w.tick() == 1
    assert w.tick() == 0
    job = owner.get("/jobs").json()["jobs"][0]
    assert job["late"] is True
    assert job["proc_state"] == "scheduled"
    assert job["due_at"] == "2026-03-02T15:00:00Z"  # next hour after wake-up, not 10:00
    assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1

    clock.advance(minutes=50)  # 15:00, on time
    assert w.tick() == 1
    runs = db.execute("SELECT occurrence, late FROM runs ORDER BY id").fetchall()
    assert [tuple(r) for r in runs] == [
        (start.strftime("%Y-%m-%dT%H:%M:%SZ"), 1),
        ("2026-03-02T15:00:00Z", 0),
    ]


def test_future_job_waits(settings, clock, owner):
    owner.post(
        "/jobs",
        json={"fixture_id": "toy-shop-train", "due_at": "2026-03-02T10:00:00Z", "request_id": "future-job-01"},
    )
    w = _worker(settings, clock, "w1")
    assert w.tick() == 0
    clock.advance(hours=1)
    assert w.tick() == 1
