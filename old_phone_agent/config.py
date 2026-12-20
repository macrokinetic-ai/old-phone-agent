"""Runtime settings, read from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DB = Path("data") / "opa.sqlite3"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _split(value: str) -> list[str]:
    return [part.strip().lower() for part in value.split(",") if part.strip()]


@dataclass
class Settings:
    db_path: Path = DEFAULT_DB
    # Hostnames/IPs the Host header may carry. Loopback names are always allowed.
    allowed_hosts: list[str] = field(default_factory=list)
    # Link shown next to the Manual handoff text. Plain link out, nothing automated.
    handoff_url: str = ""  # set OPA_HANDOFF_URL; no default, see README
    handoff_label: str = "Open Muse"
    # "none" (default) or "local" (Milestone 2 stub: reports unavailable).
    model: str = "none"
    lease_seconds: int = 60
    late_grace_seconds: int = 120
    pair_code_ttl_seconds: int = 300
    session_days: int = 180
    worker_interval_seconds: float = 1.0

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        s = cls()
        if env.get("OPA_DB"):
            s.db_path = Path(env["OPA_DB"])
        s.allowed_hosts = _split(env.get("OPA_ALLOWED_HOSTS", ""))
        if "OPA_HANDOFF_URL" in env:
            s.handoff_url = env["OPA_HANDOFF_URL"].strip()
        s.model = env.get("OPA_MODEL", "none").strip().lower() or "none"
        return s

    def host_allowed(self, host: str) -> bool:
        name = host.strip().lower()
        if name.startswith("["):  # [::1]:8000
            name = name[1 : name.find("]")] if "]" in name else name
        elif name.count(":") == 1:
            name = name.split(":", 1)[0]
        return name in LOOPBACK_HOSTS or name in self.allowed_hosts
