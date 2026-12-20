"""Pairing codes, device sessions, revocation and rate limiting."""

from conftest import make_client


def _code(owner, role="reviewer"):
    return owner.post("/pair-codes", json={"role": role}).json()["code"]


def test_pair_sets_secure_httponly_strict_cookie(app, owner):
    code = _code(owner)
    with make_client(app, "192.168.1.60") as c:
        r = c.post("/pair", json={"code": code, "name": "Kitchen phone"})
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
        assert c.get("/me").json()["device"]["role"] == "reviewer"


def test_code_is_single_use(app, owner):
    code = _code(owner)
    with make_client(app, "192.168.1.61") as a, make_client(app, "192.168.1.62") as b:
        assert a.post("/pair", json={"code": code}).status_code == 200
        assert b.post("/pair", json={"code": code}).status_code == 400


def test_expired_pairing_code_is_refused(app, owner, clock):
    code = _code(owner)
    clock.advance(301)  # default TTL is 300 s
    with make_client(app, "192.168.1.63") as c:
        r = c.post("/pair", json={"code": code})
        assert r.status_code == 400
        assert r.json()["error"] == "bad_code"
        assert c.get("/me").status_code == 401


def test_revoked_device_loses_access_immediately(app, owner, phone):
    reviewer = phone("reviewer")
    me = reviewer.get("/me").json()["device"]
    assert reviewer.get("/jobs").status_code == 200
    assert owner.post(f"/devices/{me['id']}/revoke").status_code == 200
    assert reviewer.get("/jobs").status_code == 401
    assert reviewer.get("/me").status_code == 401


def test_pairing_is_rate_limited_per_client(app, owner):
    with make_client(app, "192.168.1.70") as c:
        codes = [c.post("/pair", json={"code": "00000000"}).status_code for _ in range(6)]
    assert codes[:5] == [400] * 5
    assert codes[5] == 429


def test_global_rate_limit_invalidates_open_codes(app, owner, clock):
    good = _code(owner)
    for i in range(30):  # 30 different "clients" guessing
        with make_client(app, f"10.0.{i // 200}.{i % 200 + 1}") as c:
            c.post("/pair", json={"code": "12345678"})
    with make_client(app, "192.168.1.99") as c:
        assert c.post("/pair", json={"code": good}).status_code == 429
        clock.advance(601)
        # Limiter has cooled down, but the code that was open during the
        # attack was invalidated.
        assert c.post("/pair", json={"code": good}).status_code == 400


def test_owner_actions_refused_from_lan(app, phone):
    reviewer = phone("reviewer")
    assert reviewer.post("/pair-codes", json={"role": "reviewer"}).status_code == 403
    assert reviewer.post("/devices/1/revoke").status_code == 403
    assert reviewer.post("/demo/reset").status_code == 403
    assert reviewer.get("/host").status_code == 403
    assert reviewer.get("/devices").status_code == 403
