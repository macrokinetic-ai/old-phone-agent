"""FastAPI app: phone UI, host page and JSON API from one origin."""

from __future__ import annotations

import ipaddress
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, pairing, store
from .clock import Clock, iso, parse_iso, system_clock
from .config import Settings
from .db import connect, init_db
from .model import load_adapter
from .worker import Worker, WorkerThread


STATIC_DIR = Path(__file__).parent / "static"
COOKIE = "opa_session"
CSRF_HEADER = "x-opa"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


# ---------------------------------------------------------------- bodies

class PairBody(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(default="Phone", max_length=80)


class PairCodeBody(BaseModel):
    role: str = Field(pattern="^(viewer|reviewer)$")


class JobBody(BaseModel):
    fixture_id: str = Field(min_length=1, max_length=64)
    due_at: str = Field(min_length=1, max_length=40)
    request_id: str = Field(min_length=8, max_length=80)
    every_seconds: int | None = Field(default=None, ge=60, le=31 * 24 * 3600)
    demo: bool = False


class DecisionBody(BaseModel):
    action: str = Field(pattern="^(save_draft|dismiss)$")
    expected_revision: int = Field(ge=1)
    request_id: str = Field(min_length=8, max_length=80)


class NoteBody(BaseModel):
    note: str = Field(max_length=store.MAX_NOTE)


# ---------------------------------------------------------------- helpers

def error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": code, "message": message, **extra}, status_code=status)


def is_loopback_client(request: Request) -> bool:
    host = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def origin_ok(request: Request) -> bool:
    """Same-origin check for writes: Origin (or Referer when a browser omits
    Origin) must match the scheme and Host the request was sent to."""
    host = request.headers.get("host", "").lower()
    scheme = request.url.scheme
    source = request.headers.get("origin")
    if not source or source == "null":
        source = request.headers.get("referer")
    if not source:
        return False
    parts = urlsplit(source)
    return parts.scheme == scheme and parts.netloc.lower() == host


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock | None = None,
    start_worker: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()
    clock = clock or system_clock
    init_db(settings.db_path)
    worker = Worker(
        settings.db_path,
        clock,
        model=load_adapter(settings.model),
        lease_seconds=settings.lease_seconds,
        late_grace_seconds=settings.late_grace_seconds,
    )
    limiter = pairing.RateLimiter(clock)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        thread = None
        if start_worker:
            thread = WorkerThread(worker, settings.worker_interval_seconds)
            thread.start()
        try:
            yield
        finally:
            if thread is not None:
                thread.stop()

    app = FastAPI(title="Old Phone Agent", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.clock = clock
    app.state.worker = worker
    app.state.limiter = limiter

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not settings.host_allowed(request.headers.get("host", "")):
            return error(400, "bad_host", "Host header not allowed. See OPA_ALLOWED_HOSTS.")
        if request.method in WRITE_METHODS:
            if request.headers.get(CSRF_HEADER) != "1" or not origin_ok(request):
                return error(403, "bad_origin", "Cross-origin or unmarked write refused.")
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def current_device(request: Request, conn: sqlite3.Connection) -> dict | None:
        return pairing.device_for_token(conn, request.cookies.get(COOKIE), clock())

    def require_device(request: Request, conn: sqlite3.Connection) -> dict:
        device = current_device(request, conn)
        if device is None:
            raise HTTPException(401, "not paired")
        return device

    def require_owner(request: Request) -> None:
        if not is_loopback_client(request):
            raise HTTPException(403, "owner actions are only allowed from the host itself")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        codes = {401: "unauthorised", 403: "forbidden", 404: "not_found", 429: "rate_limited"}
        return error(exc.status_code, codes.get(exc.status_code, "error"), str(exc.detail))

    # ------------------------------------------------------------ pages

    @app.get("/", include_in_schema=False)
    def phone_page():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/host", include_in_schema=False)
    def host_page(request: Request):
        require_owner(request)
        return FileResponse(STATIC_DIR / "host.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "version": __version__, "time": iso(clock())}

    # ------------------------------------------------------------ pairing

    @app.post("/pair-codes")
    def new_pair_code(body: PairCodeBody, request: Request, conn=Depends(get_conn)):
        require_owner(request)
        return pairing.create_code(conn, body.role, clock(), settings.pair_code_ttl_seconds)

    @app.post("/pair")
    def pair(body: PairBody, request: Request, response: Response, conn=Depends(get_conn)):
        client = request.client.host if request.client else "unknown"
        blocked = limiter.hit(client)
        if blocked == "global":
            pairing.invalidate_open_codes(conn, clock())
        if blocked:
            raise HTTPException(429, "too many pairing attempts; wait a minute")
        try:
            device, token = pairing.redeem_code(conn, body.code, body.name, clock())
        except pairing.PairingError as exc:
            return error(400, "bad_code", str(exc))
        response.set_cookie(
            COOKIE, token, max_age=settings.session_days * 86400, path="/",
            secure=True, httponly=True, samesite="strict",
        )
        return {"device": device}

    @app.get("/me")
    def me(request: Request, conn=Depends(get_conn)):
        device = require_device(request, conn)
        return {
            "device": device,
            "server_time": iso(clock()),
            "handoff_url": settings.handoff_url,
            "handoff_label": settings.handoff_label,
        }

    @app.get("/devices")
    def devices(request: Request, conn=Depends(get_conn)):
        require_owner(request)
        return {"devices": pairing.list_devices(conn)}

    @app.post("/devices/{device_id}/revoke")
    def revoke(device_id: int, request: Request, conn=Depends(get_conn)):
        require_owner(request)
        try:
            changed = pairing.revoke_device(conn, device_id, clock())
        except pairing.PairingError:
            raise HTTPException(404, "no such device")
        return {"revoked": True, "changed": changed}

    # ------------------------------------------------------------ jobs

    @app.post("/jobs")
    def create_job(body: JobBody, request: Request, response: Response, conn=Depends(get_conn)):
        if not is_loopback_client(request):
            device = require_device(request, conn)
            if device["role"] != "reviewer":
                raise HTTPException(403, "desk displays are read-only")
        try:
            due = parse_iso(body.due_at)
        except ValueError:
            return error(422, "bad_due_at", "due_at must be an ISO-8601 UTC time ending in Z")
        try:
            job, created = store.create_job(
                conn, fixture_id=body.fixture_id, due_at=due, request_id=body.request_id,
                now=clock(), every_seconds=body.every_seconds, is_demo=body.demo,
            )
        except store.Invalid as exc:
            return error(422, "invalid", str(exc))
        response.status_code = 201 if created else 200
        return {"job": job, "created": created}

    @app.get("/jobs")
    def jobs(request: Request, after: int = 0, epoch: str = "", conn=Depends(get_conn)):
        if not is_loopback_client(request) or request.cookies.get(COOKIE):
            require_device(request, conn)
        data = store.list_jobs(conn, max(0, after), epoch or None)
        data["server_time"] = iso(clock())
        return data

    @app.post("/jobs/{job_id}/decision")
    def decision(job_id: int, body: DecisionBody, request: Request, conn=Depends(get_conn)):
        device = require_device(request, conn)
        if device["role"] != "reviewer":
            raise HTTPException(403, "only a reviewer device can decide")
        try:
            job = store.decide(
                conn, job_id=job_id, device_id=device["id"], action=body.action,
                expected_revision=body.expected_revision, request_id=body.request_id,
                now=clock(),
            )
        except store.NotFound:
            raise HTTPException(404, "no such job")
        except store.Conflict as exc:
            return error(409, "conflict", str(exc), job=exc.job)
        return {"job": job}

    @app.post("/jobs/{job_id}/note")
    def note(job_id: int, body: NoteBody, request: Request, conn=Depends(get_conn)):
        device = require_device(request, conn)
        if device["role"] != "reviewer":
            raise HTTPException(403, "desk displays are read-only")
        try:
            job = store.save_note(conn, job_id=job_id, note=body.note, now=clock())
        except store.NotFound:
            raise HTTPException(404, "no such job")
        return {"job": job}

    # ------------------------------------------------------------ demo

    @app.post("/demo/job")
    def demo_job(request: Request, conn=Depends(get_conn)):
        require_owner(request)
        return {"job": store.create_demo_job(conn, clock())}

    @app.post("/demo/reset")
    def demo_reset(request: Request, conn=Depends(get_conn)):
        require_owner(request)
        return {"deleted_jobs": store.reset_demo(conn)}

    return app


def app_from_env() -> FastAPI:
    """Factory used by ``uvicorn --factory old_phone_agent.app:app_from_env``."""
    return create_app(Settings.from_env())
