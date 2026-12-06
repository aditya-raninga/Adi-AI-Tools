#!/usr/bin/env python3
"""MCP server for Velocity (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add velocity -- python3 /full/path/to/07-velocity/mcp_server.py
    claude mcp add velocity-demo -- python3 /full/path/to/07-velocity/mcp_server.py --demo

Tools
    run_velocity()                          recompute cycles and grooming, write output/latest.json, return the headline
    list_issues(status?, assignee?, project?, query?)   issues from output/latest.json (read-only)
    get_cycle()                             the active cycle's scope, progress and forecast (read-only)
    get_grooming()                          duplicates, missing acceptance criteria and other grooming checks (read-only)

Nothing here changes your workspace or any other system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from velocity.app import Velocity  # noqa: E402
from velocity.config import output_dir  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "velocity", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[Velocity] = None


def app() -> Velocity:
    global _APP
    if _APP is None:
        _APP = Velocity(demo=DEMO, no_ai=True)
    return _APP


def latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file():
        app().write_latest()
    data = json.loads(path.read_text(encoding="utf-8"))
    if bool(data.get("demo")) != DEMO:
        data = app().write_latest()
    return data


def run_velocity() -> dict:
    d = app().write_latest()
    return {k: d[k] for k in ("workspace", "generated_at", "demo", "counts", "active_cycle", "grooming", "injection_flags")}


def list_issues(status: str = "", assignee: str = "", project: str = "", query: str = "") -> dict:
    rows = latest()["issues"]
    if status:
        rows = [r for r in rows if r["status"] == status.lower().replace(" ", "_")]
    if assignee:
        rows = [r for r in rows if r["assignee"] and assignee.lower() in r["assignee"].lower()]
    if project:
        rows = [r for r in rows if r["project"] and project.lower() in r["project"].lower()]
    if query:
        words = query.lower().split()
        rows = [r for r in rows if all(w in (r["id"] + " " + r["title"]).lower() for w in words)]
    return {"count": len(rows), "issues": rows[:100]}


def get_cycle() -> dict:
    c = latest().get("active_cycle")
    if not c:
        raise ValueError("There is no active cycle today.")
    return c


def get_grooming() -> dict:
    d = latest()
    return {"counts": d["grooming"], "duplicates": d["duplicates"], "missing_acceptance": d["missing_acceptance"],
            "claude": d.get("grooming_ai")}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_velocity": {"fn": run_velocity, "readOnly": False,
                     "description": "Recompute Velocity's cycle forecast and grooming checks and write output/latest.json. Returns the headline.",
                     "schema": _schema({})},
    "list_issues": {"fn": list_issues, "readOnly": True,
                    "description": "List issues (id, title, status, priority, assignee, project, cycle, estimate). Filters are optional.",
                    "schema": _schema({"status": {"type": "string", "description": "triage, backlog, todo, in_progress, in_review, done, canceled"},
                                       "assignee": {"type": "string"}, "project": {"type": "string"}, "query": {"type": "string"}})},
    "get_cycle": {"fn": get_cycle, "readOnly": True, "description": "The active cycle: scope, done points, velocity and the spill-over forecast.",
                  "schema": _schema({})},
    "get_grooming": {"fn": get_grooming, "readOnly": True,
                     "description": "Grooming checks: duplicate pairs, issues missing acceptance criteria, unestimated, stale, blocked, overdue.",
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
                "instructions": "Velocity is a local issue tracker. Start with run_velocity, then list_issues or get_cycle."}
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
