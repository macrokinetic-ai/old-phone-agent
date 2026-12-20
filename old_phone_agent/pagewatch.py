"""Page watch: deterministic comparison of two page snapshots.

Snapshot HTML is untrusted input. It is only *parsed for text* with the
standard-library tokenizer: scripts and styles are skipped, nothing is
executed, and every value that leaves this module is plain text that the UI
renders with ``textContent``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "page_watch"
MAX_TEXT = 200

_PRICE_RE = re.compile(r"(?:£|GBP\s*)\s*(\d{1,7}(?:\.\d{2})?)")


@dataclass(frozen=True)
class Fixture:
    id: str
    shop: str
    product: str
    before: str
    after: str

    @property
    def title(self) -> str:
        return f"Page watch: {self.shop} - {self.product}"


FIXTURES: dict[str, Fixture] = {
    "toy-shop-train": Fixture(
        id="toy-shop-train",
        shop="Tinker Thimble Toys (fictional)",
        product="Wooden train set",
        before="toy-shop-before.html",
        after="toy-shop-after.html",
    ),
}


def clean_text(value: str, limit: int = MAX_TEXT) -> str:
    """Collapse whitespace, drop control characters, cap the length."""
    value = "".join(
        ch for ch in value if ch in "\n\t" or unicodedata.category(ch)[0] != "C"
    )
    value = " ".join(value.split())
    return value[:limit]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headings: list[str] = []
        self.prices: list[str] = []
        self._skip = 0
        self._heading: list[str] | None = None
        self._price: list[str] | None = None
        self._price_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "template", "noscript"):
            self._skip += 1
            return
        if tag in ("h1", "h2", "h3"):
            self._heading = []
        classes = (dict(attrs).get("class") or "").split()
        if "price" in classes and self._price is None:
            self._price = []
            self._price_depth = 1
        elif self._price is not None:
            self._price_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "template", "noscript"):
            self._skip = max(0, self._skip - 1)
            return
        if tag in ("h1", "h2", "h3") and self._heading is not None:
            text = clean_text("".join(self._heading))
            if text:
                self.headings.append(text)
            self._heading = None
        if self._price is not None:
            self._price_depth -= 1
            if self._price_depth <= 0:
                text = clean_text("".join(self._price))
                if text:
                    self.prices.append(text)
                self._price = None

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._heading is not None:
            self._heading.append(data)
        if self._price is not None:
            self._price.append(data)


def extract(html: str) -> dict:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return {"headings": parser.headings, "prices": parser.prices}


def normalise_price(text: str | None) -> str | None:
    if not text:
        return None
    m = _PRICE_RE.search(text)
    return f"GBP {m.group(1)}" if m else clean_text(text, 40)


def compare(before_html: str, after_html: str) -> dict:
    before = extract(before_html)
    after = extract(after_html)
    after_left = list(after["headings"])
    removed = []
    for h in before["headings"]:
        if h in after_left:
            after_left.remove(h)
        else:
            removed.append(h)
    before_left = list(before["headings"])
    added = []
    for h in after["headings"]:
        if h in before_left:
            before_left.remove(h)
        else:
            added.append(h)
    price_before = normalise_price(before["prices"][0] if before["prices"] else None)
    price_after = normalise_price(after["prices"][0] if after["prices"] else None)
    price_unchanged = price_before == price_after

    parts = []
    if removed:
        parts.append("Heading removed" if len(removed) == 1 else f"{len(removed)} headings removed")
    if added:
        parts.append("Heading added" if len(added) == 1 else f"{len(added)} headings added")
    if not price_unchanged:
        parts.append("Price changed")
    summary = "; ".join(parts) if parts else "No change"
    return {
        "summary": summary,
        "headings_removed": removed,
        "headings_added": added,
        "price_before": price_before,
        "price_after": price_after,
        "price_unchanged": price_unchanged,
    }


def proposed_draft(fixture: Fixture, diff: dict) -> str:
    lines = [f"Page watch update for {fixture.shop} - {fixture.product}:"]
    for h in diff["headings_removed"]:
        lines.append(f'- Heading removed: "{h}"')
    for h in diff["headings_added"]:
        lines.append(f'- Heading added: "{h}"')
    if diff["price_unchanged"]:
        lines.append(f"- Price unchanged at {diff['price_after']}")
    else:
        lines.append(f"- Price changed from {diff['price_before']} to {diff['price_after']}")
    if diff["headings_removed"]:
        lines.append("The sale may have ended. Check the page yourself before telling anyone.")
    return "\n".join(lines)


class FixtureProvider:
    """Default provider: reads bundled snapshots. No network access at all."""

    name = "fixture"

    def run(self, fixture_id: str) -> tuple[Fixture, dict]:
        fixture = FIXTURES.get(fixture_id)
        if fixture is None:
            raise KeyError(f"unknown fixture: {fixture_id}")
        before = (FIXTURE_DIR / fixture.before).read_text(encoding="utf-8")
        after = (FIXTURE_DIR / fixture.after).read_text(encoding="utf-8")
        return fixture, compare(before, after)
