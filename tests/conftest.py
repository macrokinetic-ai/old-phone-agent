from __future__ import annotations

import itertools
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from old_phone_agent.app import create_app
from old_phone_agent.clock import FakeClock, iso
from old_phone_agent.config import Settings
from old_phone_agent.db import connect

ORIGIN = "https://testserver"
WRITE_HEADERS = {"Origin": ORIGIN, "X-OPA": "1"}
_ports = itertools.count(40000)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 3, 2, 9, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=tmp_path / "test.sqlite3", allowed_hosts=["testserver"])


@pytest.fixture
def app(settings, clock):
    return create_app(settings, clock=clock, start_worker=False)


def make_client(app, ip: str) -> TestClient:
    return TestClient(app, base_url=ORIGIN, client=(ip, next(_ports)), headers=WRITE_HEADERS)


@pytest.fixture
def owner(app):
    """A request from the host itself (loopback): owner rights, no device."""
    with make_client(app, "127.0.0.1") as c:
        yield c


@pytest.fixture
def phone(app, owner):
    """Factory: pair a new phone on the LAN with the given role."""
    made = []

    def _pair(role: str = "reviewer", ip: str | None = None) -> TestClient:
        code = owner.post("/pair-codes", json={"role": role}).json()["code"]
        c = make_client(app, ip or f"192.168.1.{50 + len(made)}")
        c.__enter__()
        r = c.post("/pair", json={"code": code, "name": f"{role} phone"})
        assert r.status_code == 200, r.text
        made.append(c)
        return c

    yield _pair
    for c in made:
        c.__exit__(None, None, None)


@pytest.fixture
def db(settings):
    conn = connect(settings.db_path)
    yield conn
    conn.close()


def create_demo(client, clock, request_id="req-demo-0001", **extra) -> dict:
    body = {"fixture_id": "toy-shop-train", "due_at": iso(clock()), "request_id": request_id}
    body.update(extra)
    r = client.post("/jobs", json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()["job"]


@pytest.fixture
def ready_job(app, owner, clock):
    """A demo job that the worker has already checked (needs review)."""
    job = create_demo(owner, clock, demo=True)
    assert app.state.worker.tick() == 1
    found = owner.get("/jobs").json()["jobs"][0]
    assert found["id"] == job["id"]
    return found
