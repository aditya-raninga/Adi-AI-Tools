#!/usr/bin/env python3
"""Account Research: ask about a client or prospect; the agent reads their public pages and answers with numbered citations.

    python3 run.py --demo               try it on the made-up Brightwork Studio accounts (no setup needed)
    python3 run.py                      your own accounts (add them in the app; pages are read politely, read-only)
    python3 run.py --check              check your setup and exit

Options
    --no-open          do not open the browser
    --port N           use this port (0 = any free port)
    --no-ai            do not use Claude (answers are the best-matching sentences, with sources)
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

from research import first_run
from research.app import ResearchApp, anthropic_installed
from research.config import APP_NAME, MY_DATA, TOKEN_HEADER, TOOL_DIR, load_settings
from research.env import load_env
from research.server import make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: research a client or prospect, with numbered citations.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo accounts (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8765; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print(f"\n{APP_NAME}: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed. Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + (f"Claude API key found (ends in ...{key[-4:]})" if key
                                   else "No ANTHROPIC_API_KEY in .env. Research still works: answers are the best-matching sentences, with sources."))
    sp = Path(args.settings)
    s = load_settings(sp)
    print((ok if sp.is_file() else warn) + ("settings.ini found" if sp.is_file() else "No settings.ini yet: copy settings.example.ini to settings.ini"))
    print((ok if s.what_you_sell else warn) + (f"What you sell: {s.what_you_sell}" if s.what_you_sell else "What you sell is not set ([you] what_you_sell)"))
    acc = MY_DATA / "accounts.json"
    n = 0
    if acc.is_file():
        try:
            n = len(json.loads(acc.read_text(encoding="utf-8")).get("accounts", []))
        except ValueError:
            n = -1
    print((ok if n > 0 else warn) + (f"{n} account(s) in my_data/accounts.json" if n > 0 else "No accounts yet: add one in the app (name and website)"))
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop."""
    for path in ("/api/status", "/api/accounts"):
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
    env = load_env([TOOL_DIR, TOOL_DIR.parent])
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai))
    if args.check:
        check_setup(args, env)
        return 0
    app = ResearchApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    url = server.url()
    print(f"\n{APP_NAME} is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(url)
    print("  Read-only: nothing is posted anywhere. Press Ctrl+C to stop.\n")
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
