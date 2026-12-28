#!/usr/bin/env python3
"""Team Pulse: team health for project leads. Workload signals, 1:1 prep, recognition and growth, as support, not surveillance.

    python3 run.py                start Team Pulse in your browser on your own team's data (my_data/)
    python3 run.py --demo         try it on the made-up Brightwork Studio team (no setup needed)
    python3 run.py --check        check your setup and exit

Options
    --no-open                     do not open the browser
    --port N                      use this port (default 8771; 0 = any free port)
    --no-ai                       do not use Claude (signals, agendas and answers are still built in code)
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

from pulse import first_run
from pulse.app import PulseApp, anthropic_installed
from pulse.config import TOOL_DIR, load_settings
from pulse.env import load_env
from pulse.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Team Pulse: support signals, 1:1 prep, recognition and growth for your team.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo team (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8771; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nTeam Pulse: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (optional). Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + ("Claude API key found" if key else "No ANTHROPIC_API_KEY in .env. Team Pulse still works without Claude."))
    s = load_settings(Path(args.settings))
    if not Path(args.settings).is_file():
        print(f"{warn}No settings.ini yet (optional). Copy settings.example.ini to settings.ini to connect Jira or Slack.")
    folder = s.data_folder
    team = folder / "team.csv"
    print((ok if team.is_file() else warn) + (f"Team list found ({team.name})" if team.is_file()
                                              else "No my_data/team.csv yet. Copy templates/team_template.csv there and fill it in."))
    for name in ("calendar.csv", "checkins.csv", "recognition.csv", "goals.json", "one_on_ones.json", "jira.json", "slack.json", "activity.csv"):
        if (folder / name).is_file():
            print(f"{ok}{name}")
    for sys_name, cfg, secret in (("Jira", s.jira, "JIRA_API_TOKEN"), ("Slack", s.slack, "SLACK_TOKEN")):
        if (cfg.get("enabled") or "").lower() in ("yes", "true", "1"):
            print((ok if env.get(secret) else warn) + f"{sys_name}: enabled" + ("" if env.get(secret) else f", but {secret} is missing from .env"))
        else:
            print(f"{warn}{sys_name}: not connected (optional)")
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status", "/api/overview"):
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
    app = PulseApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    app.refresh()
    for w in app.warnings:
        print(f"  Note: {w}")
    url = server.url()
    print("\nTeam Pulse is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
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
        print("\nStopping Team Pulse...")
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
