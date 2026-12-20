# Device test matrix

This page publishes which phones and browsers Old Phone Agent targets, and
what has actually been tested on each.

**Current state (v0.1.0): only the Playwright Chromium emulation at 320 CSS px
has been run.** Every real-device row is **not yet tested**. Please help fill
in this table: open an issue with the device, OS version, browser and what
you saw.

## Target floor

| | Floor we write code for | Why |
|---|---|---|
| iPhone | iOS 9.3, Safari | the last OS for iPhone 4S; also covers iPhone 5 (iOS 10), 5s/6 (iOS 12), 6s/7 (iOS 15) |
| Android | 4.4 KitKat, Chrome-based WebView / Chrome 30+ | first Chromium-based WebView; TLS 1.2 on by default |
| Below the floor | best effort, not designed for | e.g. Android 4.0-4.3 stock browser (no TLS 1.2 by default; no `visibilitychange`) |

How the code stays inside the floor:

- **JavaScript:**
  - ES5 only, in four small classic scripts (no modules, no build step).
  - Network calls use `XMLHttpRequest` with a manual timeout.
  - Data reaches the page only through `textContent` and `setAttribute`.
  - Timestamps are parsed by hand, because `Date.parse` of ISO strings is
    unreliable on old WebKit.
  - Request ids use `crypto.getRandomValues`, with a `Math.random`
    fallback.
- **Visibility:**
  - It uses `document.hidden` and `visibilitychange`, falling back to
    `webkitHidden` and `webkitvisibilitychange`.
  - If neither exists, the page polls every 5 s all the time.
- **CSS:**
  - There are no custom properties, no grid and no `gap`.
  - `[hidden]` is forced with `display: none !important`.
  - `position: sticky` (with a `-webkit-` prefix) is used only for the
    offline banner. Browsers without it just leave the banner at the top
    of the page.
  - Body text is 18 px; inputs are at least 16 px, so iOS does not zoom.
- **Clipboard:**
  - It tries `navigator.clipboard` (secure contexts only), then
    `execCommand('copy')`.
  - If both fail, it selects the text and asks the user to use the phone's
    own Copy option.
- **TLS:** Python 3.12's defaults require TLS 1.2+, which iOS 9 and Android
  4.4 support.

`tests/test_static_conservative.py` lints the scripts and CSS for features
outside this floor. It is a cheap guard, not proof. Only real devices can
prove it.

## Results

Legend: **pass**, **fail** (with an issue link), **not yet tested**.

| # | Device (example) | OS | Browser | Pair | Job + result | Save draft x2 = 1 draft | Read-only display | Offline banner | Polling stops when hidden | Copy / fallback | CA install + removal | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | Playwright emulation, 320x640 CSS px, desktop runner | Ubuntu / Windows / macOS (CI) | Chromium (Playwright 1.66.1) | pass | pass | pass | pass | pass | pass (simulated `document.hidden`) | pass (desktop clipboard) | n/a | **pass (emulation only)** |
| 1 | iPhone 4S | iOS 9.3.x | Safari | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 2 | iPhone 5 | iOS 10.3.x | Safari | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 3 | iPhone 5s / 6 | iOS 12.5.x | Safari | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 4 | iPhone 6s / 7 | iOS 15.x | Safari | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 5 | iPad mini 2 | iOS 12.5.x | Safari | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 6 | Android 4.4 phone (e.g. Galaxy S4 class) | Android 4.4 | Chrome / WebView | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 7 | Android 5-6 phone (e.g. Moto G 2nd/3rd gen class) | Android 5.1 / 6.0 | Chrome | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 8 | Android 7-8 phone | Android 7.0 / 8.1 | Chrome | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 9 | Android 9-10 phone | Android 9 / 10 | Chrome, Firefox | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |
| 10 | Old Android tablet | Android 4.4-7 | stock browser | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested | not yet tested |

Row 0 is what `tests/e2e/test_phone_ui.py` checks on every CI run, on all
three OSes:

- pairing through the UI;
- the job result text;
- a double tap that leaves exactly one draft (checked in SQLite);
- a second browser context that has no action buttons and gets `403` on a
  forged write;
- the Manual handoff (copy, and a paste-back note that leaves the status
  alone);
- no polling while `document.hidden` is simulated, and an immediate refresh
  on return;
- the offline banner after the server process stops;
- no horizontal scroll at 320 px.

It cannot test a real screen lock, a phone's clipboard or certificate trust.

## What only a real old phone can prove

- that the ES5 scripts actually parse and run on that engine, with no
  missed syntax or API;
- layout, font rendering and tap-target size on the physical screen;
- `visibilitychange` when the screen locks or the app switches, and whether
  the OS freezes timers in the background;
- the TLS handshake with the host's mkcert certificate (ciphers, TLS
  version);
- that installing the CA profile, trusting it, and removing it works as the
  [Windows guide](windows-setup.md#4-trust-the-certificate-on-test-phones)
  describes;
- clipboard behaviour, and what the selectable-text fallback looks like;
- whether the `Secure` / `HttpOnly` / `SameSite=Strict` cookie persists
  across reboots and home-screen launches;
- battery and heat when the phone polls every 5 s all day;
- screen burn-in on old OLED panels.

## How to report a result

Open an issue titled `Device test: <device> / <OS> / <browser>`. Include:

- which columns passed or failed;
- screenshots, with your LAN address blurred;
- anything odd.

Please do not include personal data.
