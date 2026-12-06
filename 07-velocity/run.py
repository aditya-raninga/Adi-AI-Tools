#!/usr/bin/env python3
"""Velocity: a keyboard-first issue tracker with a plain-English command bar. Runs on your computer.

    python3 run.py              start Velocity in your browser (your own workspace, saved in my_data/)
    python3 run.py --demo       try it on the made-up Brightwork Studio agency (no setup needed)
    python3 run.py --check      check your setup and exit

Options
    --no-open                   do not open the browser
    --port N                    use this port (default: settings.ini, else 8765; 0 = any free port)
    --no-ai                     do not use Claude (the command bar uses its built-in rules)
    --settings PATH             use a different settings file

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

from velocity import first_run
from velocity.app import Velocity, anthropic_installed
from velocity.config import APP_NAME, TOOL_DIR, data_dir, load_settings
from velocity.env import load_env
from velocity.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Velocity: a keyboard-first issue tracker with a plain-English command bar.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo workspace (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8765, 0 = any free port)")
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
                                   else "No ANTHROPIC_API_KEY in .env. Velocity still works: the command bar uses its built-in rules."))
    sp = Path(args.settings)
    s = load_settings(sp)
    print((ok if sp.is_file() else warn) + (f"settings.ini found (workspace: {s.workspace}, issue prefix {s.key_prefix})" if sp.is_file()
                                            else "No settings.ini yet (optional). Copy settings.example.ini to settings.ini to name your workspace."))
    ws = data_dir() / "workspace.json"
    if ws.is_file():
        try:
            n = len(json.loads(ws.read_text(encoding="utf-8")).get("issues", []))
            print(f"{ok}Your workspace: {n} issue(s) in my_data/workspace.json")
        except ValueError:
            print(f"{warn}my_data/workspace.json is not valid JSON. Restore it from an export.")
    else:
        print(f"{warn}No workspace yet. It is created the first time you run python3 run.py.")
    jt = env.get("JIRA_API_TOKEN")
    print((ok if (s.jira_site and jt) else warn) + (f"Jira import set up for {s.jira_site} (read-only)" if (s.jira_site and jt)
                                                   else "Jira import not set up (optional): use Import in the app."))
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status", "/api/issues"):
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
    app = Velocity(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    app.write_latest()
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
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
