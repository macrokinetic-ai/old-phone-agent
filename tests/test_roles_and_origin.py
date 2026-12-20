"""Server-side role enforcement, origin checks and host allowlist."""

from fastapi.testclient import TestClient


def test_viewer_write_is_refused(phone, ready_job, db):
    viewer = phone("viewer")
    assert viewer.get("/jobs").status_code == 200
    r = viewer.post(
        f"/jobs/{ready_job['id']}/decision",
        json={"action": "save_draft", "expected_revision": ready_job["revision"], "request_id": "viewer-tap-01"},
    )
    assert r.status_code == 403
    assert viewer.post(f"/jobs/{ready_job['id']}/note", json={"note": "hi"}).status_code == 403
    assert viewer.post(
        "/jobs", json={"fixture_id": "toy-shop-train", "due_at": "2026-03-02T09:00:00Z", "request_id": "viewer-job-01"}
    ).status_code == 403
    assert db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 0


def test_viewer_sees_the_same_job(phone, ready_job):
    viewer = phone("viewer")
    jobs = viewer.get("/jobs").json()["jobs"]
    assert [j["id"] for j in jobs] == [ready_job["id"]]
    assert jobs[0]["result"]["summary"] == "Heading removed"


def test_unpaired_phone_cannot_read(app):
    with TestClient(app, base_url="https://testserver", client=("192.168.1.80", 1)) as c:
        assert c.get("/jobs").status_code == 401


def test_cross_origin_write_refused(phone, ready_job):
    reviewer = phone("reviewer")
    body = {"action": "save_draft", "expected_revision": ready_job["revision"], "request_id": "evil-tap-0001"}
    url = f"/jobs/{ready_job['id']}/decision"
    assert reviewer.post(url, json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert reviewer.post(url, json=body, headers={"Origin": "http://testserver"}).status_code == 403
    assert reviewer.post(url, json=body, headers={"X-OPA": ""}).status_code == 403


def test_referer_fallback_when_origin_missing(app, phone, ready_job):
    reviewer = phone("reviewer")
    reviewer.headers.pop("Origin")
    body = {"action": "dismiss", "expected_revision": ready_job["revision"], "request_id": "ref-tap-00001"}
    url = f"/jobs/{ready_job['id']}/decision"
    assert reviewer.post(url, json=body).status_code == 403  # neither header
    r = reviewer.post(url, json=body, headers={"Referer": "https://testserver/"})
    assert r.status_code == 200


def test_unknown_host_header_refused(app):
    with TestClient(app, base_url="https://rebind.example", client=("127.0.0.1", 2)) as c:
        assert c.get("/healthz").status_code == 400


def test_security_headers_present(owner):
    r = owner.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
