#!/usr/bin/env python3
"""MCP server for Project OS (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add project-os -- python3 /full/path/to/09-project-os/mcp_server.py
    claude mcp add project-os-demo -- python3 /full/path/to/09-project-os/mcp_server.py --demo

Tools
    run_project_os()               run the daily automation check, write output/latest.json, return the headline
    list_boards()                  every board with progress, stuck and overdue counts (read-only)
    get_workload(person?)          open, overdue and stuck items per person (read-only)
    get_overdue(board?)            overdue items across boards (read-only)

Nothing here touches any other system. run_project_os only changes the local workspace (automations it runs).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from projectos.app import ProjectOS  # noqa: E402
from projectos.config import output_dir  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "project-os", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[ProjectOS] = None


def app() -> ProjectOS:
    global _APP
    if _APP is None:
        _APP = ProjectOS(demo=DEMO, no_ai=True)
    return _APP


def latest() -> dict:
    path = output_dir() / "latest.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if bool(data.get("demo")) == DEMO:
            return data
    return app().write_latest()


def run_project_os() -> dict:
    a = app()
    fired = a.store.daily_check()
    d = a.write_latest()
    return {"workspace": d["workspace"], "generated_at": d["generated_at"], "totals": d["totals"], "rules_fired_now": len(fired),
            "unread_notifications": sum(1 for n in a.store.data["notifications"] if not n["read"]), "injection_flags": d["injection_flags"]}


def list_boards() -> dict:
    return {"boards": latest()["boards"]}


def get_workload(person: str = "") -> dict:
    rows = latest()["workload"]
    if person:
        rows = [r for r in rows if person.lower() in r["name"].lower()]
        if not rows:
            raise ValueError(f"No one matching '{person}' on the team.")
    return {"workload": rows}


def get_overdue(board: str = "") -> dict:
    rows = latest()["overdue"]
    if board:
        rows = [r for r in rows if board.lower() in r["board_name"].lower()]
    return {"count": len(rows), "overdue": rows}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_project_os": {"fn": run_project_os, "readOnly": False, "schema": _schema({}),
                       "description": "Run the daily automation check (date-based rules) on the local workspace, write output/latest.json and return the headline."},
    "list_boards": {"fn": list_boards, "readOnly": True, "schema": _schema({}),
                    "description": "Every board with item count, % done, stuck, overdue and automation count."},
    "get_workload": {"fn": get_workload, "readOnly": True, "schema": _schema({"person": {"type": "string"}}),
                     "description": "Open, done, overdue and stuck items per person across all boards. Optional name filter."},
    "get_overdue": {"fn": get_overdue, "readOnly": True, "schema": _schema({"board": {"type": "string"}}),
                    "description": "Overdue, unfinished items across boards, most overdue first. Optional board name filter."},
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
                "instructions": "Project OS is a local work OS. Start with run_project_os, then list_boards or get_overdue."}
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
