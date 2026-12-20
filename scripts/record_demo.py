"""Record docs/demo.mp4 and docs/demo.gif with Playwright (synthetic data only).

Three 360 px panels (host page, reviewer phone, desk-display phone) plus a
caption strip, recorded as separate browser contexts and stacked with ffmpeg.

    pip install -r requirements-dev.txt
    python -m playwright install chromium
    python scripts/record_demo.py            # needs ffmpeg on PATH

This is a maintainer tool; it is not part of the test suite.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
PANEL = {"width": 360, "height": 720}
CAPTION = {"width": 1080, "height": 96}

CAPTION_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{margin:0;background:#000;color:#fff;font:600 26px/1.25 -apple-system,Helvetica,Arial,sans-serif;
height:96px;display:flex;align-items:center;justify-content:space-between;padding:0 24px;box-sizing:border-box}
#t{flex:1}#s{font-size:15px;color:#bbb;text-align:right;margin-left:16px;font-weight:400}
</style></head><body><div id="t"></div><div id="s">Synthetic demo<br>fictional shop</div></body></html>"""


HOST_STOPPED_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{margin:0;background:#101010;color:#fff;font:18px/1.4 -apple-system,Helvetica,Arial,sans-serif;padding:24px 12px}
h1{font-size:24px;margin:0 0 12px}p{color:#ccc}</style></head><body>
<h1>Host stopped</h1><p>The server process was terminated for the demo.</p>
<p>Phones keep showing the last data they had, clearly marked as stale.</p></body></html>"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def cli(db: Path, *args: str) -> str:
    env = dict(os.environ, OPA_DB=str(db))
    return subprocess.run([sys.executable, "-m", "old_phone_agent", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=True).stdout


def main() -> int:
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found on PATH", file=sys.stderr)
        return 1
    work = Path(tempfile.mkdtemp(prefix="opa-demo-"))
    db = work / "demo.sqlite3"
    port = free_port()
    url = f"http://localhost:{port}"
    env = dict(os.environ, OPA_DB=str(db))
    server = subprocess.Popen([sys.executable, "-m", "old_phone_agent", "serve", "--port", str(port),
                               "--log-level", "warning"], cwd=ROOT, env=env)
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/healthz", timeout=1)
            break
        except OSError:
            time.sleep(0.2)

    starts: dict[str, float] = {}
    videos: dict[str, Path] = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            def ctx(name, size, mobile=True):
                c = browser.new_context(viewport=size, record_video_dir=str(work / name),
                                        record_video_size=size, is_mobile=mobile, has_touch=mobile,
                                        device_scale_factor=1)
                page = c.new_page()
                starts[name] = time.monotonic()
                return c, page

            cap_ctx, cap = ctx("caption", CAPTION, mobile=False)
            host_ctx, host = ctx("host", PANEL)
            a_ctx, a = ctx("phone_a", PANEL)
            b_ctx, b = ctx("phone_b", PANEL)
            cap.set_content(CAPTION_HTML)

            def say(text, hold=0.0):
                cap.evaluate("t => document.getElementById('t').textContent = t", text)
                time.sleep(hold)

            host.goto(url + "/host")
            a.goto(url + "/")
            b.goto(url + "/")
            say("Old Phone Agent v0.1: a host PC and two old phones", 3)
            say("Left: the host's own page. Middle: phone A. Right: phone B.", 3.5)

            say("1. The host shows a single-use pairing code", 1)
            host.click("#code-reviewer")
            expect(host.locator("#code-value")).not_to_have_text("")
            code = re.sub(r"\D", "", host.locator("#code-value").inner_text())
            time.sleep(2)
            say("2. Phone A types the code and pairs as a reviewer", 0.5)
            a.click("#pair-code")
            a.type("#pair-code", code, delay=140)
            a.fill("#pair-name", "Desk phone")
            time.sleep(0.6)
            a.click("#pair-btn")
            expect(a.locator("#jobs-view")).to_be_visible()
            time.sleep(2.5)

            say("3. Host runs Page watch on bundled snapshots of a fictional toy shop", 1)
            host.click("#demo-job")
            card = a.locator("article.job").first
            expect(card.locator(".summary")).to_have_text("Heading removed", timeout=20000)
            time.sleep(1.5)
            say("4. Result: heading removed, price GBP 39.90 unchanged, proposed draft", 6)

            say("5. Save draft tapped twice in a row...", 1.5)
            card.locator("button[data-action=save_draft]").evaluate("b => { b.click(); b.click(); }")
            expect(card.locator(".badge.draft_saved")).to_be_visible()
            conn = sqlite3.connect(db)
            drafts = conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
            conn.close()
            time.sleep(1)
            say(f"...and the database holds exactly {drafts} draft", 4.5)

            say("6. Host makes a desk-display code; phone B pairs read-only", 1)
            host.click("#code-viewer")
            expect(host.locator("#code-role")).to_contain_text("Desk display")
            code_b = re.sub(r"\D", "", host.locator("#code-value").inner_text())
            time.sleep(1.5)
            b.click("#pair-code")
            b.type("#pair-code", code_b, delay=140)
            b.fill("#pair-name", "Shelf display")
            b.click("#pair-btn")
            bcard = b.locator("article.job").first
            expect(bcard.locator(".summary")).to_have_text("Heading removed", timeout=20000)
            time.sleep(1)
            say("7. Phone B shows the same job, with no buttons: read-only", 1)
            bcard.locator(".readonly").scroll_into_view_if_needed()
            time.sleep(4)

            say("8. Manual handoff: plain text you copy into Muse yourself", 1)
            card.locator("button.link").click()
            a.locator("textarea.handoff-text").scroll_into_view_if_needed()
            time.sleep(1.5)
            card.locator("text=Copy text").click()
            time.sleep(2.5)
            say("Nothing is sent for you, and the job status never changes by itself", 1)
            a.locator("a.link-out").scroll_into_view_if_needed()
            time.sleep(4)
            a.evaluate("window.scrollTo(0, 0)")
            b.evaluate("window.scrollTo(0, 0)")

            say("9. The host goes away (sleep, crash, unplugged)...", 1.5)
            host.goto("about:blank")  # leave the app origin so its CSP does not apply
            host.set_content(HOST_STOPPED_HTML)
            server.terminate()
            server.wait(timeout=10)
            expect(a.locator("#banner")).to_be_visible(timeout=20000)
            expect(b.locator("#banner")).to_be_visible(timeout=20000)
            say("...and both phones say so: offline banner + last sync time", 6)
            say("Old Phone Agent: MIT licence. Synthetic data only.", 3)

            for name, c, page in (("caption", cap_ctx, cap), ("host", host_ctx, host),
                                  ("phone_a", a_ctx, a), ("phone_b", b_ctx, b)):
                video = page.video
                c.close()
                videos[name] = Path(video.path())
            browser.close()
    finally:
        if server.poll() is None:
            server.terminate()

    latest = max(starts.values())
    inputs = []
    for name in ("caption", "host", "phone_a", "phone_b"):
        inputs += ["-ss", f"{latest - starts[name]:.2f}", "-i", str(videos[name])]
    graph = ("[1:v][2:v][3:v]hstack=inputs=3[row];[0:v][row]vstack=inputs=2,fps=25,"
             "format=yuv420p[v]")
    DOCS.mkdir(exist_ok=True)
    mp4 = DOCS / "demo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph,
                    "-map", "[v]", "-c:v", "libx264", "-preset", "slow", "-crf", "30",
                    "-profile:v", "high", "-movflags", "+faststart", "-an", str(mp4)], check=True)
    gif = DOCS / "demo.gif"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-filter_complex",
                    "fps=4,scale=720:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=48:"
                    "stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
                    str(gif)], check=True)
    for f in (mp4, gif):
        print(f"{f.relative_to(ROOT)}: {f.stat().st_size / 1e6:.2f} MB")
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
