#!/usr/bin/env python3
"""Forecast Truth: the sales forecast your evidence supports, next to the one your pipeline claims.

    python3 run.py                start the app in your browser on your own data (my_data/)
    python3 run.py --demo         try it on the made-up Brightwork Studio agency (no setup needed)
    python3 run.py --check        check your setup and exit

Options
    --no-open                     do not open the browser
    --port N                      use this port (default: settings.ini, else 8767; 0 = any free port)
    --no-ai                       do not use Claude (rule-based summaries and keyword search only)
    --batch                       send the per-deal reads as one Message Batch (half price, slower)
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

from forecast import first_run
from forecast.app import ForecastTruth, anthropic_installed
from forecast.config import TOOL_DIR, load_settings
from forecast.env import load_env
from forecast.server import TOKEN_HEADER, make_server, serve_in_thread


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Forecast Truth: an evidence-based sales forecast.")
    p.add_argument("--demo", action="store_true", help="use the built-in demo agency (no setup needed)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser")
    p.add_argument("--port", type=int, help="port for the local web app (default 8767; 0 = any free port)")
    p.add_argument("--check", action="store_true", help="check your setup and exit")
    p.add_argument("--no-ai", action="store_true", help="do not use Claude")
    p.add_argument("--batch", action="store_true", help="send the per-deal reads as one Message Batch")
    p.add_argument("--settings", default=str(TOOL_DIR / "settings.ini"), help="path to your settings file")
    return p.parse_args()


def check_setup(args: argparse.Namespace, env: dict) -> None:
    ok, warn = "  [ok]  ", "  [--]  "
    print("\nForecast Truth: setup check\n")
    print(f"{ok}Python {sys.version.split()[0]}")
    print((ok if anthropic_installed() else warn) + ("Claude add-on installed" if anthropic_installed()
                                                    else "Claude add-on not installed. Run: python3 -m pip install -r requirements.txt"))
    key = env.get("ANTHROPIC_API_KEY", "")
    print((ok if key else warn) + ("Claude API key found" if key else "No ANTHROPIC_API_KEY in .env. The app still works with rule-based summaries."))
    s = load_settings(Path(args.settings))
    print((ok if Path(args.settings).is_file() else warn) + ("settings.ini found" if Path(args.settings).is_file()
                                                             else "No settings.ini (optional). Copy settings.example.ini to change thresholds."))
    folder = s.data_folder
    has = (folder / "deals.csv").is_file()
    print((ok if has else warn) + (f"Your data: {folder.name}/ has deals" if has else
                                   f"No deals yet in {folder.name}/. Start the app and use Import, or copy templates/*.csv there."))
    print((ok if env.get("HUBSPOT_TOKEN") else warn) + ("HubSpot token saved (read-only)" if env.get("HUBSPOT_TOKEN") else "HubSpot not connected (optional)"))
    sf = (TOOL_DIR / "salesforce_token.json").is_file()
    print((ok if sf else warn) + ("Salesforce signed in (read-only)" if sf else "Salesforce not connected (optional)"))
    print()


def smoke(server) -> int:
    """Evals only (first-run check in a real terminal): prove the server answers, then stop instead of serving forever."""
    for path in ("/api/status", "/api/summary"):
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
    app = ForecastTruth(demo=args.demo, settings_path=Path(args.settings), no_ai=args.no_ai, batch=args.batch, env=env)
    port = args.port if args.port is not None else app.s.port
    server = make_server(app, port)
    if args.demo or app.ai_mode() != "live":
        app.refresh()  # quick without live Claude calls: the page opens ready
    else:
        app.refresh_async()
    print("\nForecast Truth is running" + (" on demo data" if args.demo else "") + f" at http://127.0.0.1:{server.port}/")
    if port and server.port != port:
        print(f"  (port {port} was busy, so a free port was used)")
    print("  Open this link (it contains this session's private key):")
    print(f"  {server.url()}")
    if not args.demo and not app.ds.deals and not app.analysing:
        print("  No deals yet: the page opens on the Import screen.")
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
        print("\nStopping Forecast Truth...")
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
