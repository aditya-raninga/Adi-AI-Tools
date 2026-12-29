#!/usr/bin/env python3
"""Autopilot PM: an autonomous PM agent that runs your weekly cadence by calling your other tools over MCP.

    python3 run.py                    open the cockpit; runs call the sibling tools on your own data
    python3 run.py --demo             open the cockpit on the demo (replays recorded runs, or runs siblings in demo mode)
    python3 run.py --check            list the sibling tools found and exit
    python3 run.py --cadence monday   headless: run one cadence now, print the brief and exit (for cron or launchd)

Options
    --no-open                         do not open the browser
    --port N                          use this port (default 8773; 0 = any free port)
    --no-ai                           do not use Claude (rule planner and a plain brief)
    --replay                          with --cadence: replay the recorded demo run instead of calling siblings
    --settings PATH                   use a different settings file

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

from autopilot import agent, first_run
from autopilot.app import SELF, AutopilotApp, anthropic_installed, brief_markdown
from autopilot.config import CADENCES, TOOL_DIR, load_settings
from autopilot.env import load_env
from autopilot.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Autopilot PM: runs your weekly cadence across your other tools.")
    p.add_argument("--demo", action="store_true", help="demo mode: siblings run on their demo data, recorded runs available")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8773; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="list the sibling tools found and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--cadence", choices=sorted(CADENCES), help="run this cadence headless, print the brief and exit")
    p.add_argument("--replay", action="store_true", help="with --cadence: replay the recorded run")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nAutopilot PM: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (optional). Run: python3 -m pip install -r requirements.txt"))
    print((ok if env.get("ANTHROPIC_API_KEY") else warn) + ("Claude API key found" if env.get("ANTHROPIC_API_KEY")
                                                           else "No ANTHROPIC_API_KEY in .env. Runs use the rule planner and a plain brief."))
    s = load_settings(Path(args.settings))
    sibs = agent.discover(s, SELF)
    print((ok if sibs else warn) + f"{len(sibs)} sibling tool(s) with an MCP server in {s.siblings_dir.name}/")
    for sb in sibs:
        print(f"        {sb.folder}")
    print()


def smoke(server) -> int:
    for path in ("/api/status", "/api/siblings"):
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
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai or args.cadence))
    if args.check:
        check_setup(args, env)
        return 0
    app = AutopilotApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env, speed=4.0 if args.cadence else 1.0)
    if args.cadence:
        run = app.start(args.cadence, "replay" if args.replay else "live", wait=True)
        snap = run.snapshot()
        print(brief_markdown(snap))
        print(f"  Saved: output/exports/brief-{run.cadence}-{run.id}.md")
        return 0 if run.status == "done" else 1
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    url = server.url()
    print("\nAutopilot PM is running" + (" in demo mode" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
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
        print("\nStopping Autopilot PM...")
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
