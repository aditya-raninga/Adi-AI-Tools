#!/usr/bin/env python3
"""Auto Time: timesheets drafted from your calendar, commits and tickets, confirmed by you, turned into invoice drafts.

    python3 run.py --demo        try it on the made-up Brightwork Studio agency (no setup needed)
    python3 run.py               run it on your own data (my_data/ files and read-only connections)
    python3 run.py --check       check your setup and exit

Options
    --no-open        do not open the browser
    --port N         use this port (0 = any free port)
    --no-ai          do not use Claude (plain notes; unmatched activity waits for you)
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

from autotime import first_run
from autotime.app import AutoTime, anthropic_installed
from autotime.config import APP_NAME, TOOL_DIR, load_settings
from autotime.env import load_env
from autotime.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: timesheets drafted from your activity.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo agency (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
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
                                   else "No ANTHROPIC_API_KEY in .env. Everything still works with rule-based reads and template drafts."))
    sp = Path(args.settings)
    s = load_settings(sp)
    print((ok if sp.is_file() else warn) + ("settings.ini found" if sp.is_file() else "No settings.ini yet (optional): copy settings.example.ini"))
    folder = s.data_dir
    for name in ("people.csv", "projects.csv"):
        f = folder / name
        print((ok if f.is_file() else warn) + (f"{name} found" if f.is_file() else f"{name} not in {folder.name}/ yet (blank in templates/)"))
    cal = folder / "calendars"
    n = len(list(cal.glob("*.ics"))) if cal.is_dir() else 0
    print((ok if n or s.calendars else warn) + f"Calendars: {n} .ics file(s), {len(s.calendars)} live calendar address(es)")
    if s.github_repos:
        print((ok if env.get("GITHUB_TOKEN") else warn) + f"GitHub: {len(s.github_repos)} repo(s)" + ("" if env.get("GITHUB_TOKEN") else ", but GITHUB_TOKEN is not in .env"))
    if s.jira_site:
        print((ok if env.get("JIRA_API_TOKEN") else warn) + f"Jira: {s.jira_site}" + ("" if env.get("JIRA_API_TOKEN") else ", but JIRA_API_TOKEN is not in .env"))
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop."""
    for path in ("/api/status", "/api/timesheets"):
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
    env = load_env([TOOL_DIR, TOOL_DIR.parent])
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai))
    if args.check:
        check_setup(args, env)
        return 0
    app = AutoTime(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    if args.demo or app.engine is None:
        app.analyse()
    else:
        app.refresh_async()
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
