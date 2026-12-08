#!/usr/bin/env python3
"""MCP server for Team Planner (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add team-planner -- python3 /full/path/to/10-team-planner/mcp_server.py
    claude mcp add team-planner-demo -- python3 /full/path/to/10-team-planner/mcp_server.py --demo

Tools
    run_planner()              replan everyone's week now, write output/latest.json, return the headline
    get_at_risk()              late, unscheduled and at-risk tasks with planned finish vs deadline (read-only)
    get_week(person)           one person's planned blocks and load this week (read-only)
    get_people()               load, free time and risk counts per person (read-only)

Nothing here changes any calendar or other system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from planner.app import Planner  # noqa: E402
from planner.config import output_dir  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "team-planner", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[Planner] = None


def app() -> Planner:
    global _APP
    if _APP is None:
        _APP = Planner(demo=DEMO, no_ai=True)
    return _APP


def latest() -> dict:
    path = output_dir() / "latest.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if bool(data.get("demo")) == DEMO:
            return data
    app()
    return json.loads(path.read_text(encoding="utf-8"))


def run_planner() -> dict:
    a = app()
    a.replan()
    d = json.loads((output_dir() / "latest.json").read_text(encoding="utf-8"))
    return {k: d[k] for k in ("workspace", "generated_at", "demo", "counts", "brief", "injection_flags")}


def get_at_risk() -> dict:
    return {"tasks": latest()["risky_tasks"]}


def get_week(person: str) -> dict:
    d = latest()
    p = next((x for x in d["people"] if person.lower() in (x["id"].lower(), x["name"].lower()) or x["name"].lower().startswith(person.lower())), None)
    if p is None:
        raise ValueError(f"No one matching '{person}'. Team: " + ", ".join(x["name"] for x in d["people"]))
    titles = {t["id"]: t["title"] for t in d["tasks"]}
    return {"person": p, "blocks": [dict(b, title=titles.get(b["task"], "")) for b in d["blocks"] if b["person"] == p["id"]][:80]}


def get_people() -> dict:
    return {"people": latest()["people"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_planner": {"fn": run_planner, "readOnly": False, "schema": _schema({}),
                    "description": "Replan every person's week from tasks and calendars (computed in code) and save output/latest.json."},
    "get_at_risk": {"fn": get_at_risk, "readOnly": True, "schema": _schema({}),
                    "description": "Tasks that are late, unscheduled or at risk, with planned finish and deadline."},
    "get_week": {"fn": get_week, "readOnly": True, "schema": _schema({"person": {"type": "string"}}, ["person"]),
                 "description": "One person's planned task blocks and load for the planning period."},
    "get_people": {"fn": get_people, "readOnly": True, "schema": _schema({}),
                   "description": "Per person: free time before tasks, task and meeting minutes this week, load %, late and at-risk counts."},
}


def _tool_list() -> dict:
    return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                       "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}} for n, t in TOOLS.items()]}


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
                "instructions": "Team Planner schedules a team's tasks around their calendars. Start with run_planner, then get_at_risk."}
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
