# Architecture decision record: v0.1

Status: accepted for v0.1.0. Date: 2026-12.

## 1. Build an independent project

**Decision:** Old Phone Agent is a standalone, MIT-licensed project. It is
not a client for Meta's Muse assistant and not a fork of nanoMuse.

**Why:**

- **No public API for a personal Muse.** There is no supported way for a
  third-party program to drive someone's own Muse session. The alternatives
  are scraping a logged-in screen or replaying session cookies. Both are
  fragile, against the spirit of the service, and dangerous for the user,
  because the program would have to hold their credentials. So Muse
  appears in exactly one place, the **Manual handoff**:
  - the app shows the task as plain text, with a Copy button and a
    selectable-text fallback;
  - it offers a normal link out to Muse;
  - the user may paste an answer back, which is stored as *their note*.

  The app never infers that the handoff completed, never changes a status
  because of it, never collects cookies and never automates a screen.
- **nanoMuse is a GPL application stack** with a different goal. We want an
  MIT, lightweight desk terminal, so this code base is written from scratch
  and no GPL code was read or copied.
- **The old-browser focus changes every UI decision.** Old phones are stuck
  on old WebKit/Chromium builds. That rules out a modern SPA toolchain, so
  the project ships plain HTML/CSS and a few ES5 scripts, together with a
  published [device test matrix](device-test-matrix.md).

## 2. One origin: FastAPI + SQLite + one worker

- A single Python 3.12 process serves the phone UI (`/`), the owner page
  (`/host`), the JSON API and static files. One origin means no CORS, the
  cookie is `SameSite=Strict`, and the CSP is simply `'self'`.
- Storage is SQLite in WAL mode. Each request opens its own connection.
  Every write is one `BEGIN IMMEDIATE` transaction, so SQLite serialises
  writers. That is what makes claims, decisions and idempotent creates
  atomic without any other locking.
- There is one background worker thread and one uvicorn worker. The pairing
  rate limiter lives in memory, which is correct only because there is
  exactly one process.
- There is no build step. Dependencies are pinned in `requirements.txt`.

## 3. State machines

Processing state and review state are **separate columns**. A job can be
`done` and still `needs_review`, and a later run never erases a decision.

```
proc_state:    scheduled --claim--> running --complete--> done      (one-shot)
                   ^                    |                  
                   +------ recurring ---+--> failed (provider error)

review_state:  none --first result--> needs_review --save_draft--> draft_saved
                                                   \--dismiss----> dismissed

runs.state:    claimed --complete--> succeeded | failed
```

Only the worker moves `review_state` from `none` to `needs_review`. Only a
reviewer device moves it on from there.

## 4. Lease and claim

The worker claims work in one transaction. It takes, in order:

1. a run whose `state = 'claimed'` and whose lease has expired (crash or
   restart recovery): new owner, new expiry, `attempts + 1`;
2. otherwise the oldest job with `proc_state = 'scheduled' AND due_at <= now`.
   For that job it inserts a `runs` row with `UNIQUE(job_id, occurrence)`,
   where `occurrence` is the scheduled due time, and sets the job to
   `running`.

**Completion is fenced.** The run is updated only
`WHERE lease_owner = me AND state = 'claimed'`. A worker that stalled past
its lease cannot overwrite the result of the worker that re-claimed the run.

**Host sleep.** If `now - due_at` is more than the late grace (120 s), the
run and the job are marked `late`. Because of the unique occurrence, the
job still runs only once. A recurring job then jumps to its next future
occurrence: missed occurrences are skipped, not replayed. Tests drive all of
this with an injected clock.

## 5. Idempotency

- **`POST /jobs`** takes a client `request_id`, and
  `jobs.client_request_id` is `UNIQUE`. A retry returns the existing job with
  `200` and `created: false`.
- **`POST /jobs/{id}/decision`** takes `request_id` and `expected_revision`,
  all in one transaction:
  - a known `request_id` from the same device returns the current job, so
    retries are safe;
  - if the revision does not match, or the job is no longer
    `needs_review`, the answer is `409` with the current job;
  - otherwise it inserts the decision and, for a save, the draft
    (`drafts.job_id` is `UNIQUE`), then bumps `revision`.

The phone keeps one request id per intended action. A double tap, or a
retry after a network error, therefore reuses it. A second reviewer racing
the first gets `409`.
- **`GET /jobs?after=cursor`** uses a monotonic change counter (`jobs.seq`),
  so a poll returns only what changed. A demo reset changes an `epoch`
  value, and clients that send an old epoch get the full list with
  `reset: true`.

## 6. Roles

| Role | How you get it | Can |
|---|---|---|
| desk display (`viewer`) | pairing code with `--role viewer` | read jobs |
| reviewer | pairing code with `--role reviewer` | read; save or dismiss drafts; save a handoff note; create jobs |
| host owner | being on the host: the CLI (direct DB access) or an HTTP request from a loopback address | make pairing codes, list and revoke devices, create or reset demo data |

**Decision: owner actions come only from loopback or the CLI. There is no
owner session in v0.1.** This is the smallest surface that works: anyone
who can run commands on the host already owns the data. The cost is that the
owner page cannot be used from a phone. It also means a reverse proxy on the
host would turn every request into "loopback", so the docs say not to use
one. A remote owner session is a roadmap item.

## 7. Threat model

**Assets:**

- paired-device sessions;
- the ability to save or dismiss drafts;
- job results and notes;
- the host itself;
- for HTTPS, the mkcert CA private key.

**Trust boundaries:**

- phone ↔ host over the LAN;
- host ↔ snapshot content, which is untrusted;
- host ↔ the future model output, also untrusted.

| Threat | Mitigation |
|---|---|
| Someone on the Wi-Fi guesses a pairing code | 8 digits, single use, 5 min TTL, stored hashed. Pairing allows 5 tries per minute per client and 30 per 10 minutes across all clients; past the global limit, every open code is invalidated. Wrong, used and expired codes all give the same error. |
| A stolen or lost phone | The owner runs `revoke ID`, which takes effect on the next request. Tokens are 256-bit random values stored hashed. |
| Cookie theft by script (XSS) | `HttpOnly` cookie. No `innerHTML` anywhere (a test enforces this). CSP `script-src 'self'`, no inline scripts. Snapshot HTML is parsed for text only. |
| Cookie sniffing on the LAN | `Secure` cookie, so LAN use needs HTTPS (mkcert). The server warns when it binds to a LAN address without TLS. |
| CSRF from another site | `SameSite=Strict`. Every write needs a matching `Origin` (or `Referer`) and the custom `X-OPA: 1` header. |
| DNS rebinding against the loopback host | Host header allowlist: loopback names, plus the bind address, plus `OPA_ALLOWED_HOSTS`. |
| A desk display tries to write | Roles are checked on the server for each endpoint, giving `403` (tested). |
| A LAN device tries owner actions | Owner endpoints require a loopback client address, giving `403` (tested). |
| A double tap or racing reviewers | Atomic decision with `UNIQUE` draft per job and revision check, giving one draft and `409` for the loser (tested with real threads). |
| A worker crash mid-run | Lease expiry and re-claim, with completion fenced on the lease owner (tested). |
| Hostile snapshot content | Scripts, styles and attributes are dropped. Text is cleaned of control characters and length-capped. It is never executed or rendered as HTML. |
| Hostile model output (Milestone 2) | Stored as length-capped plain text. Never parsed for commands, never applied to drafts or stores, never published (tested with a hostile test double). |
| The Manual handoff leaks credentials | It moves plain text only. It never touches cookies or logged-in screens and never changes status automatically. |
| The CA key leaks | Docs: never copy `rootCA-key.pem`; skip `mkcert -install` on the host; revoke by deleting the CAROOT and removing the profile from phones. |
| Secrets in git | `.gitignore` covers the DB, logs, `certs/` and `.env`. There are no keys in v0.1. |

**Out of scope for v0.1:**

- a hostile host OS (it owns everything);
- physical access to an unlocked paired phone (revoke it);
- a malicious root CA already installed on a phone;
- denial of service from inside the LAN.

## 8. Old-browser floor

The target floor is **iOS 9.3 Safari** and **Android 4.4 (Chrome-based
WebView / Chrome 30+)**. The rules:

- ES5 only: XHR, no `fetch`, no Promises in required paths, no modules;
- `textContent` for all data;
- no CSS custom properties, grid or `gap`;
- `[hidden]` forced with CSS;
- `visibilitychange` with a `webkit` prefix fallback. Without either, the
  page simply keeps polling.

A test lints the scripts for these rules. Real devices have **not** been
tested: see the [device test matrix](device-test-matrix.md).
