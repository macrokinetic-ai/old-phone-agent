"""Pairing codes, device sessions and the pairing rate limiter."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
from collections import deque
from datetime import datetime, timedelta

from .clock import iso, parse_iso
from .db import tx
from .pagewatch import clean_text

ROLES = ("viewer", "reviewer")
CODE_DIGITS = 8


class PairingError(Exception):
    pass


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalise_code(code: str) -> str:
    return "".join(ch for ch in code if ch.isdigit())


def create_code(conn: sqlite3.Connection, role: str, now: datetime, ttl_seconds: int = 300) -> dict:
    if role not in ROLES:
        raise PairingError("role must be viewer or reviewer")
    with tx(conn):
        while True:
            code = "".join(secrets.choice("0123456789") for _ in range(CODE_DIGITS))
            try:
                conn.execute(
                    """INSERT INTO pairing_codes (code_hash, role, created_at, expires_at)
                       VALUES (?, ?, ?, ?)""",
                    (_hash(code), role, iso(now), iso(now + timedelta(seconds=ttl_seconds))),
                )
                break
            except sqlite3.IntegrityError:  # astronomically rare collision
                continue
    return {
        "code": code,
        "display": f"{code[:4]} {code[4:]}",
        "role": role,
        "expires_at": iso(now + timedelta(seconds=ttl_seconds)),
    }


def redeem_code(conn: sqlite3.Connection, code: str, name: str, now: datetime) -> tuple[dict, str]:
    """Exchange a single-use code for a device session token.

    Wrong, used and expired codes all give the same error, so the response
    leaks nothing about which codes exist.
    """
    digits = normalise_code(code)
    device_name = clean_text(name or "", 40) or "Phone"
    with tx(conn):
        row = conn.execute(
            "SELECT * FROM pairing_codes WHERE code_hash = ?", (_hash(digits),)
        ).fetchone()
        if (
            row is None
            or len(digits) != CODE_DIGITS
            or row["used_at"] is not None
            or parse_iso(row["expires_at"]) <= now
        ):
            raise PairingError("invalid or expired code")
        token = secrets.token_urlsafe(32)
        cur = conn.execute(
            """INSERT INTO devices (name, role, token_hash, created_at, last_seen_at)
               VALUES (?, ?, ?, ?, ?)""",
            (device_name, row["role"], _hash(token), iso(now), iso(now)),
        )
        conn.execute(
            "UPDATE pairing_codes SET used_at = ?, device_id = ? WHERE id = ?",
            (iso(now), cur.lastrowid, row["id"]),
        )
        device = {"id": cur.lastrowid, "name": device_name, "role": row["role"]}
    return device, token


def invalidate_open_codes(conn: sqlite3.Connection, now: datetime) -> None:
    with tx(conn):
        conn.execute(
            "UPDATE pairing_codes SET expires_at = ? WHERE used_at IS NULL AND expires_at > ?",
            (iso(now), iso(now)),
        )


def device_for_token(conn: sqlite3.Connection, token: str | None, now: datetime) -> dict | None:
    if not token or len(token) > 200:
        return None
    row = conn.execute(
        "SELECT * FROM devices WHERE token_hash = ? AND revoked_at IS NULL", (_hash(token),)
    ).fetchone()
    if row is None:
        return None
    last = row["last_seen_at"]
    if last is None or (now - parse_iso(last)).total_seconds() > 60:
        conn.execute("UPDATE devices SET last_seen_at = ? WHERE id = ?", (iso(now), row["id"]))
    return {"id": row["id"], "name": row["name"], "role": row["role"]}


def list_devices(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, role, created_at, last_seen_at, revoked_at FROM devices ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def revoke_device(conn: sqlite3.Connection, device_id: int, now: datetime) -> bool:
    with tx(conn):
        cur = conn.execute(
            "UPDATE devices SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (iso(now), device_id),
        )
        if cur.rowcount:
            return True
        exists = conn.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone()
        if exists is None:
            raise PairingError("no such device")
        return False


class RateLimiter:
    """In-memory sliding-window limiter (one process, one worker).

    Per client: ``per_client`` attempts per ``window`` seconds.
    Global: ``global_limit`` attempts per ``global_window`` seconds; when the
    global limit trips, the caller should also invalidate open codes.
    """

    def __init__(
        self,
        clock,
        per_client: int = 5,
        window: int = 60,
        global_limit: int = 30,
        global_window: int = 600,
    ) -> None:
        self.clock = clock
        self.per_client = per_client
        self.window = window
        self.global_limit = global_limit
        self.global_window = global_window
        self._clients: dict[str, deque] = {}
        self._global: deque = deque()
        self._lock = threading.Lock()

    def hit(self, client: str) -> str | None:
        """Record an attempt. Returns None if allowed, else 'client' or 'global'."""
        now = self.clock()
        with self._lock:
            q = self._clients.setdefault(client, deque())
            while q and (now - q[0]).total_seconds() >= self.window:
                q.popleft()
            while self._global and (now - self._global[0]).total_seconds() >= self.global_window:
                self._global.popleft()
            if len(self._global) >= self.global_limit:
                return "global"
            if len(q) >= self.per_client:
                return "client"
            q.append(now)
            self._global.append(now)
            return None
