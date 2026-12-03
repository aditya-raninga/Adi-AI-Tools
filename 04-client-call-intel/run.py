#!/usr/bin/env python3
"""Client Call Intel: delivery-call intelligence. A call library with per-call scorecards (risk, sentiment, talk ratio,
commitments, scope requests), searchable moments, per-account trends and coaching notes.

    python3 run.py --demo               try it on nine made-up Brightwork Studio client calls (no setup needed)
    python3 run.py                      use your own transcripts (my_data/calls/)
    python3 run.py --check              check your setup and exit

Options
    --no-open                           do not open the browser
    --port N                            use this port (default: settings.ini, else 8773; 0 = any free port)
    --no-ai                             do not use Claude (rule-based briefs only)
    --batch                             send the call briefs as one Message Batch (half price, slower)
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

from intel import first_run
from intel.app import IntelApp, anthropic_installed
from intel.config import TOOL_DIR
from intel.env import load_env
from intel.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Client Call Intel: delivery-call intelligence.")
    p.add_argument("--demo", action="store_true", help="use the demo call library (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8773; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--batch", action="store_true", help="send call briefs as one Message Batch (half price, slower)")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nClient Call Intel: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed (only needed for live Claude). Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + (f"Claude API key found (ends in ...{key[-4:]})" if key
                                   else "No ANTHROPIC_API_KEY in .env. Call Intel still works: every score is computed in code; briefs are rule-based."))
    app = IntelApp(demo=args.demo, settings_path=Path(args.settings), no_ai=True, env=env)
    if not args.demo:
        sp = Path(args.settings)
        print((ok if sp.is_file() else warn) + ("settings.ini found" if sp.is_file() else "No settings.ini yet. Copy settings.example.ini and list your team, so the tool knows which side is yours."))
    print((ok if app.calls else warn) + f"{len(app.calls)} call(s) analysed" + ("" if app.calls else ". Put transcripts in my_data/calls/ or import one in the browser."))
    for w in app.warnings:
        print(f"{warn}{w}")
    if app.calls:
        top = max(app.library(), key=lambda c: c["risk"])
        print(f"{ok}Riskiest call: {top['title']} ({top['date']}), risk {top['risk']}")
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status",):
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
    app = IntelApp(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, env=env, batch=args.batch)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    url = server.url()
    print("\nClient Call Intel is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(url)
    print(f"  Claude: {app.ai_mode()}. {len(app.calls)} call(s) analysed.")
    print("  With live Claude enabled, relevant call text is sent to Anthropic. Business systems are never changed.")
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
        print("\nStopping Client Call Intel...")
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
