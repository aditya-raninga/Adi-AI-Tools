#!/usr/bin/env python3
"""MCP server for Project Concierge.

Lets Claude Desktop, Claude Code or any MCP client check how the client assistant is doing. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add project-concierge -- python3 /full/path/to/19-project-concierge/mcp_server.py
    claude mcp add project-concierge-demo -- python3 /full/path/to/19-project-concierge/mcp_server.py --demo

Tools
    run_project_concierge()          reload the workspace and conversations; writes output/latest.json; returns the headline numbers
    get_overview()                   resolution rate, satisfaction, escalations, blocked attempts, top topics (from output/latest.json)
    list_escalations(status?)        conversations handed to a project manager, with the handoff summary
    get_conversation(id)             one conversation's full transcript with citations

Nothing here sends anything or answers clients. run_project_concierge writes only local files (output/), so it is not marked read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from concierge.app import App  # noqa: E402
from concierge.config import output_dir  # noqa: E402
from concierge.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "project-concierge", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file():
        run_project_concierge()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("demo") != DEMO:
        run_project_concierge()
        data = json.loads(path.read_text(encoding="utf-8"))
    return data


def _app() -> App:
    app = App(demo=DEMO, env=load_env([TOOL_DIR, TOOL_DIR.parent]), settings_path=TOOL_DIR / "settings.ini")
    app.refresh()
    return app


def run_project_concierge() -> dict:
    app = _app()
    data = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
    return {"generated_at": data["generated_at"], "ai": data["ai"], "kpis": data["kpis"], "warnings": app.warnings,
            "injection_flags": data["injection_flags"]}


def get_overview() -> dict:
    d = _latest()
    return {"kpis": d["kpis"], "topics": d["topics"], "clients": d["clients"], "injection_flags": d["injection_flags"], "demo": d["demo"]}


def list_escalations(status: str = "") -> dict:
    if status and status not in ("open", "resolved"):
        raise ValueError("status must be open or resolved")
    d = _latest()
    rows = [c for c in d["escalations"] if not status or c["escalation"]["status"] == status]
    return {"escalations": [{k: c[k] for k in ("id", "user", "client", "updated", "first", "escalation")} for c in rows]}


def get_conversation(id: str) -> dict:  # noqa: A002 - matches the tool's argument name
    app = _app()
    c = app.conv(id)
    if c is None:
        raise ValueError(f"No conversation '{id}'. Call list_escalations or get_overview first.")
    return app.conv_view(c)


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_project_concierge": {"fn": run_project_concierge, "readOnly": False,
                              "description": "Reload the project workspace and the conversation log; writes output/latest.json and returns the headline numbers.",
                              "schema": _schema({})},
    "get_overview": {"fn": get_overview, "readOnly": True,
                     "description": "How the client assistant is doing: conversations, AI resolution rate, satisfaction, escalations, blocked attempts, top topics, per-client counts.",
                     "schema": _schema({})},
    "list_escalations": {"fn": list_escalations, "readOnly": True,
                         "description": "Conversations handed to a project manager, with the reason and a handoff summary. Filter by status open or resolved.",
                         "schema": _schema({"status": {"type": "string", "enum": ["open", "resolved"]}})},
    "get_conversation": {"fn": get_conversation, "readOnly": True,
                         "description": "One conversation's full transcript, with the records the assistant cited.",
                         "schema": _schema({"id": {"type": "string"}}, ["id"])},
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
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False, default=str)}],
                "structuredContent": result, "isError": False}
    except Exception as exc:  # tool errors go back to the model, not as protocol errors
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Project Concierge is a client-facing project assistant. Start with get_overview, then list_escalations."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return _tool_list()
    if method == "tools/call":
        return _call(msg.get("params") or {})
    raise LookupError(method)


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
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
