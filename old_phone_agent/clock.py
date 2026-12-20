"""Time helpers. All stored times are UTC ISO-8601 strings ending in 'Z'.

The clock is injectable so tests can simulate host sleep without real sleeps.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

Clock = Callable[[], datetime]

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def system_clock() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; use UTC")
    return dt.astimezone(timezone.utc).strftime(_FMT)


def parse_iso(value: str) -> datetime:
    """Parse a UTC timestamp. Accepts a 'Z' suffix or a +00:00 offset only."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError("time must be UTC (suffix Z or +00:00)")
    return dt.astimezone(timezone.utc).replace(microsecond=0)


class FakeClock:
    """A manually advanced clock for tests and scripted demos."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = (start or datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone.utc)).replace(
            microsecond=0
        )
        self._lock = threading.Lock()

    def __call__(self) -> datetime:
        with self._lock:
            return self._now

    def advance(self, seconds: float = 0, **kwargs: float) -> datetime:
        with self._lock:
            self._now = self._now + timedelta(seconds=seconds, **kwargs)
            return self._now
