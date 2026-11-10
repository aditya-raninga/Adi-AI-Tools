#!/usr/bin/env python3
"""Sentinel: one ranked list of next steps across Slack, email, Jira and your CRM.

    python3 run.py                      start Sentinel in your browser (first run opens the Connect screen)
    python3 run.py --demo               try it on the made-up Brightwork Studio agency (no setup needed)
    python3 run.py --check              check your setup and exit

Options
    --no-open                           do not open the browser
    --port N                            use this port (default: settings.ini, else 8765, else any free port)
    --no-ai                             do not use Claude (deterministic ranking and keyword search only)
    --batch                             send the per-client tone reads as one Message Batch (half price, slower)
    --report daily|weekly|portfolio     headless: refresh, write that report, print its path and exit (for schedulers)
    --settings PATH                     use a different settings file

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

from sentinel import first_run, reports
from sentinel.app import Sentinel, anthropic_installed
from sentinel.config import PLUGIN_DIR, TOOL_DIR, load_settings
from sentinel.connectors import BUILTIN, plugins
from sentinel.env import load_env
from sentinel.server import make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Sentinel: one ranked list of next steps across all your client systems.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo agency (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8765)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--batch", action="store_true", help="send tone reads as one Message Batch (half price, can take a while)")
    p.add_argument("--report", choices=sorted(reports.KINDS), help="write this report without starting the web app, then exit")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nSentinel: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed. Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + (f"Claude API key found (ends in ...{key[-4:]})" if key
                                   else "No ANTHROPIC_API_KEY in .env. Sentinel still works: deterministic ranking and keyword search."))
    sp = Path(args.settings)
    if not sp.is_file():
        print(f"{warn}No settings.ini yet. Copy settings.example.ini to settings.ini (your name and clients), or just run "
              "python3 run.py and connect systems in the browser.\n")
        return
    s = load_settings(sp)
    print((ok if s.user_name else warn) + (f"Your name: {s.user_name}" if s.user_name else "Your name is not set ([you] name)"))
    print((ok if s.clients else warn) + f"{len(s.clients)} client(s) in settings.ini")
    for mod in BUILTIN:
        if not s.enabled(mod.ID):
            print(f"{warn}{mod.NAME}: not connected")
            continue
        missing = [f["label"] for f in mod.FIELDS if f["secret"] and not env.get(f["name"]) and "optional" not in f["label"]]
        need = mod.needs()
        line = f"{mod.NAME}: connected" + (f", but missing {', '.join(missing)}" if missing else "") + (f". {need}" if need else "")
        print((warn if missing or need else ok) + line)
    for pid, _ in plugins.discover(PLUGIN_DIR):
        print(f"{ok}Plugin: connectors/{pid}.py")
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status", "/api/briefing"):
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", headers={"X-Sentinel-Token": server.token})
        with urllib.request.urlopen(req, timeout=30) as resp:
            json.loads(resp.read().decode("utf-8"))
    print("  Smoke test passed: the server answered. Stopping (test mode).")
    server.shutdown()
    server.server_close()
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)  # the link is printed promptly even when output goes to a file or a scheduler
    except (AttributeError, ValueError):
        pass
    args = parse_args()
    env = load_env([TOOL_DIR, TOOL_DIR.parent])
    env = first_run.ensure_key(env, TOOL_DIR, demo=args.demo, skip=bool(args.check or args.no_ai or args.report))
    if args.check:
        check_setup(args, env)
        return 0

    app = Sentinel(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, batch=args.batch, env=env)
    if args.report:
        print(f"\nSentinel: writing the {reports.KINDS[args.report].lower()}" + (" (demo data)" if args.demo else ""))
        app.refresh()
        if not app.connected_ids():
            print("  No systems are connected yet. Run python3 run.py and connect them in the browser, or try --demo.")
        for w in app.warnings:
            print(f"  Note: {w}")
        paths = reports.write(args.report, app)
        b = app.briefing(include_all=False)
        print(f"  {b['counts']['total']} open action(s). {b['summary']}")
        print(f"\n  Report: {paths['html']}\n")
        return 0

    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    if args.demo:
        app.refresh()  # the demo is quick; the briefing is ready before the page opens
    elif app.connected_ids():
        app.refresh_async()
    url = server.url()
    print(f"\nSentinel is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print(f"  Open this link (it contains this session's private key): {url}")
    if not args.demo and not app.connected_ids():
        print("  No systems connected yet: the page opens on the Connect screen.")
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
        print("\nStopping Sentinel...")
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
