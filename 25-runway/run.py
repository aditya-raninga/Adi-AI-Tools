#!/usr/bin/env python3
"""Runway: a 13-week cash forecast (P10/P50/P90) from how your clients really pay, with scenarios and a chase list.

    python3 run.py --demo        try it on the made-up Brightwork Studio agency (no setup needed)
    python3 run.py               run it on your own books (settings.ini: accounting connection or CSV exports)
    python3 run.py --check       check your setup and exit

Options
    --no-open        do not open the browser
    --port N         use this port (0 = any free port)
    --no-ai          do not use Claude (template summary and reminder drafts)
    --settings PATH  use a different settings file

Ctrl+C stops the server. See HOW_TO_USE.md for the full guide.
"""
from __future__ import annotations

import sys

if sys.version_info < (3, 9):
    sys.exit("This tool needs Python 3.9 or newer. Download it from https://www.python.org/downloads/")

import argparse
import json
import os
import urllib.request
import webbrowser
from pathlib import Path

from runway import first_run
from runway.app import Runway, anthropic_installed
from runway.config import APP_NAME, TOOL_DIR, load_settings
from runway.env import load_env
from runway.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: cash forecast, scenarios and late-payer chase list.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo agency (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--connect", action="store_true", help="one-time browser sign-in to Xero, QuickBooks or FreshBooks (read-only), then exit")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print(f"\n{APP_NAME}: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (optional). Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + (f"Claude API key found (ends in ...{key[-4:]})" if key
                                   else "No ANTHROPIC_API_KEY in .env. Everything still works: the forecast is all code; summary and reminders use templates."))
    sp = Path(args.settings)
    if not sp.is_file():
        print(f"{warn}No settings.ini yet: copy settings.example.ini to settings.ini and fill in [money] and [data]. The demo needs nothing.")
        print()
        return
    s = load_settings(sp)
    print(f"{ok}settings.ini found")
    print((ok if s.cash_in_bank is not None or s.accounting != "none" else warn) + "Cash balance: " +
          (f"from {s.accounting.title()}" if s.accounting != "none" else (f"{s.symbol}{s.cash_in_bank:,.0f} (settings.ini)" if s.cash_in_bank is not None else "missing (cash_in_bank)")))
    for label, p in (("Invoices folder", s.invoices_folder), ("Costs file", s.expenses_file), ("Payroll folder", s.payroll_folder),
                     ("Retainers and milestones", s.schedule_file), ("Pipeline", s.pipeline_file), ("Client contacts", s.clients_file)):
        print((ok if p and p.exists() else warn) + f"{label}: " + ("found" if p and p.exists() else "not found (optional)"))
    if s.accounting in ("xero", "quickbooks", "freshbooks"):
        tok = (TOOL_DIR / "accounting_token.json").is_file()
        print((ok if tok else warn) + f"{s.accounting.title()}: " + ("connected (read-only)" if tok else "not signed in yet: run python3 run.py --connect"))
    print()


def connect(sp: Path, env: dict) -> int:
    """One-time read-only sign-in to the accounting tool named in settings.ini (OAuth with PKCE); the token is saved with mode 600."""
    from runway.sources import accounting

    s = load_settings(sp)
    if s.accounting not in accounting.PROVIDERS:
        print("Set connect = xero, quickbooks or freshbooks under [accounting] in settings.ini first.")
        return 1
    try:
        accounting.get_token(s.accounting, env, TOOL_DIR / "accounting_token.json", interactive=True)
    except Exception as exc:
        print(f"Could not connect: {exc}")
        return 1
    print(f"Connected to {s.accounting.title()} (read-only). Run python3 run.py to see your forecast.")
    return 0


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop."""
    for path in ("/api/status", "/api/forecast"):
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", headers={TOKEN_HEADER: server.token})
        with urllib.request.urlopen(req, timeout=60) as resp:
            json.loads(resp.read().decode("utf-8"))
    print("  Smoke test passed: the server answered. Stopping (test mode).")
    server.shutdown()
    server.server_close()
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    args = parse_args()
    env = {} if args.demo else load_env([TOOL_DIR, TOOL_DIR.parent])
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai))
    if args.check:
        check_setup(args, env)
        return 0
    if args.connect:
        if args.demo:
            print("Demo mode uses fictional files and cannot connect accounts.")
            return 1
        return connect(Path(args.settings), env)
    app = Runway(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.port
    server = make_server(app, port)
    app.analyse()
    url = server.url()
    print(f"\n{APP_NAME} is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(url)
    print("  Press Ctrl+C to stop.\n")
    if os.environ.get(first_run.TEST_NO_KEY_ENV) and sys.stdin.isatty():
        serve_in_thread(server)
        return smoke(server)
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print(f"\nStopping {APP_NAME}...")
    finally:
        server.server_close()
    print("Stopped.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(0)
