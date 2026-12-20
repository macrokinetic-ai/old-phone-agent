# Old Phone Agent

**Give your old phone a second life.**

Old Phone Agent turns an old phone into a desk terminal for
a small agent that runs on your own PC. The PC (the *host*) does the work. The
phone shows results, and with the reviewer role it lets you save or dismiss a
proposed draft with one big tap. Nothing goes to the cloud.

The phone side is a plain web page: HTML, CSS and a few small ES5 scripts. No
app store, no root or jailbreak, no camera, no always-on microphone. It aims
at the browsers that old phones are stuck on (see the
[device test matrix](docs/device-test-matrix.md)).

![Demo: host page, a reviewer phone and a read-only desk display](docs/demo.gif)

Video version: [docs/demo.mp4](docs/demo.mp4) (about 80 s, synthetic data, fictional shop).

## What works in v0.1.0

v0.1.0 is one vertical slice, the "90-second demo":

- **Host:** Python 3.12, FastAPI and SQLite with one background worker. UI and
  API come from one origin. It binds to `127.0.0.1` by default.
- **Pairing:** a single-use 8-digit code that lasts 5 minutes, printed by the
  CLI or shown on the host page. Pairing is rate limited. Each phone gets a
  revocable session cookie (`Secure`, `HttpOnly`, `SameSite=Strict`).
- **Roles, enforced on the server:**
  - *desk display*: read only.
  - *reviewer*: save or dismiss drafts.
  - *host owner*: pair and revoke. Owner actions come only from the host
    itself (the CLI or loopback).
- **Demo job "Page watch":** compares two bundled snapshots of a fictional
  toy shop. The check is deterministic: "Heading removed", price GBP 39.90
  unchanged, and a proposed draft.
- **Review:** an atomic, idempotent decision. Tapping "Save draft" twice
  stores exactly one draft. Two reviewers tapping at once: one wins and the
  other gets `409`.
- **Phone UI:** works from 320 CSS px, with high contrast and 48 px tap
  targets.
  - It polls every 5 s while visible, refreshes when the page becomes visible
    again, and stops polling while hidden.
  - It shows "Last sync hh:mm", plus a red offline banner when the host
    cannot be reached.
- **Manual handoff:** shows the task as plain text, with a Copy button and a
  selectable-text fallback, plus a link out to Muse. You can paste the answer
  back as your own note. Nothing is automated and the job status never
  changes by itself.
- **Worker:** claims work in a transaction with a lease. After a crash or
  restart, an expired lease is claimed again. A job that was due while the
  host slept runs once and is marked *late*.
- **Model adapter:** an interface stub for Milestone 2. There is no model, no
  key, no cloud and no network.

## UNTESTED on real devices

> **Read this before you rely on it.** Every automated browser check so far
> ran in **Playwright Chromium emulating a 320 px phone** on a desktop OS.
> No real old iPhone or Android phone has run this build yet. The ES5-only
> JavaScript, the CSS choices and the HTTPS steps all aim at the floor in
> [docs/device-test-matrix.md](docs/device-test-matrix.md). Until someone
> fills in that table, treat every row as **not yet tested**.

These things have not been checked on any real phone:

- iOS Safari 9-12 and old Android WebViews: page rendering, tap targets and
  the `visibilitychange` behaviour
- Copy to clipboard: there is a fallback, but old iOS may only select the text
- installing and removing the mkcert root CA on old iOS and Android versions
- TLS handshakes from old phones to the host
- the Windows setup steps on a real Windows PC. CI runs the test suite on
  `windows-latest`, but nobody has followed the manual LAN/HTTPS guide
  end to end.

## 90-second demo walkthrough (one computer)

Install first: see the quick start below. Then, from the repo folder:

1. Start the host: `python -m old_phone_agent serve`
2. In Chrome, Edge or Firefox, open `http://127.0.0.1:8000/host` and press
   **Reviewer code**. You can also run `python -m old_phone_agent pair` in a
   second terminal.
3. Open `http://127.0.0.1:8000/` in a narrow window (or the browser's device
   toolbar at 320-375 px). This is **phone A**. Type the code and press **Pair**.
4. On the host page press **Create demo job** (or run
   `python -m old_phone_agent demo`). Within a second or two, phone A shows
   **Heading removed** and **Price: GBP 39.90 (unchanged)**, with a proposed
   draft.
5. Tap **Save draft**, then tap it again. Exactly one draft is stored.
6. Press **Desk display code** on the host page. Open
   `http://127.0.0.1:8000/` in a private/incognito window (**phone B**) and
   pair it. It shows the same job with no buttons, as a read-only desk display.
7. On phone A, tap **Show manual handoff**. You can copy the text, open
   Muse, and paste an answer back as a note. The status does not change.
8. Stop the host with `Ctrl+C`. Within about 5 seconds both phones show the
   red **Offline** banner with the last sync time.

Start again with `python -m old_phone_agent reset-demo`. It deletes demo jobs
and their runs, decisions and drafts. It leaves devices and anything else
alone.

## Quick start: Windows (main platform)

The full guide is [docs/windows-setup.md](docs/windows-setup.md). It covers
the firewall rule, mkcert HTTPS for phones, and how to remove the certificate
afterwards.

```powershell
git clone https://github.com/macrokinetic-ai/old-phone-agent.git
cd old-phone-agent
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m old_phone_agent serve
```

The reference host is a Windows PC with an RTX 3050 8 GB. v0.1 does **not**
use the GPU. The GPU is for the Milestone 2 local model adapter. Any PC that
runs Python 3.12 is enough for v0.1.

## Quick start: macOS / Linux

```bash
git clone https://github.com/macrokinetic-ai/old-phone-agent.git
cd old-phone-agent
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m old_phone_agent serve
```

Then follow the walkthrough above. To reach the host from a phone on your
Wi-Fi, serve over HTTPS on your LAN address. The phone needs HTTPS because
the session cookie is `Secure`. Run `mkcert` without `-install`, then:

```bash
mkdir -p certs
mkcert -cert-file certs/host.pem -key-file certs/host-key.pem 192.168.1.20
python -m old_phone_agent serve --host 192.168.1.20 --port 8443 \
  --certfile certs/host.pem --keyfile certs/host-key.pem
```

Put your own LAN address in place of `192.168.1.20`. Installing the root CA
on a test phone, and removing it afterwards, is the same as in the
[Windows guide](docs/windows-setup.md#4-trust-the-certificate-on-test-phones).

### Commands

| Command | What it does |
|---|---|
| `python -m old_phone_agent serve [--host H] [--port P] [--certfile F --keyfile K]` | run UI + API + worker (one process) |
| `python -m old_phone_agent pair --role reviewer\|viewer` | print a single-use pairing code |
| `python -m old_phone_agent devices` | list paired phones |
| `python -m old_phone_agent revoke ID` | revoke a phone's session immediately |
| `python -m old_phone_agent demo` | create the Page watch demo job |
| `python -m old_phone_agent reset-demo` | delete demo data only |

Settings come from environment variables:

- `OPA_DB`: SQLite path. The default is `data/opa.sqlite3`, which is
  git-ignored.
- `OPA_ALLOWED_HOSTS`: extra Host names, comma separated. Use it when you
  bind to `0.0.0.0`.
- `OPA_HANDOFF_URL`: the Manual handoff link (empty by default, which hides it; the Copy button still works). We do not ship a default address: set it to the assistant's official web address that you use yourself.
- `OPA_MODEL`: `none` (the default) or `local` (the Milestone 2 stub, which
  is always unavailable).

### Run the tests

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest
```

`tests/e2e` drives the phone UI at 320 px in Chromium. It skips itself if
the browser is not installed. GitHub Actions runs everything on Ubuntu,
Windows and macOS with Python 3.12.

## Security model (summary)

The full threat model is in [docs/architecture.md](docs/architecture.md#threat-model).

- **Loopback by default.** LAN access is opt-in: bind to an address and use
  HTTPS. Host headers are checked against an allowlist, which blocks DNS
  rebinding.
- **Pairing:** an 8-digit code that is used once, lasts 5 minutes and is
  stored only as a hash.
  - Each client gets 5 attempts a minute.
  - Across all clients there are 30 attempts per 10 minutes. Past that, every
    open code is invalidated.
- **Sessions:** a random 256-bit token in a `Secure; HttpOnly;
  SameSite=Strict` cookie. Only its hash is stored. The owner can revoke it
  at any time, and it stops working on the next request.
- **Writes** need a matching `Origin` (or `Referer` when the browser omits
  `Origin`) and an `X-OPA: 1` header.
- **Roles are checked on the server for every request.** A desk display
  cannot write. Owner actions (pairing codes, revoke, demo data) work only
  from the host itself, through the CLI or loopback. There is no remote owner
  login in v0.1. Do not put a reverse proxy in front of the host, because it
  would make every request look like loopback.
- **Untrusted text:**
  - Snapshot HTML is parsed for text only. Its scripts never run and it is
    never rendered as HTML.
  - The UI writes every value with `textContent`. There is no `innerHTML`,
    and a test enforces that.
  - The CSP allows only `'self'` scripts.
- **No auto-anything.** Model output (Milestone 2) is shown as plain text and
  never executes commands or changes a store. Nothing is published
  automatically. The Manual handoff never infers completion, collects
  cookies or automates a logged-in screen.
- **Nothing private in git.** The database, logs and certificates are
  git-ignored.

Report vulnerabilities privately: see [SECURITY.md](SECURITY.md).

## Roadmap

The 2027 roadmap is tracked as GitHub issues labelled `roadmap-2027`. It
covers:

- a real-device test matrix
- the Milestone 2 local model adapter on the host GPU
- a real HTTP page watch that respects robots.txt and rate limits
- more job types
- a Windows service with autostart
- a kiosk mode with screen-burn mitigation

## Licence

[MIT](LICENSE). Copyright (c) 2026 MacroKinetic MediaTech Limited.

## Credits

Benny Chan – MacroKinetic MediaTech Limited, London

## Trademarks

Compatibility: the Manual handoff can link out to Meta's Muse assistant, used
by hand in your own browser. Muse and Meta are trademarks of their owners.
This project is independent: it is not affiliated with, endorsed by or
sponsored by Meta, Apple or Google. iPhone is a trademark of Apple Inc.
Android is a trademark of Google LLC. These names appear only to describe
compatibility.
