#!/usr/bin/env python3
"""Schedule AI: plain-English brief -> work breakdown -> critical path -> Gantt, with Monte Carlo dates and what-ifs.

    python3 run.py                start the app in your browser (your own plans, from my_data/plans)
    python3 run.py --demo         try it on the made-up Brightwork Studio plans (no setup needed)
    python3 run.py --check        check your setup and exit

Options
    --no-open                     do not open the browser
    --port N                      use this port (default: settings.ini, else 8708; 0 = any free port)
    --no-ai                       do not use Claude (the schedule maths never needs it)
    --settings PATH               use a different settings file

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

from scheduleai import first_run
from scheduleai.app import ScheduleApp, anthropic_installed
from scheduleai.config import TOOL_DIR, data_dir, load_settings
from scheduleai.env import load_env
from scheduleai.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Schedule AI: critical-path plans with honest dates.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo plans (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8708; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nSchedule AI: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (optional). Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + (f"Claude API key found (ends in ...{key[-4:]})" if key
                                   else "No ANTHROPIC_API_KEY in .env. Everything works; plans from a brief use the rule-based template."))
    sp = Path(args.settings)
    print((ok if sp.is_file() else warn) + ("settings.ini found" if sp.is_file() else "No settings.ini (optional). Copy settings.example.ini to change the port, holidays or Jira."))
    s = load_settings(sp)
    if s.jira_site:
        print((ok if env.get("JIRA_API_TOKEN") else warn) + f"Jira {s.jira_site}, project {s.jira_project or '(not set)'}"
              + ("" if env.get("JIRA_API_TOKEN") else ": add JIRA_API_TOKEN to .env"))
    plans = sorted((data_dir() / "plans").glob("*.json")) if (data_dir() / "plans").is_dir() else []
    print(f"{ok if plans else warn}{len(plans)} plan(s) in my_data/plans" + ("" if plans else " (import one in the app, or try --demo)"))
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop."""
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/status", headers={TOKEN_HEADER: server.token})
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
    app = ScheduleApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    app.analyse_all()  # plans are scheduled and simulated before the page opens
    url = server.url()
    print("\nSchedule AI is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(url)
    for w in app.warnings:
        print(f"  Note: {w}")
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
        print("\nStopping Schedule AI...")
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
