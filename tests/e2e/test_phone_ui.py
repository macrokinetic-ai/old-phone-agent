"""Playwright run of the phone UI at 320 CSS px (Chromium emulation).

Starts a real server process, pairs two browser contexts (a reviewer and a
read-only desk display), runs the demo, then stops the server and checks the
offline banner. Skips cleanly if Playwright's Chromium is not installed.
"""

from __future__ import annotations

import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e
# CI sets OPA_E2E_REQUIRED=1 so a missing browser fails instead of skipping.
REQUIRED = os.environ.get("OPA_E2E_REQUIRED") == "1"
if REQUIRED:
    from playwright import sync_api
else:
    sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

ROOT = Path(__file__).resolve().parents[2]
PHONE = {"width": 320, "height": 640}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _cli(db: Path, *args: str) -> str:
    env = dict(os.environ, OPA_DB=str(db))
    out = subprocess.run(
        [sys.executable, "-m", "old_phone_agent", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=True,
    )
    return out.stdout


def _code(db: Path, role: str) -> str:
    m = re.search(r"(\d{4}) (\d{4})", _cli(db, "pair", "--role", role))
    assert m, "pair command printed no code"
    return m.group(1) + m.group(2)


class Server:
    def __init__(self, db: Path, port: int) -> None:
        self.db, self.port = db, port
        self.url = f"http://localhost:{port}"
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        env = dict(os.environ, OPA_DB=str(self.db), PYTHONUNBUFFERED="1",
                   OPA_HANDOFF_URL="https://example.org/assistant")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "old_phone_agent", "serve", "--port", str(self.port),
             "--log-level", "warning"],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.url + "/healthz", timeout=1) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.2)
        self.stop()
        raise RuntimeError("server did not start")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)


@pytest.fixture
def server(tmp_path):
    srv = Server(tmp_path / "e2e.sqlite3", _free_port())
    srv.start()
    yield srv
    srv.stop()


@pytest.fixture
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # browser not installed
            if REQUIRED:
                raise
            pytest.skip(f"Chromium for Playwright not available: {exc}")
        yield b
        b.close()


def _pair(page, url: str, code: str, name: str) -> None:
    page.goto(url + "/")
    expect(page.locator("#pair-view")).to_be_visible()
    page.fill("#pair-code", code[:4] + " " + code[4:])
    page.fill("#pair-name", name)
    page.click("#pair-btn")
    expect(page.locator("#jobs-view")).to_be_visible()


def _drafts(db: Path) -> int:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
    finally:
        conn.close()


def test_phone_ui_demo_at_320px(server, browser):
    reviewer_ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True)
    viewer_ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True)
    reviewer = reviewer_ctx.new_page()
    viewer = viewer_ctx.new_page()

    # 1. Pair a reviewer phone with a code printed by the host CLI.
    _pair(reviewer, server.url, _code(server.db, "reviewer"), "Desk phone")
    expect(reviewer.locator("#who")).to_contain_text("Reviewer")
    cookies = reviewer_ctx.cookies()
    session = next(c for c in cookies if c["name"] == "opa_session")
    assert session["httpOnly"] and session["secure"] and session["sameSite"] == "Strict"

    # 2. The host creates the demo job; the phone shows the result.
    _cli(server.db, "demo")
    card = reviewer.locator("article.job").first
    expect(card.locator(".summary")).to_have_text("Heading removed", timeout=20000)
    expect(card).to_contain_text("GBP 39.90 (unchanged)")
    expect(card).to_contain_text("Spring Workshop Sale")
    expect(reviewer.locator("#sync")).to_have_text(re.compile(r"Last sync \d\d:\d\d"))
    assert reviewer.evaluate("window.__snapshotScriptRan") is None

    # Layout fits 320 px: no horizontal scrolling.
    assert reviewer.evaluate("document.documentElement.scrollWidth") <= 320

    # 3. Save draft twice (two taps in the same instant) -> exactly one draft.
    save = card.locator("button[data-action=save_draft]")
    expect(save).to_be_visible()
    save.evaluate("b => { b.click(); b.click(); }")
    expect(card.locator(".badge.draft_saved")).to_be_visible(timeout=10000)
    expect(card.locator(".draft.saved")).to_contain_text("Heading removed")
    assert _drafts(server.db) == 1

    # 4. A second phone paired as desk display sees the same job, read-only.
    _pair(viewer, server.url, _code(server.db, "viewer"), "Shelf display")
    expect(viewer.locator("#who")).to_contain_text("read-only")
    vcard = viewer.locator("article.job").first
    expect(vcard.locator(".summary")).to_have_text("Heading removed", timeout=20000)
    expect(vcard.locator(".readonly")).to_have_text("Read-only desk display")
    assert vcard.locator("button[data-action]").count() == 0
    status = viewer.evaluate(
        """() => new Promise(done => {
             const x = new XMLHttpRequest();
             x.open('POST', '/jobs/1/decision');
             x.setRequestHeader('Content-Type', 'application/json');
             x.setRequestHeader('X-OPA', '1');
             x.onload = () => done(x.status);
             x.send(JSON.stringify({action: 'dismiss', expected_revision: 3, request_id: 'viewer-forged-1'}));
           })"""
    )
    assert status == 403
    assert _drafts(server.db) == 1

    # 5. Manual handoff: plain text, copy fallback, status untouched.
    card.locator("button.link").click()
    area = card.locator("textarea.handoff-text")
    expect(area).to_have_value(re.compile("Heading removed"))
    expect(card.locator("a.link-out")).to_have_attribute("rel", "noopener noreferrer")
    card.locator("text=Copy text").click()
    expect(card.locator(".handoff-body .msg").first).to_have_text(re.compile("Copied|Text selected"))
    card.locator("textarea.note-input").fill("Answer pasted back by hand.")
    card.locator("text=Save as my note").click()
    expect(card.locator("pre.note")).to_have_text("Answer pasted back by hand.")
    expect(card.locator(".badge.draft_saved")).to_be_visible()  # status untouched

    # 6. Polling stops while the page is hidden and resumes on return.
    polls: list[str] = []
    viewer.on("request", lambda r: polls.append(r.url) if "/jobs?" in r.url else None)
    set_hidden = """h => {
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => h});
        document.dispatchEvent(new Event('visibilitychange'));
    }"""
    viewer.evaluate(set_hidden, True)
    polls.clear()
    viewer.wait_for_timeout(11000)  # two poll intervals
    assert polls == [], f"polled while hidden: {polls}"
    viewer.evaluate(set_hidden, False)
    viewer.wait_for_timeout(1500)
    assert len(polls) >= 1, "no immediate refresh on becoming visible"

    # 7. Host stops -> offline banner with the last sync time.
    banner = reviewer.locator("#banner")
    expect(banner).to_be_hidden()
    server.stop()
    expect(banner).to_be_visible(timeout=20000)
    expect(banner).to_contain_text("Offline")
    expect(reviewer.locator("#sync")).to_have_class(re.compile("stale"))

    reviewer_ctx.close()
    viewer_ctx.close()
