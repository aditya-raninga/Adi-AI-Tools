#!/usr/bin/env python3
"""Project Brain: a living project wiki built from Slack, Jira, email and meeting notes, with Q&A that cites its sources.

    python3 run.py                start Project Brain on your own projects (settings.ini)
    python3 run.py --demo         try it on two made-up Brightwork Studio projects (no setup needed)
    python3 run.py --check        check your setup and exit

Options
    --no-open                     do not open the browser
    --port N                      use this port (default 8772; 0 = any free port)
    --no-ai                       do not use Claude (the wiki is still built in code; Ask uses keyword search)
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

from brain import first_run
from brain.app import BrainApp, anthropic_installed
from brain.config import TOOL_DIR, load_settings
from brain.connectors import gmail
from brain.env import load_env
from brain.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Project Brain: a living project wiki with cited Q&A.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo projects (no setup needed)")
    p.add_argument("--connect-gmail", action="store_true", help="sign in to Gmail (read-only) once, then exit")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8772; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nProject Brain: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (optional). Run: python3 -m pip install -r requirements.txt"))
    print((ok if env.get("ANTHROPIC_API_KEY") else warn) + ("Claude API key found" if env.get("ANTHROPIC_API_KEY")
                                                           else "No ANTHROPIC_API_KEY in .env. The wiki is still built; Ask uses keyword search."))
    if not Path(args.settings).is_file():
        print(f"{warn}No settings.ini yet. Copy settings.example.ini to settings.ini and add a [project: Name] section.\n")
        return
    s = load_settings(Path(args.settings))
    print((ok if s.projects else warn) + f"{len(s.projects)} project(s) in settings.ini")
    for p in s.projects:
        n = len([x for x in p.notes_folder.glob("*") if x.suffix in (".md", ".txt")]) if p.notes_folder.is_dir() else 0
        print((ok if n else warn) + f"{p.name}: {n} meeting note file(s) in {p.notes_folder.name}/")
    for cid, name, secret in (("slack", "Slack", "SLACK_TOKEN"), ("jira", "Jira", "JIRA_API_TOKEN"), ("gmail", "Gmail", "")):
        if s.enabled(cid):
            missing = secret and not env.get(secret)
            print((warn if missing else ok) + f"{name}: enabled" + (f", but {secret} is missing from .env" if missing else ""))
        else:
            print(f"{warn}{name}: not connected (optional)")
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status", "/api/projects"):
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
    if args.connect_gmail:
        s = load_settings(Path(args.settings))
        ok, detail = gmail.test({**s.connectors.get("gmail", {}), "_tool_dir": str(TOOL_DIR)})
        print(("  Connected: " if ok else "  Not connected: ") + detail)
        return 0 if ok else 1
    app = BrainApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    app.refresh()
    for w in app.warnings:
        print(f"  Note: {w}")
    url = server.url()
    print("\nProject Brain is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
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
        print("\nStopping Project Brain...")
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
