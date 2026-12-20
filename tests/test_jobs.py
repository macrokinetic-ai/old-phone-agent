"""Job creation, idempotency and the change cursor."""

from conftest import create_demo


def test_duplicate_job_create_returns_existing(owner, clock, db):
    first = owner.post(
        "/jobs",
        json={"fixture_id": "toy-shop-train", "due_at": "2026-03-02T09:05:00Z", "request_id": "same-request-1"},
    )
    assert first.status_code == 201
    assert first.json()["created"] is True

    retry = owner.post(
        "/jobs",
        json={"fixture_id": "toy-shop-train", "due_at": "2026-03-02T09:05:00Z", "request_id": "same-request-1"},
    )
    assert retry.status_code == 200
    assert retry.json()["created"] is False
    assert retry.json()["job"]["id"] == first.json()["job"]["id"]
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_due_time_must_be_utc(owner):
    r = owner.post(
        "/jobs",
        json={"fixture_id": "toy-shop-train", "due_at": "2026-03-02T09:05:00+01:00", "request_id": "tz-request-1"},
    )
    assert r.status_code == 422


def test_unknown_fixture_rejected(owner):
    r = owner.post(
        "/jobs",
        json={"fixture_id": "nope", "due_at": "2026-03-02T09:05:00Z", "request_id": "bad-fixture-1"},
    )
    assert r.status_code == 422


def test_cursor_returns_only_changes(app, owner, clock):
    create_demo(owner, clock, request_id="cursor-job-1")
    page = owner.get("/jobs").json()
    assert len(page["jobs"]) == 1
    cursor, epoch = page["cursor"], page["epoch"]

    assert owner.get(f"/jobs?after={cursor}&epoch={epoch}").json()["jobs"] == []

    app.state.worker.tick()
    changed = owner.get(f"/jobs?after={cursor}&epoch={epoch}").json()
    assert [j["id"] for j in changed["jobs"]] == [1]
    assert changed["jobs"][0]["review_state"] == "needs_review"


def test_job_result_is_the_demo_story(ready_job):
    r = ready_job["result"]
    assert r["summary"] == "Heading removed"
    assert r["headings_removed"] == ["Spring Workshop Sale"]
    assert r["price_after"] == "GBP 39.90"
    assert r["price_unchanged"] is True
    assert ready_job["proc_state"] == "done"
    assert ready_job["review_state"] == "needs_review"
    assert ready_job["result"]["proposed_draft"].startswith("Page watch update")
