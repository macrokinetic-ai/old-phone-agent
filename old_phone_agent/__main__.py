"""Command line: ``python -m old_phone_agent <command>``.

The CLI runs on the host and talks to the SQLite file directly, so owner
actions (pairing codes, revoking, demo data) never need a network request.
"""

from __future__ import annotations

import argparse
import ipaddress
import sys

from . import __version__, pairing, store
from .clock import system_clock
from .config import Settings
from .db import connect, init_db


def _conn(settings: Settings):
    init_db(settings.db_path)
    return connect(settings.db_path)


def cmd_serve(args, settings: Settings) -> int:
    import uvicorn

    from .app import create_app

    bind = args.host
    try:
        ip = ipaddress.ip_address(bind)
        if not ip.is_loopback and not ip.is_unspecified:
            settings.allowed_hosts.append(bind.lower())
    except ValueError:
        settings.allowed_hosts.append(bind.lower())
    if (args.certfile is None) != (args.keyfile is None):
        print("error: --certfile and --keyfile go together", file=sys.stderr)
        return 2
    if bind not in ("127.0.0.1", "localhost", "::1") and args.certfile is None:
        print(
            "warning: serving on a LAN address without HTTPS. Phones will not keep the\n"
            "         Secure session cookie. See docs/windows-setup.md (mkcert).",
            file=sys.stderr,
        )
    app = create_app(settings)
    scheme = "https" if args.certfile else "http"
    print(f"Old Phone Agent {__version__}")
    print(f"  phone UI : {scheme}://{bind}:{args.port}/")
    print(f"  host page: {scheme}://127.0.0.1:{args.port}/host  (this computer only)")
    print(f"  database : {settings.db_path}", flush=True)
    uvicorn.run(
        app,
        host=bind,
        port=args.port,
        workers=1,
        ssl_certfile=args.certfile,
        ssl_keyfile=args.keyfile,
        log_level=args.log_level,
        server_header=False,
    )
    return 0


def cmd_pair(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        code = pairing.create_code(conn, args.role, system_clock(), args.ttl)
    finally:
        conn.close()
    print(f"Pairing code for a {args.role}: {code['display']}")
    print(f"Single use. Expires {code['expires_at']} (UTC).")
    return 0


def cmd_devices(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        rows = pairing.list_devices(conn)
    finally:
        conn.close()
    if not rows:
        print("No paired devices.")
    for d in rows:
        status = f"revoked {d['revoked_at']}" if d["revoked_at"] else "active"
        print(f"{d['id']:>4}  {d['role']:<8}  {d['name']:<20}  {status}")
    return 0


def cmd_revoke(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        pairing.revoke_device(conn, args.device_id, system_clock())
    except pairing.PairingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"Device {args.device_id} revoked. Its session stops working immediately.")
    return 0


def cmd_demo(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        job = store.create_demo_job(conn, system_clock())
    finally:
        conn.close()
    print(f"Demo job {job['id']} created: {job['title']}")
    print("The running server's worker will check it within a second or two.")
    return 0


def cmd_reset_demo(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        n = store.reset_demo(conn)
    finally:
        conn.close()
    print(f"Removed {n} demo job(s) and their runs, decisions and drafts.")
    print("Devices, pairing codes and non-demo jobs were not touched.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m old_phone_agent", description=__doc__.splitlines()[0])
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--db", help="SQLite file (default: $OPA_DB or data/opa.sqlite3)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="run the host (UI + API + worker)")
    s.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--certfile", help="TLS certificate (PEM), e.g. from mkcert")
    s.add_argument("--keyfile", help="TLS private key (PEM)")
    s.add_argument("--log-level", default="info")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("pair", help="print a single-use pairing code")
    s.add_argument("--role", choices=pairing.ROLES, default="reviewer")
    s.add_argument("--ttl", type=int, default=300, help="seconds until the code expires")
    s.set_defaults(func=cmd_pair)

    s = sub.add_parser("devices", help="list paired devices")
    s.set_defaults(func=cmd_devices)

    s = sub.add_parser("revoke", help="revoke a paired device")
    s.add_argument("device_id", type=int)
    s.set_defaults(func=cmd_revoke)

    s = sub.add_parser("demo", help="create the bundled page-watch demo job")
    s.set_defaults(func=cmd_demo)

    s = sub.add_parser("reset-demo", help="delete demo data only")
    s.set_defaults(func=cmd_reset_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.db:
        settings.db_path = type(settings.db_path)(args.db)
    return args.func(args, settings)


if __name__ == "__main__":
    sys.exit(main())
