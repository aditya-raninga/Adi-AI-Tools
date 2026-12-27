#!/usr/bin/env python3
"""MCP server for Workshop AI.

Lets Claude Desktop, Claude Code or any MCP client run a workshop board's AI steps and read the results. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add workshop-ai -- python3 /full/path/to/27-workshop-ai/mcp_server.py
    claude mcp add workshop-ai-demo -- python3 /full/path/to/27-workshop-ai/mcp_server.py --demo

Tools
    run_workshop(board_id)       cluster the notes, write the facilitator's notes and draft the actions; writes output/latest.json
    list_boards()                every board with its template, notes, clusters and actions (read-only)
    get_board(board_id)          one board's clusters ranked by votes, with their notes (read-only)
    get_actions(board_id)        the board's actions as backlog items (read-only)

Nothing here sends, posts or changes anything in another system. run_workshop writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from workshop import board as B  # noqa: E402
from workshop.app import WorkshopApp  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "workshop-ai", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[WorkshopApp] = None


def app() -> WorkshopApp:
    global _APP
    if _APP is None:
        _APP = WorkshopApp(demo=DEMO)
    return _APP


def run_workshop(board_id: str) -> dict:
    a = app()
    c = a.cluster(board_id)
    f = a.facilitate(board_id)
    act = a.actions(board_id)
    path = a.write_latest(board_id)
    return {"clusters": c["clusters"], "clusters_by": c["by"], "next_step": f.get("next_step", ""), "actions": act["actions"],
            "actions_by": act["by"], "latest_json": str(path)}


def list_boards() -> dict:
    return {"boards": app().summaries()}


def get_board(board_id: str) -> dict:
    b = app().board(board_id)
    notes = B.by_id(b["notes"])
    return {"id": b["id"], "title": b["title"], "template": b["template"], "date": b["date"],
            "clusters": [{"label": c["label"], "votes": c["votes"], "notes": [notes[i]["text"] for i in c["note_ids"] if i in notes]}
                         for c in B.ranked_clusters(b)],
            "loose_notes": len(b["notes"]) - len({i for c in b["clusters"] for i in c["note_ids"]})}


def get_actions(board_id: str) -> dict:
    b = app().board(board_id)
    return {"board": b["title"], "actions": [{k: a[k] for k in ("id", "title", "owner", "due", "acceptance", "status")} for a in b["actions"]]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


BID = {"board_id": {"type": "string", "description": "Board id from list_boards, e.g. b1"}}
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_workshop": {"fn": run_workshop, "readOnly": False,
                     "description": "Cluster a board's notes, write facilitator notes and draft actions (checked: real owners, real dates, "
                                    "no top-voted problem dropped). Writes local files only.", "schema": _schema(BID, ["board_id"])},
    "list_boards": {"fn": list_boards, "readOnly": True, "description": "Every workshop board with counts.", "schema": _schema({})},
    "get_board": {"fn": get_board, "readOnly": True, "description": "One board's clusters ranked by votes, with their notes.",
                  "schema": _schema(BID, ["board_id"])},
    "get_actions": {"fn": get_actions, "readOnly": True, "description": "One board's actions as backlog items.",
                    "schema": _schema(BID, ["board_id"])},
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
    except Exception as exc:  # tool errors go back to the model, not as protocol errors
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Workshop AI runs sticky-note workshops. Start with list_boards."}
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
