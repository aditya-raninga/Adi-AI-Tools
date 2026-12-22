#!/usr/bin/env python3
"""MCP server for Ask the PMO.

Lets Claude Desktop, Claude Code or any MCP client ask questions of the local delivery database. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add ask-the-pmo -- python3 /full/path/to/23-ask-the-pmo/mcp_server.py
    claude mcp add ask-the-pmo-demo -- python3 /full/path/to/23-ask-the-pmo/mcp_server.py --demo

Tools
    run_ask_the_pmo(question?, sql?)   answer a plain-English question (or run a SELECT) through the read-only gate; writes output/latest.json
    get_recent_answers()               the latest questions, their SQL and takeaways, from output/latest.json
    get_dashboard()                    the pinned dashboard queries, from output/latest.json
    get_schema()                       the tables and columns you can ask about

The database is opened read-only for every question. Nothing here changes anything in Jira.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from pmo import db  # noqa: E402
from pmo.app import App  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "ask-the-pmo", "version": "1.0.0"}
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
        raise ValueError("Nothing yet. Call run_ask_the_pmo first.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_ask_the_pmo(question: str = "", sql: str = "") -> dict:
    a = app()
    if not question and not sql:
        raise ValueError("Give a question or a SELECT query.")
    out = a.query(sql) if sql else a.ask(question)
    if out.get("error"):
        raise ValueError(out["error"] + (" Try: " + "; ".join(out["suggestions"]) if out.get("suggestions") else ""))
    return {k: out.get(k) for k in ("question", "title", "sql", "columns", "rows", "truncated", "insight", "mode", "note", "numbers_verified", "numbers_checked")}


def get_recent_answers() -> dict:
    return {"recent_answers": _latest().get("recent_answers", [])}


def get_dashboard() -> dict:
    return {"dashboard": _latest().get("dashboard", [])}


def get_schema() -> dict:
    return {"tables": {t: [{"column": c, "type": ty, "note": n} for c, ty, n in cols] for t, cols in db.SCHEMA.items()},
            "saved_questions": app().status()["saved_questions"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_ask_the_pmo": {
        "fn": run_ask_the_pmo, "readOnly": False,
        "description": "Answer a plain-English question about clients, projects, Jira issues, timesheets, invoices, deals and people: "
                       "Claude writes one SELECT, which is validated and run on a read-only connection; returns rows and a takeaway whose numbers "
                       "are checked. Or pass sql to run your own SELECT through the same gate. Writes output/latest.json.",
        "schema": _schema({"question": {"type": "string"}, "sql": {"type": "string", "description": "optional: a SELECT to run instead"}})},
    "get_recent_answers": {"fn": get_recent_answers, "readOnly": True, "description": "The latest questions with their SQL and takeaways.", "schema": _schema({})},
    "get_dashboard": {"fn": get_dashboard, "readOnly": True, "description": "The queries pinned to the dashboard.", "schema": _schema({})},
    "get_schema": {"fn": get_schema, "readOnly": True, "description": "Tables and columns available, and the saved demo questions.", "schema": _schema({})},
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
                "instructions": "Ask the PMO answers questions over a local delivery database. See get_schema, then run_ask_the_pmo."}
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
