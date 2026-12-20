"""Model adapter interface (Milestone 2 stub).

v0.1 ships no model. The interface exists so a local model (for example on
the host's GPU) can later *suggest wording*. Rules that hold now and later:

* A suggestion is plain text. It is stored and shown, never executed, never
  parsed for commands, and never changes a job, draft or store by itself.
* No keys, no cloud, no network calls in this module.
"""

from __future__ import annotations

from typing import Protocol


class ModelAdapter(Protocol):
    name: str

    def available(self) -> bool: ...

    def suggest(self, prompt: str) -> str | None:
        """Return suggested wording as plain text, or None."""
        ...


class NoModel:
    name = "none"

    def available(self) -> bool:
        return False

    def suggest(self, prompt: str) -> str | None:
        return None


class LocalModelStub:
    """Placeholder for the Milestone 2 local adapter. Always unavailable."""

    name = "local"

    def available(self) -> bool:
        return False

    def suggest(self, prompt: str) -> str | None:
        return None


def load_adapter(setting: str) -> ModelAdapter:
    if setting == "local":
        return LocalModelStub()
    return NoModel()
