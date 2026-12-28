#!/usr/bin/env python3
"""MCP server for Team Pulse. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add team-pulse -- python3 /full/path/to/29-team-pulse/mcp_server.py
    claude mcp add team-pulse-demo -- python3 /full/path/to/29-team-pulse/mcp_server.py --demo

Tools
    run_team_pulse()               refresh the signals; returns the headline, bands and support flags (writes output/latest.json)
    get_person(name)               one person's load index, signals, flags and 1:1 agenda
    get_support_flags(kind?)       this week's support flags from output/latest.json
    get_team_trends()              team-level weekly trends

Read-only: nothing is sent, posted or changed in Jira, Slack or anywhere else.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from pulse.app import PulseApp  # noqa: E402
from pulse.env import load_env  # noqa: E402
from pulse.first_run import ensure_key  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "team-pulse", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[PulseApp] = None


def app() -> PulseApp:
    global _APP
    if _APP is None:
        _APP = PulseApp(demo=DEMO, env=ensure_key(load_env([TOOL_DIR, TOOL_DIR.parent]), TOOL_DIR, skip=True))
        _APP.refresh()
    return _APP


def run_team_pulse(demo: bool = True) -> dict:
    global _APP, DEMO
    if demo != DEMO:
        DEMO, _APP = demo, None
    a = app()
    a.refresh()
    o = a.overview()
    return {"headline": o["headline"], "ai": o["ai"], "week": o["latest_week"], "bands": o["team"]["bands"],
            "team": o["team"]["current"],
            "people": [{"name": p["name"], "role": p["role"], "load_index": p["load_index"], "band": p["band"], "trend": p["trend"]} for p in o["people"]],
            "support_flags": [{"id": f["id"], "name": f["name"], "kind": f["kind"], "severity": f["severity"], "headline": f["headline"]}
                              for f in o["flags"]],
            "upcoming_one_on_ones": o["upcoming"]}


def get_person(name: str) -> dict:
    a = app()
    k = name.strip().lower()
    p = next((x for x in a.analysis["people"] if x["id"] == k or k in x["name"].lower()), None)
    if p is None:
        raise ValueError(f"No team member matching '{name}'. Known: " + ", ".join(x["name"] for x in a.analysis["people"]))
    d = a.person(p["id"])
    return {"name": d["name"], "role": d["role"], "load_index": d["load_index"], "band": d["band"], "signals": d["signals"],
            "support_note": d["support_note"], "flags": [f["headline"] for f in d["flags_full"]],
            "one_on_one_agenda": [{"section": i["section"], "text": i["text"]} for i in d["agenda"]],
            "goals": [{"title": g["title"], "status": g["status"], "progress": g["progress"]} for g in d["goals"]],
            "recognition_draft": d["recognition_draft"]}


def _latest() -> dict:
    a = app()
    path = a.out_dir / "latest.json"
    if not path.is_file():
        a.refresh()
    return json.loads(path.read_text(encoding="utf-8"))


def get_support_flags(kind: str = "") -> dict:
    data = _latest()
    flags = [f for f in data["flags"] if not kind or f["kind"] == kind]
    return {"generated_at": data["generated_at"], "headline": data["headline"], "flags": flags}


def get_team_trends() -> dict:
    return app().analysis["team"]


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


KINDS = ["after_hours", "overload", "blocked", "no_break", "energy", "switching", "unrecognised", "celebrate"]
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_team_pulse": {"fn": run_team_pulse, "readOnly": True,
                       "description": "Refresh Team Pulse: each person's load index (0-100, a support signal, never a performance rating), "
                                      "band, trend, and this week's support flags (overload, after-hours load, blocked work, no break, "
                                      "energy dip, context switching, unrecognised work, wins to celebrate).",
                       "schema": _schema({"demo": {"type": "boolean", "description": "Use the made-up demo team (default true)."}})},
    "get_person": {"fn": get_person, "readOnly": True,
                   "description": "One team member's signals, support note, flags, 1:1 prep agenda, growth goals and a recognition draft.",
                   "schema": _schema({"name": {"type": "string", "description": "Name or part of it"}}, ["name"])},
    "get_support_flags": {"fn": get_support_flags, "readOnly": True,
                          "description": "This week's support flags (who needs help and why), from the latest run.",
                          "schema": _schema({"kind": {"type": "string", "enum": KINDS}})},
    "get_team_trends": {"fn": get_team_trends, "readOnly": True,
                        "description": "Team-level weekly trends: average load, after-hours share, blocked days, recognition, shared check-ins.",
                        "schema": _schema({})},
}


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
                "instructions": "Team Pulse shows who on the team needs support and prepares 1:1s. Start with run_team_pulse."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                           "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}}
                          for n, t in TOOLS.items()]}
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
