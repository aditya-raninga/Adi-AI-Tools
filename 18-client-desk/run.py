#!/usr/bin/env python3
"""Client Desk: a request desk for client tickets. Queue, AI triage, scope checks against the SOW, macros and reply drafts, SLA timers.

    python3 run.py --demo               try it on the made-up Brightwork Studio desk (no setup needed)
    python3 run.py                      your own tickets (my_data/ tickets CSV or support mailbox .mbox, and/or Gmail read-only)
    python3 run.py --check              check your setup and exit

Options
    --no-open          do not open the browser
    --port N           use this port (0 = any free port)
    --no-ai            do not use Claude (rule-based triage and macros)
    --batch            send the triage as one Message Batch (half price, slower)
    --connect-gmail    sign in to Gmail once (read-only) and exit
    --settings PATH    use a different settings file

Ctrl+C stops the server. See HOW_TO_USE.md.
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

from desk import first_run
from desk.app import DeskApp, anthropic_installed
from desk.config import APP_NAME, MY_DATA, TOKEN_HEADER, TOOL_DIR, load_settings
from desk.env import load_env
from desk.mail import gmail_connect, gmail_needs
from desk.server import make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: a request desk for client tickets. Drafts only; never sends.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo desk (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8765; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--batch", action="store_true", help="send the triage as one Message Batch (half price)")
    p.add_argument("--connect-gmail", action="store_true", help="sign in to Gmail (read-only) and exit")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print(f"\n{APP_NAME}: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed. Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + ("Claude API key configured" if key
                                   else "No ANTHROPIC_API_KEY in .env. The desk still works: rule-based triage and macros."))
    sp = Path(args.settings)
    s = load_settings(sp)
    print((ok if sp.is_file() else warn) + ("settings.ini found" if sp.is_file() else "No settings.ini yet: copy settings.example.ini to settings.ini"))
    print((ok if s.team_domains else warn) + (f"Your team's domains: {', '.join(s.team_domains)}" if s.team_domains else "Your email domain is not set ([you] email_domains)"))
    acc = MY_DATA / "accounts.json"
    print((ok if acc.is_file() else warn) + ("my_data/accounts.json found" if acc.is_file()
                                             else "No my_data/accounts.json: copy templates/accounts_template.json there (clients, SOW scope)"))
    boxes = sorted(p.name for p in MY_DATA.glob("*") if p.suffix.lower() in (".mbox", ".csv", ".json") and p.name not in ("team.json", "accounts.json", "macros.json")) if MY_DATA.is_dir() else []
    print((ok if boxes else warn) + (f"Mail files: {', '.join(boxes)}" if boxes else "No tickets: put tickets.csv (templates/tickets_template.csv) or a support .mbox in my_data/"))
    if s.gmail:
        need = gmail_needs()
        token = (TOOL_DIR / "google_token.json").is_file()
        print((warn if need or not token else ok) + (need or ("Gmail connected (read-only)" if token else "Gmail enabled but not signed in: run python3 run.py --connect-gmail")))
    else:
        print(f"{warn}Gmail not enabled ([gmail] enabled = yes in settings.ini)")
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop."""
    for path in ("/api/status", "/api/queue"):
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", headers={TOKEN_HEADER: server.token})
        with urllib.request.urlopen(req, timeout=30) as resp:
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
    if args.demo and args.connect_gmail:
        sys.exit("Gmail sign-in is disabled in demo mode.")
    env = load_env([TOOL_DIR, TOOL_DIR.parent])
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai or args.connect_gmail))
    if args.check:
        check_setup(args, env)
        return 0
    if args.connect_gmail:
        s = load_settings(Path(args.settings))
        need = gmail_needs()
        if need:
            print(need)
            return 1
        try:
            print(f"Connected to {gmail_connect(TOOL_DIR, s.gmail_credentials)} (read-only). Set [gmail] enabled = yes in settings.ini.")
        except Exception as exc:
            print(f"Gmail: {exc}")
            return 1
        return 0

    app = DeskApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env, batch=args.batch)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    if args.demo:
        app.refresh()
    else:
        app.refresh_async()
    url = server.url()
    print(f"\n{APP_NAME} is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(url)
    print("  Replies are never sent from here. Press Ctrl+C to stop.\n")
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
