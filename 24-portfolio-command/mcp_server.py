#!/usr/bin/env python3
"""MCP server for Portfolio Command. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add portfolio-command -- python3 /full/path/to/24-portfolio-command/mcp_server.py
    claude mcp add portfolio-command-demo -- python3 /full/path/to/24-portfolio-command/mcp_server.py --demo

Tools
    run_portfolio_command()      score every project, make the calls, rank the queue, total the scenarios; writes output/latest.json
    get_calls(decision?)         the continue / fix / pause / kill calls with reasons (from output/latest.json)
    get_queue()                  proposed projects ranked by cost of delay (CD3), funded or waiting (from output/latest.json)
    compare_scenarios()          As is versus Recommended totals (from output/latest.json)

Nothing here changes the portfolio or any other system. run_portfolio_command writes only output/latest.json.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from portfolio.app import PortfolioApp  # noqa: E402
from portfolio.env import load_env  # noqa: E402
from portfolio.first_run import KEY_NAME, TEST_NO_KEY_ENV  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "portfolio-command", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[PortfolioApp] = None


def app() -> PortfolioApp:
    global _APP
    if _APP is None:
        env = load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(TEST_NO_KEY_ENV):
            env.pop(KEY_NAME, None)
        _APP = PortfolioApp(demo=DEMO, settings_path=TOOL_DIR / "settings.ini", env=env)
    return _APP


def _latest() -> dict:
    f = app().out_dir / "latest.json"
    if not f.is_file():
        app().write_latest()
    return json.loads(f.read_text(encoding="utf-8"))


def run_portfolio_command() -> dict:
    b = app().brief()
    d = _latest()
    rec = d["scenarios"]["Recommended"]
    return {"demo": d["demo"], "ai": d["ai"], "headline": b["headline"], "capacity_fte": d["capacity_fte"],
            "calls": {k: [c["id"] for c in d["calls"] if c["decision"] == k] for k in ("continue", "fix", "pause", "kill", "review")},
            "freed_fte": rec["freed_fte"], "budget_saved": rec["budget_saved"], "funded_from_queue": [q["id"] for q in d["queue"] if q["funded"]],
            "injection_flags": d["injection_flags"]}


def get_calls(decision: str = "") -> dict:
    if decision and decision not in ("continue", "fix", "pause", "kill", "review"):
        raise ValueError("decision must be continue, fix, pause, kill or review")
    return {"calls": [c for c in _latest()["calls"] if not decision or c["decision"] == decision],
            "sensitivity": [f for f in _latest()["sensitivity"] if not decision or f["decision"] == decision]}


def get_queue() -> dict:
    return {"queue": _latest()["queue"]}


def compare_scenarios() -> dict:
    return {"scenarios": _latest()["scenarios"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_portfolio_command": {"fn": run_portfolio_command, "readOnly": False, "schema": _schema({}),
                              "description": "Score every project, make the continue/fix/pause/kill calls, rank the queue by cost of delay and total the scenarios."},
    "get_calls": {"fn": get_calls, "readOnly": True,
                  "schema": _schema({"decision": {"type": "string", "enum": ["continue", "fix", "pause", "kill", "review"]}}),
                  "description": "The calls with score, odds, value ratio and reasons, plus any that flip when a hand-set constant moves 20%."},
    "get_queue": {"fn": get_queue, "readOnly": True, "schema": _schema({}),
                  "description": "Proposed projects ranked by CD3 (cost of delay per week / weeks to deliver), funded or waiting."},
    "compare_scenarios": {"fn": compare_scenarios, "readOnly": True, "schema": _schema({}),
                          "description": "People, budget, risk-adjusted value, freed capacity and waiting cost for each scenario."},
}


def _call(params: dict) -> dict:
    tool = TOOLS.get(params.get("name", ""))
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {params.get('name')}"}], "isError": True}
    try:
        fn: Callable[..., Any] = tool["fn"]
        result = json.loads(json.dumps(fn(**(params.get("arguments") or {})), default=str))
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}], "structuredContent": result, "isError": False}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Portfolio Command scores projects and says which to fund, fix, pause or kill. Start with run_portfolio_command."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                           "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}} for n, t in TOOLS.items()]}
    if method == "tools/call":
        return _call(msg.get("params") or {})
    raise LookupError(method)


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if "id" not in msg:
            continue
        try:
            _send({"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)})
        except LookupError:
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"Method not found: {msg.get('method')}"}})
        except Exception as exc:
            _send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": str(exc)}})


if __name__ == "__main__":
    main()
