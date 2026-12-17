#!/usr/bin/env python3
"""MCP server for Client Desk (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add client-desk -- python3 /full/path/to/18-client-desk/mcp_server.py
    claude mcp add client-desk-demo -- python3 /full/path/to/18-client-desk/mcp_server.py --demo

Tools
    run_client_desk()             triage the queue now; writes output/latest.json and returns the headline
    get_queue(view?, account?)    tickets from the last run, ranked by priority and SLA (read-only)
    get_ticket(id)                one ticket's triage, SLA clocks and scope flags (read-only)
    get_scope_creep(account?)     requests the SOW excludes, exceeds or does not cover (read-only)

Nothing here sends replies or changes another system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from desk import first_run  # noqa: E402
from desk.app import VIEWS, DeskApp  # noqa: E402
from desk.config import TOOL_DIR as TD  # noqa: E402
from desk.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "client-desk", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[DeskApp] = None


def app() -> DeskApp:
    global _APP
    if _APP is None:
        _APP = DeskApp(demo=DEMO, env=first_run.ensure_key(load_env([TD, TD.parent]), TD, demo=DEMO, skip=True))
        _APP.refresh()
    return _APP


def run_client_desk() -> dict:
    if _APP is not None:
        _APP.refresh()
    a = app()
    q = a.queue()
    return {"generated_at": q["now"], "demo": a.demo, "ai": a.ai_mode(), "headline": q["headline"], "views": q["views"],
            "top": [{k: r[k] for k in ("id", "subject", "account", "priority", "type", "team", "summary")} for r in q["tickets"][:5]],
            "injection_flags": a.status()["injection_flags"], "claude_usage": a.status()["claude_usage"]}


def get_queue(view: str = "open", account: str = "") -> dict:
    ids = [v for v, _ in VIEWS]
    if view not in ids:
        raise ValueError(f"view must be one of {', '.join(ids)}")
    rows = [r for r in app().queue()["tickets"] if view in r["views"] and (not account or account.lower() in r["account"].lower())]
    return {"view": view, "tickets": [{k: r[k] for k in ("id", "subject", "account", "requester", "status", "priority", "type", "team", "assignee", "summary")}
                                      | {"sla": r["sla_next"]} for r in rows]}


def get_ticket(id: str) -> dict:  # noqa: A002
    t = app().ticket(id.strip()) or app().ticket(id.strip().upper())
    if t is None:
        raise ValueError(f"No ticket {id}. Call get_queue for ids.")
    result = {k: t[k] for k in ("id", "subject", "account", "requester", "status", "priority", "type", "team", "assignee", "summary", "sla", "scope")}
    result["messages"] = [m for m in t["messages"] if m["side"] != "note"]
    return result


def get_scope_creep(account: str = "") -> dict:
    items = [{"ticket": t.id, "account": t.account, **{k: f[k] for k in ("verdict", "clause", "quote", "asked_by")}}
             for t in app().tickets for f in t.scope if f["verdict"] != "in scope" and (not account or account.lower() in t.account.lower())]
    return {"items": items}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_client_desk": {"fn": run_client_desk, "readOnly": False, "description": "Triage the ticket queue now (writes output/latest.json). Returns counts, SLA breaches and the top tickets.",
                        "schema": _schema({})},
    "get_queue": {"fn": get_queue, "readOnly": True, "description": "Tickets in a view (triage, unassigned, urgent, sla, scope, pending, open, solved), ranked by priority and SLA.",
                  "schema": _schema({"view": {"type": "string", "enum": [v for v, _ in VIEWS]}, "account": {"type": "string"}})},
    "get_ticket": {"fn": get_ticket, "readOnly": True, "description": "One ticket with its triage, SLA clocks, scope flags and messages.",
                   "schema": _schema({"id": {"type": "string"}}, ["id"])},
    "get_scope_creep": {"fn": get_scope_creep, "readOnly": True, "description": "Client requests the SOW excludes, exceeds or does not cover.",
                        "schema": _schema({"account": {"type": "string"}})},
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
                "instructions": "Client Desk triages client requests. Call run_client_desk first, then the get_ tools."}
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
