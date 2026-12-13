#!/usr/bin/env python3
"""MCP server for Auto Time (JSON-RPC 2.0 over stdio, one message per line, standard library only).

    claude mcp add auto-time -- python3 /full/path/to/13-auto-time/mcp_server.py
    claude mcp add auto-time-demo -- python3 /full/path/to/13-auto-time/mcp_server.py --demo

Tools
    run_auto_time()                     draft the timesheets now and write output/latest.json; returns the summary
    get_timesheet(person?, date_from?, date_to?)   drafted and confirmed entries with their evidence ids
    get_gaps()                          days where the activity found covers less than most of the working day
    get_invoice_drafts()                one invoice draft per client from billable entries (drafts included, flagged)

Nothing here sends, posts or changes anything in another system. run_auto_time writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from autotime.app import AutoTime  # noqa: E402
from autotime.config import output_dir  # noqa: E402
from autotime.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "auto-time", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file():
        run_auto_time()
    data = json.loads(path.read_text(encoding="utf-8"))
    if DEMO and not data.get("demo"):
        run_auto_time()
        data = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_auto_time() -> dict:
    res = AutoTime(demo=DEMO, env=load_env([TOOL_DIR, TOOL_DIR.parent])).analyse()
    return {"today": res["today"], "demo": res["demo"], "ai_mode": res["ai_mode"], "summary": res["summary"], "notes": res["notes"],
            "file": "output/latest.json"}


def get_timesheet(person: str = "", date_from: str = "", date_to: str = "") -> dict:
    d = _latest()
    rows = d["entries"]
    if person:
        rows = [e for e in rows if person.lower() in e["person"].lower()]
        if not rows:
            raise ValueError(f"No entries for '{person}'. People: " + ", ".join(sorted({e['person'] for e in d['entries']})))
    rows = [e for e in rows if (not date_from or e["date"] >= date_from) and (not date_to or e["date"] <= date_to)]
    return {"entries": rows, "hours": round(sum(e["hours"] for e in rows if e["status"] != "rejected"), 2)}


def get_gaps() -> dict:
    return {"days": _latest()["days_with_gaps"]}


def get_invoice_drafts() -> dict:
    d = _latest()
    return {"currency": d["currency"], "invoices": d["invoices"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_auto_time": {"fn": run_auto_time, "readOnly": False, "schema": _schema({}),
                      "description": "Draft timesheets from calendars, commits and ticket activity now; writes output/latest.json."},
    "get_timesheet": {"fn": get_timesheet, "readOnly": True,
                      "description": "Drafted and confirmed time entries (person, date, project, hours, note, status, confidence, evidence ids).",
                      "schema": _schema({"person": {"type": "string"}, "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                                         "date_to": {"type": "string", "description": "YYYY-MM-DD"}})},
    "get_gaps": {"fn": get_gaps, "readOnly": True, "schema": _schema({}),
                 "description": "Working days where the activity found covers well under a full day (hours are never invented to fill them)."},
    "get_invoice_drafts": {"fn": get_invoice_drafts, "readOnly": True, "schema": _schema({}),
                           "description": "Invoice drafts per client from billable entries: hours, total, and how many lines include unconfirmed time."},
}


def _call(params: dict) -> dict:
    tool = TOOLS.get(params.get("name", ""))
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {params.get('name')}"}], "isError": True}
    try:
        result = tool["fn"](**(params.get("arguments") or {}))
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}], "structuredContent": result, "isError": False}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Auto Time drafts timesheets from real activity. Start with get_timesheet or get_gaps."}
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
