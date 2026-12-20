#!/usr/bin/env python3
"""Incident Command: an incident console with a merged timeline from alerts and Slack, roles, comms drafts, a status page and postmortems.

    python3 run.py                start Incident Command on your own alerts and Slack incident channels
    python3 run.py --demo         try it on made-up Brightwork Studio incidents (no setup needed)
    python3 run.py --check        check your setup and exit

Options
    --no-open                     do not open the browser
    --port N                      use this port (default 8720; 0 = any free port)
    --no-ai                       do not use Claude (timelines, metrics and template drafts still work)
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

from incident import first_run
from incident.app import App, anthropic_installed
from incident.config import APP_NAME, DEFAULT_PORT, SMOKE_PATHS, TOOL_DIR
from incident.env import load_env
from incident.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME}: see the module docstring for details.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo data (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help=f"port for the local web app (default {DEFAULT_PORT}; 0 = any free port)")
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
    print((ok if key else warn) + ("Claude API key found" if key
                                   else f"No ANTHROPIC_API_KEY in .env. {APP_NAME} still works without Claude (timelines, metrics, template drafts)."))
    app = App(demo=args.demo, no_ai=True, env=env, settings_path=Path(args.settings))
    for line_ok, text in app.check_lines():
        print((ok if line_ok else warn) + text)
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in SMOKE_PATHS:
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", headers={TOKEN_HEADER: server.token})
        with urllib.request.urlopen(req, timeout=30) as resp:
            json.loads(resp.read().decode("utf-8"))
    print("  Smoke test passed: the server answered. Stopping (test mode).")
    server.shutdown()
    server.server_close()
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)  # the link is printed promptly even when output goes to a file
    except (AttributeError, ValueError):
        pass
    args = parse_args()
    env = {} if args.demo else load_env([TOOL_DIR, TOOL_DIR.parent])
    if args.demo and not args.check:
        print("Offline demo. Press Enter to skip optional key setup. Saved keys only apply to your own data.")
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai))
    if args.check:
        check_setup(args, env)
        return 0

    app = App(demo=args.demo, no_ai=args.no_ai, env=env, settings_path=Path(args.settings))
    app.refresh()
    port = args.port if args.port is not None else app.port
    server = make_server(app, port)
    print(f"\n{APP_NAME} is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    for w in app.warnings:
        print(f"  Note: {w}")
    print("  Open this link (it contains this session's private key):")
    print(server.url())
    print("  Press Ctrl+C to stop.\n")
    if os.environ.get(first_run.TEST_NO_KEY_ENV) and sys.stdin.isatty():
        serve_in_thread(server)
        return smoke(server)
    if not args.no_open:
        try:
            webbrowser.open(server.url())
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
