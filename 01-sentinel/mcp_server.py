#!/usr/bin/env python3
"""MCP server for Sentinel.

Lets Claude Desktop, Claude Code or any MCP client ask Sentinel what needs doing. It runs the same
engine as the web app (read-only connectors, detectors, ranking, Claude when a key is set).
Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add sentinel -- python3 /full/path/to/01-sentinel/mcp_server.py
    claude mcp add sentinel-demo -- python3 /full/path/to/01-sentinel/mcp_server.py --demo

Tools
    get_next_steps(category?, client?)   the ranked next steps, optionally filtered
    get_client(name)                     one client's health, trend and open actions
    ask(question)                        Ask Sentinel, answered with cited evidence
    make_report(kind)                    write the daily, weekly or portfolio report; returns the file paths
    set_action_state(id, state)          mark an action done, snoozed, dismissed or open (local state file only)

Nothing here sends, posts or changes anything in your connected systems. make_report and
set_action_state write only local files, so they are not annotated read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from sentinel import reports  # noqa: E402
from sentinel.app import Sentinel  # noqa: E402
from sentinel.detect import CATEGORIES  # noqa: E402
from sentinel.state import STATES  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "sentinel", "version": "1.0.0"}
_APP: Optional[Sentinel] = None
DEMO = "--demo" in sys.argv[1:]


def app() -> Sentinel:
    global _APP
    if _APP is None:
        _APP = Sentinel(demo=DEMO)
        _APP.refresh()
    return _APP


def get_next_steps(category: str = "", client: str = "") -> dict:
    a = app()
    if category and category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    b = a.briefing(include_all=False)
    if client:
        c = a.ds.client(client)
        if c is None:
            raise ValueError(f"No client matching '{client}'. Known: " + ", ".join(x.name for x in a.ds.clients))
        client = c.name
    rows = [x for x in b["actions"] if (not category or x["category"] == category) and (not client or x["client"] == client)]
    return {"summary": b["summary"], "generated_at": b["generated_at"], "demo": a.demo, "ai": a.ai_mode(),
            "next_steps": [{"rank": x["rank"], "id": x["id"], "title": x["title"], "client": x["client"], "category": x["category"],
                            "why": x["why"], "est_minutes": x["est_minutes"], "priority": x["score"], "level": x["priority"], "focus": x["focus"],
                            "also_covers": x["also_covers"], "draft": x["draft"],
                            "evidence": [{"id": e["id"], "source": e["source"], "who": e["who"], "when": e["when"], "excerpt": e["excerpt"]}
                                         for e in x["evidence"][:4]]} for x in rows]}


def get_client(name: str) -> dict:
    a = app()
    c = a.ds.client(name)
    if c is None:
        raise ValueError(f"No client matching '{name}'. Known: " + ", ".join(x.name for x in a.ds.clients))
    b = a.briefing(include_all=False)
    pulse = next((x for x in b["clients"] + b["pipeline"] if x["name"] == c.name), {"name": c.name})
    if c.prospect:
        pulse = {**pulse, "prospect": True, "status": "Prospect"}
    return {**pulse, "lead": c.lead, "renewal_date": c.renewal_date.isoformat() if c.renewal_date else None,
            "open_actions": [{"rank": x["rank"], "id": x["id"], "title": x["title"], "why": x["why"]} for x in b["actions"] if x["client"] == c.name]}


def ask(question: str) -> dict:
    return app().ask(question)


def make_report(kind: str) -> dict:
    if kind not in reports.KINDS:
        raise ValueError("kind must be daily, weekly or portfolio")
    paths = reports.write(kind, app())
    return {"kind": kind, "files": {k: str(p) for k, p in paths.items()}}


def set_action_state(id: str, state: str) -> dict:  # noqa: A002 - matches the tool's argument name
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    if not app().set_action(id, state):
        raise ValueError(f"No action with id '{id}'. Call get_next_steps for the ids.")
    return {"ok": True, "id": id, "state": state}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "get_next_steps": {
        "fn": get_next_steps, "readOnly": True,
        "description": "Sentinel's ranked next steps across Slack, email, Jira and the CRM, one per job, with why, evidence and a draft. "
                       "focus is 'today' (the short daily list) or 'later'. Optionally filter by category or client.",
        "schema": _schema({"category": {"type": "string", "enum": list(CATEGORIES), "description": "client, delivery, sales or admin"},
                           "client": {"type": "string", "description": "Client name, or part of it"}})},
    "get_client": {
        "fn": get_client, "readOnly": True,
        "description": "One client's health (0-100), status, six-week trend, change and open actions.",
        "schema": _schema({"name": {"type": "string", "description": "Client name, or part of it"}}, ["name"])},
    "ask": {
        "fn": ask, "readOnly": True,
        "description": "Ask Sentinel a question about your clients. Answers cite evidence ids; without Claude it returns keyword matches.",
        "schema": _schema({"question": {"type": "string"}}, ["question"])},
    "make_report": {
        "fn": make_report, "readOnly": False,
        "description": "Write the daily briefing, weekly client report or portfolio report (HTML, Markdown, CSV) to output/reports.",
        "schema": _schema({"kind": {"type": "string", "enum": sorted(reports.KINDS)}}, ["kind"])},
    "set_action_state": {
        "fn": set_action_state, "readOnly": False,
        "description": "Mark an action done, snoozed (until the next working morning), dismissed, or open again. Changes only Sentinel's local state file.",
        "schema": _schema({"id": {"type": "string"}, "state": {"type": "string", "enum": list(STATES)}}, ["id", "state"])},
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
                "instructions": "Sentinel ranks what needs the user today across their client systems. Start with get_next_steps."}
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
