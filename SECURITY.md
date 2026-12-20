# Security policy

## Reporting a vulnerability

Please report security issues **privately**. Use GitHub's private
vulnerability reporting on this repository: the **Security** tab >
**Report a vulnerability**. Do not open a public issue for something that
could put users at risk.

There is no security email address. GitHub's private reporting is the only
channel.

Please include:

- the version or commit you tested;
- steps to reproduce;
- what you expected and what happened;
- the impact you see.

Please leave out personal data, real addresses and screenshots that show
your LAN details.

We aim to acknowledge a report within 7 days. We will agree a disclosure
date with you, usually within 90 days, sooner if a fix is out.

## Supported versions

Only the latest release on the default branch gets fixes.

## Scope

These are in scope:

- the host server;
- the pairing and session model;
- role enforcement;
- the phone and host pages;
- the CLI;
- the documentation's security advice (for example, the mkcert steps).

The threat model, and what is deliberately out of scope, is in
[docs/architecture.md](docs/architecture.md#threat-model).
