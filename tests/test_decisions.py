"""Review decisions: idempotency, stale revisions and real concurrency."""

import threading
from datetime import datetime, timezone

import pytest

from old_phone_agent import store
from old_phone_agent.db import connect


def _draft_count(db, job_id):
    return db.execute("SELECT COUNT(*) FROM drafts WHERE job_id = ?", (job_id,)).fetchone()[0]


def test_save_twice_with_same_request_id_creates_one_draft(phone, ready_job, db):
    reviewer = phone("reviewer")
    body = {"action": "save_draft", "expected_revision": ready_job["revision"], "request_id": "tap-0000001"}
    first = reviewer.post(f"/jobs/{ready_job['id']}/decision", json=body)
    second = reviewer.post(f"/jobs/{ready_job['id']}/decision", json=body)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["job"]["review_state"] == "draft_saved"
    assert _draft_count(db, ready_job["id"]) == 1
    assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1


def test_second_tap_with_new_request_id_is_stale(phone, ready_job, db):
    reviewer = phone("reviewer")
    rev = ready_job["revision"]
    ok = reviewer.post(
        f"/jobs/{ready_job['id']}/decision",
        json={"action": "save_draft", "expected_revision": rev, "request_id": "tap-a-000001"},
    )
    stale = reviewer.post(
        f"/jobs/{ready_job['id']}/decision",
        json={"action": "save_draft", "expected_revision": rev, "request_id": "tap-b-000002"},
    )
    assert ok.status_code == 200
    assert stale.status_code == 409
    assert stale.json()["job"]["review_state"] == "draft_saved"
    assert _draft_count(db, ready_job["id"]) == 1


def test_two_reviewers_at_once_http(phone, ready_job, db):
    """Two paired reviewer phones tap Save at the same moment."""
    a, b = phone("reviewer"), phone("reviewer")
    barrier = threading.Barrier(2)
    results = {}

    def tap(name, client):
        barrier.wait()
        results[name] = client.post(
            f"/jobs/{ready_job['id']}/decision",
            json={"action": "save_draft", "expected_revision": ready_job["revision"], "request_id": f"race-{name}-0001"},
        ).status_code

    threads = [threading.Thread(target=tap, args=(n, c)) for n, c in (("a", a), ("b", b))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(results.values()) == [200, 409]
    assert _draft_count(db, ready_job["id"]) == 1


@pytest.mark.parametrize("round_", range(5))
def test_two_reviewers_at_once_separate_connections(settings, phone, ready_job, round_):
    """Same race at the store level: N threads, each with its own SQLite
    connection, released together by a barrier. Exactly one wins."""
    phone("reviewer")  # device 1
    phone("reviewer")  # device 2
    contenders = 6
    barrier = threading.Barrier(contenders)
    outcomes: list[str] = []
    lock = threading.Lock()
    now = datetime(2026, 3, 2, 9, 1, tzinfo=timezone.utc)

    def tap(i):
        conn = connect(settings.db_path)
        try:
            barrier.wait()
            try:
                store.decide(
                    conn, job_id=ready_job["id"], device_id=1 + i % 2, action="save_draft",
                    expected_revision=ready_job["revision"], request_id=f"conn-{round_}-{i}-xxxx", now=now,
                )
                outcome = "ok"
            except store.Conflict:
                outcome = "409"
        finally:
            conn.close()
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=tap, args=(i,)) for i in range(contenders)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(outcomes) == ["409"] * (contenders - 1) + ["ok"]
    check = connect(settings.db_path)
    try:
        assert check.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 1
        assert check.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1
    finally:
        check.close()


def test_dismiss_creates_no_draft(phone, ready_job, db):
    reviewer = phone("reviewer")
    r = reviewer.post(
        f"/jobs/{ready_job['id']}/decision",
        json={"action": "dismiss", "expected_revision": ready_job["revision"], "request_id": "dismiss-00001"},
    )
    assert r.status_code == 200
    assert r.json()["job"]["review_state"] == "dismissed"
    assert _draft_count(db, ready_job["id"]) == 0


def test_decision_before_result_is_refused(app, owner, phone, clock):
    from conftest import create_demo

    job = create_demo(owner, clock, request_id="not-run-yet-1")
    reviewer = phone("reviewer")
    r = reviewer.post(
        f"/jobs/{job['id']}/decision",
        json={"action": "save_draft", "expected_revision": job["revision"], "request_id": "early-tap-001"},
    )
    assert r.status_code == 409
