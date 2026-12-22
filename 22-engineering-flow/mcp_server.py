#!/usr/bin/env python3
"""MCP server for Engineering Flow.

Lets Claude Desktop, Claude Code or any MCP client compute delivery metrics and read them. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add engineering-flow -- python3 /full/path/to/22-engineering-flow/mcp_server.py
    claude mcp add engineering-flow-demo -- python3 /full/path/to/22-engineering-flow/mcp_server.py --demo

Tools
    run_engineering_flow(team?, weeks?)   compute DORA and flow metrics plus the verified flow review; writes output/latest.json
    get_dora()                            the four DORA metrics with bands, from output/latest.json
    get_cycle_and_waits()                 PR cycle stages and where Jira work waits, from output/latest.json
    get_allocation_and_wip()              investment allocation and work in progress, from output/latest.json

Nothing here changes anything in GitHub or Jira. run_engineering_flow writes only output/latest.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from flow.app import App  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "engineering-flow", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[App] = None


def app() -> App:
    global _APP
    if _APP is None:
        _APP = App(demo=DEMO)
        _APP.load()
    return _APP


def _latest() -> dict:
    path = app().out_dir / "latest.json"
    if not path.is_file():
        raise ValueError("No metrics yet. Call run_engineering_flow first.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_engineering_flow(team: str = "", weeks: int = 12) -> dict:
    a = app()
    if not a.has_data():
        raise ValueError("No data loaded. Connect GitHub or Jira, or import CSVs, in the app (python3 run.py), or use --demo.")
    if weeks not in (4, 8, 12):
        raise ValueError("weeks must be 4, 8 or 12")
    teams = a.status()["teams"]
    if team:
        match = next((t for t in teams if team.lower() in t.lower()), None)
        if match is None:
            raise ValueError(f"No team matching '{team}'. Teams: {', '.join(teams)}")
        team = match
    r = a.metrics(team, weeks)
    x = a.review(team, weeks)
    return {"demo": a.demo, "window": r["window"], "dora": r["dora"], "cycle_hours": r["cycle"]["overall"],
            "flow_efficiency": r["waits"]["flow_efficiency"], "headline": x.get("headline"),
            "findings": [{k: f.get(k) for k in ("title", "detail", "metric", "severity", "evidence")} for f in x.get("findings", [])],
            "recommendations": x.get("recommendations", []), "explained_by": x.get("mode"),
            "numbers_verified": f"{x.get('numbers_verified', 0)}/{x.get('numbers_checked', 0)}"}


def get_dora() -> dict:
    d = _latest()
    return {"window": d.get("window"), "dora": d.get("dora")}


def get_cycle_and_waits() -> dict:
    d = _latest()
    return {"cycle_hours": d.get("cycle"), "waits": d.get("waits")}


def get_allocation_and_wip() -> dict:
    d = _latest()
    return {"allocation_percent": d.get("allocation"), "wip": d.get("wip")}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_engineering_flow": {
        "fn": run_engineering_flow, "readOnly": False,
        "description": "Compute DORA (deploy frequency, lead time, change failure rate, time to restore) and flow metrics (PR cycle stages, "
                       "waits, WIP, allocation) with a plain-English review whose numbers are all checked. Optionally one team and 4/8/12 weeks.",
        "schema": _schema({"team": {"type": "string", "description": "Team name or part of it (optional)"},
                           "weeks": {"type": "integer", "enum": [4, 8, 12]}})},
    "get_dora": {"fn": get_dora, "readOnly": True, "description": "The four DORA metrics with their bands, from the last run.", "schema": _schema({})},
    "get_cycle_and_waits": {"fn": get_cycle_and_waits, "readOnly": True,
                            "description": "Median PR hours per stage (coding, pickup, review, deploy) per team, and time per Jira status with flow efficiency.",
                            "schema": _schema({})},
    "get_allocation_and_wip": {"fn": get_allocation_and_wip, "readOnly": True,
                               "description": "Share of finished work by Feature/Bug/Tech debt/KTLO per team, and work in progress per person.",
                               "schema": _schema({})},
}


def _tool_list() -> dict:
    return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                       "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}}
                      for n, t in TOOLS.items()]}


def _call(params: dict) -> dict:
    tool = TOOLS.get(params.get("name", ""))
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {params.get('name')}"}], "isError": True}
    try:
        fn: Callable[..., Any] = tool["fn"]
        result = fn(**(params.get("arguments") or {}))
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}], "structuredContent": result, "isError": False}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Engineering Flow measures how a delivery team ships. Start with run_engineering_flow."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return _tool_list()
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
