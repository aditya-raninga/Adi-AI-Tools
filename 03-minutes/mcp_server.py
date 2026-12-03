#!/usr/bin/env python3
"""MCP server for Minutes (standard library only: JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add minutes -- python3 /full/path/to/03-minutes/mcp_server.py
    claude mcp add minutes-demo -- python3 /full/path/to/03-minutes/mcp_server.py --demo

Tools
    run_minutes(meeting_id?, transcript?, notes?, title?)   enhance a meeting; writes output/latest.json
    list_meetings()                                         every meeting with id and status
    get_latest_notes()                                      the latest enhanced notes (output/latest.json)
    get_action_items(owner?)                                its actions and draft Jira tickets
    get_raid_updates()                                      its RAID log updates

Nothing here sends, posts or changes anything outside this folder. Jira and RAID exports are files for you to import.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from minutes.app import MinutesApp  # noqa: E402
from minutes.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "minutes", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[MinutesApp] = None


def app() -> MinutesApp:
    global _APP
    if _APP is None:
        import os

        env = {} if os.environ.get("THIRTY_TOOLS_TEST_NO_KEY") else load_env([TOOL_DIR, TOOL_DIR.parent])
        _APP = MinutesApp(demo=DEMO, env=env)
    return _APP


def _latest() -> dict:
    path = app().out_dir / "latest.json"
    if not path.is_file():
        raise ValueError("No meeting has been enhanced yet. Run run_minutes first, or press Enhance in the app.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_minutes(meeting_id: str = "", transcript: str = "", notes: str = "", title: str = "") -> dict:
    d = app().run_headless(meeting_id, transcript, notes, title)
    e = d["enhanced"]
    return {"meeting": d["title"], "id": d["id"], "enhanced_by": d["enhanced_by"], "notes_markdown": app().markdown(d["id"]),
            "decisions": e["decisions"], "actions": e["actions"], "raid_updates": e["raid"], "jira_drafts": d["jira"], "follow_up": e["follow_up"]}


def list_meetings() -> dict:
    return {"meetings": app().listing()}


def get_latest_notes() -> dict:
    d = _latest()
    return {k: d.get(k) for k in ("meeting", "enhanced_by", "notes_markdown", "decisions", "follow_up", "injection_flags")}


def get_action_items(owner: str = "") -> dict:
    d = _latest()
    return {"meeting": (d.get("meeting") or {}).get("title"),
            "actions": [a for a in d.get("actions", []) if not owner or owner.lower() in a.get("owner", "").lower()],
            "jira_drafts": [t for t in d.get("jira_drafts", []) if not owner or owner.lower() in t.get("assignee", "").lower()]}


def get_raid_updates() -> dict:
    d = _latest()
    return {"meeting": (d.get("meeting") or {}).get("title"), "raid_updates": d.get("raid_updates", [])}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_minutes": {
        "fn": run_minutes, "readOnly": False,
        "description": "Enhance a meeting: rough notes + transcript -> clean notes, decisions, actions with owners and dates, RAID updates, "
                       "draft Jira tickets and a follow-up email. Give a meeting_id from list_meetings, or a transcript ('Name: text' lines) and notes. "
                       "Writes output/latest.json.",
        "schema": _schema({"meeting_id": {"type": "string"}, "transcript": {"type": "string"}, "notes": {"type": "string"}, "title": {"type": "string"}})},
    "list_meetings": {"fn": list_meetings, "readOnly": True, "description": "Every meeting with id, date, attendees and whether it is enhanced.",
                      "schema": _schema({})},
    "get_latest_notes": {"fn": get_latest_notes, "readOnly": True, "description": "The latest enhanced meeting's notes (Markdown), decisions and follow-up draft.",
                         "schema": _schema({})},
    "get_action_items": {"fn": get_action_items, "readOnly": True, "description": "Action items and draft Jira tickets from the latest enhanced meeting, optionally for one owner.",
                         "schema": _schema({"owner": {"type": "string"}})},
    "get_raid_updates": {"fn": get_raid_updates, "readOnly": True, "description": "RAID log updates (new and changed risks, assumptions, issues, dependencies) from the latest enhanced meeting.",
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
    except Exception as exc:  # tool errors go back to the model, not as protocol errors
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Minutes turns meetings into notes, actions, Jira drafts and RAID updates. Start with list_meetings, then run_minutes."}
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
