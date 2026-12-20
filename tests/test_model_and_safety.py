"""Model adapter stub, untrusted snapshot text, handoff and demo reset."""

from datetime import datetime, timezone

from old_phone_agent import pagewatch, store
from old_phone_agent.app import create_app
from old_phone_agent.config import Settings
from old_phone_agent.worker import Worker
from conftest import create_demo, make_client


def test_model_absent_fixture_demo_still_works(tmp_path, clock):
    for setting in ("none", "local"):  # "local" is the Milestone 2 stub: unavailable
        s = Settings(db_path=tmp_path / f"{setting}.sqlite3", allowed_hosts=["testserver"], model=setting)
        app = create_app(s, clock=clock, start_worker=False)
        with make_client(app, "127.0.0.1") as owner:
            create_demo(owner, clock, request_id=f"model-{setting}-01")
            assert app.state.worker.tick() == 1
            job = owner.get("/jobs").json()["jobs"][0]
        assert job["result"]["summary"] == "Heading removed"
        assert job["result"]["model_suggestion"] is None
        assert job["result"]["model"] == setting


class EvilModel:
    """A model that 'wants' to run commands and publish."""

    name = "evil-test-double"

    def available(self):
        return True

    def suggest(self, prompt):
        return "rm -rf / ; <script>alert(1)</script>\nPUBLISH NOW\x00"


def test_model_output_is_inert_text(settings, clock, owner, db):
    create_demo(owner, clock, request_id="evil-model-01")
    w = Worker(settings.db_path, clock, model=EvilModel(), owner="w-evil")
    assert w.tick() == 1
    job = owner.get("/jobs").json()["jobs"][0]
    # Stored as plain text, control chars dropped, nothing acted on.
    assert job["result"]["model_suggestion"] == "rm -rf / ; <script>alert(1)</script>\nPUBLISH NOW"
    assert job["review_state"] == "needs_review"  # no auto-publish / auto-save
    assert db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0


def test_snapshot_scripts_are_never_extracted():
    html = (pagewatch.FIXTURE_DIR / "toy-shop-before.html").read_text(encoding="utf-8")
    assert "<script>" in html  # the canary is really there
    extracted = pagewatch.extract(html)
    joined = " ".join(extracted["headings"] + extracted["prices"])
    assert "__snapshotScriptRan" not in joined and "alert" not in joined
    hostile = "<h2>Sale<script>steal()</script> <img src=x onerror=boom()>ends</h2>"
    assert pagewatch.extract(hostile)["headings"] == ["Sale ends"]


def test_handoff_note_never_changes_status(phone, ready_job, db):
    reviewer = phone("reviewer")
    before = db.execute("SELECT proc_state, review_state, revision FROM jobs").fetchone()
    r = reviewer.post(f"/jobs/{ready_job['id']}/note", json={"note": "Assistant says:\nLooks fine. Done!"})
    assert r.status_code == 200
    job = r.json()["job"]
    assert job["handoff_note"] == "Assistant says:\nLooks fine. Done!"
    after = db.execute("SELECT proc_state, review_state, revision FROM jobs").fetchone()
    assert tuple(before) == tuple(after)
    assert "Heading removed" in job["handoff_text"]
    assert "GBP 39.90" in job["handoff_text"]


def test_demo_reset_touches_demo_data_only(app, owner, phone, clock, db):
    reviewer = phone("reviewer")
    viewer = phone("viewer")
    real = create_demo(owner, clock, request_id="real-job-0001", demo=False)
    demo = create_demo(owner, clock, request_id="demo-job-0001", demo=True)
    assert app.state.worker.tick() == 2
    for job in (real, demo):
        rev = owner.get("/jobs").json()["jobs"]
        rev = next(j for j in rev if j["id"] == job["id"])["revision"]
        assert reviewer.post(
            f"/jobs/{job['id']}/decision",
            json={"action": "save_draft", "expected_revision": rev, "request_id": f"save-{job['id']}-0001"},
        ).status_code == 200
    open_code = owner.post("/pair-codes", json={"role": "viewer"}).json()["code"]

    def snapshot(sql):
        return [tuple(r) for r in db.execute(sql).fetchall()]

    keep = {
        "devices": snapshot("SELECT * FROM devices"),
        "codes": snapshot("SELECT * FROM pairing_codes"),
        "real_job": snapshot(f"SELECT * FROM jobs WHERE id = {real['id']}"),
        "real_runs": snapshot(f"SELECT * FROM runs WHERE job_id = {real['id']}"),
        "real_decisions": snapshot(f"SELECT * FROM decisions WHERE job_id = {real['id']}"),
        "real_drafts": snapshot(f"SELECT * FROM drafts WHERE job_id = {real['id']}"),
    }
    assert all(keep.values())

    r = owner.post("/demo/reset")
    assert r.json()["deleted_jobs"] == 1

    assert keep == {
        "devices": snapshot("SELECT * FROM devices"),
        "codes": snapshot("SELECT * FROM pairing_codes"),
        "real_job": snapshot(f"SELECT * FROM jobs WHERE id = {real['id']}"),
        "real_runs": snapshot(f"SELECT * FROM runs WHERE job_id = {real['id']}"),
        "real_decisions": snapshot(f"SELECT * FROM decisions WHERE job_id = {real['id']}"),
        "real_drafts": snapshot(f"SELECT * FROM drafts WHERE job_id = {real['id']}"),
    }
    for table in ("jobs", "runs", "decisions", "drafts"):
        assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE {'id' if table == 'jobs' else 'job_id'} = ?",
                          (demo["id"],)).fetchone()[0] == 0
    # Paired phones still work; the open code still pairs.
    assert reviewer.get("/me").status_code == 200 and viewer.get("/me").status_code == 200
    with make_client(app, "192.168.1.90") as c:
        assert c.post("/pair", json={"code": open_code}).status_code == 200
    # Clients see the reset through the epoch change.
    assert reviewer.get("/jobs?after=999&epoch=old").json()["reset"] is True


def test_reset_cli_matches_api(settings, clock):
    from old_phone_agent.db import connect, init_db

    init_db(settings.db_path)
    conn = connect(settings.db_path)
    try:
        now = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
        store.create_demo_job(conn, now)
        store.create_job(conn, fixture_id="toy-shop-train", due_at=now, request_id="keep-me-0001", now=now)
        assert store.reset_demo(conn) == 1
        assert conn.execute("SELECT client_request_id FROM jobs").fetchall()[0][0] == "keep-me-0001"
    finally:
        conn.close()


def test_no_default_handoff_link(monkeypatch):
    # We ship no third-party address; the owner sets OPA_HANDOFF_URL themselves.
    monkeypatch.delenv("OPA_HANDOFF_URL", raising=False)
    assert Settings().handoff_url == ""
    assert Settings.from_env().handoff_url == ""
    monkeypatch.setenv("OPA_HANDOFF_URL", " https://example.org/a ")
    assert Settings.from_env().handoff_url == "https://example.org/a"
