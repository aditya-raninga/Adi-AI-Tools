#!/usr/bin/env python3
"""MCP server for Profit Guard (JSON-RPC 2.0 over stdio, one message per line, standard library only).

    claude mcp add profit-guard -- python3 /full/path/to/12-profit-guard/mcp_server.py
    claude mcp add profit-guard-demo -- python3 /full/path/to/12-profit-guard/mcp_server.py --demo

Tools
    run_profit_guard()                 run the analysis now and write output/latest.json; returns the headline figures
    get_projects(status?)              projects with margin forecast, status, leaks (read from output/latest.json)
    get_change_orders(project?)        out-of-scope requests with code-computed prices
    get_leaks()                        every margin leak across the portfolio, largest first

Nothing here sends, posts or changes anything in another system. run_profit_guard writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from profit.app import ProfitGuard  # noqa: E402
from profit.config import output_dir  # noqa: E402
from profit.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "profit-guard", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file():
        run_profit_guard()
    data = json.loads(path.read_text(encoding="utf-8"))
    if DEMO and not data.get("demo"):
        run_profit_guard()
        data = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_profit_guard() -> dict:
    env = load_env([TOOL_DIR, TOOL_DIR.parent])
    res = ProfitGuard(demo=DEMO, env=env).analyse()
    return {"as_of": res["as_of"], "demo": res["demo"], "ai_mode": res["ai_mode"], "kpis": res["kpis"],
            "leaking": [r["name"] for r in res["projects"] if r["status"] == "Leaking"],
            "watch": [r["name"] for r in res["projects"] if r["status"] == "Watch"], "notes": res["notes"],
            "file": "output/latest.json"}


def get_projects(status: str = "") -> dict:
    if status and status not in ("Leaking", "Watch", "Healthy"):
        raise ValueError("status must be Leaking, Watch or Healthy")
    d = _latest()
    return {"as_of": d["as_of"], "currency": d["currency"], "projects": [p for p in d["projects"] if not status or p["status"] == status]}


def get_change_orders(project: str = "") -> dict:
    d = _latest()
    rows = [c for c in d["change_orders"] if not c["in_scope"]]
    if project:
        k = project.lower()
        rows = [c for c in rows if k in (c["project"] + " " + c["project_name"] + " " + c["client"]).lower()]
        if not rows:
            raise ValueError(f"No change orders for '{project}'. Projects: " + ", ".join(sorted({c['project_name'] for c in d['change_orders']})))
    return {"currency": d["currency"], "total": sum(c["price"] for c in rows), "change_orders": rows}


def get_leaks() -> dict:
    d = _latest()
    rows = [{"project": p["name"], **lk} for p in d["projects"] for lk in p["leaks"]]
    rows.sort(key=lambda x: -x["amount"])
    return {"currency": d["currency"], "total": sum(x["amount"] for x in rows), "leaks": rows}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_profit_guard": {"fn": run_profit_guard, "readOnly": False,
                         "description": "Run Profit Guard now (margins, P10-P90 forecasts, leaks, change orders) and write output/latest.json. Returns headline figures.",
                         "schema": _schema({})},
    "get_projects": {"fn": get_projects, "readOnly": True,
                     "description": "Projects with status, P10/P50/P90 margin forecast, floor, money at risk, budget burn and leaks. Optional status filter.",
                     "schema": _schema({"status": {"type": "string", "enum": ["Leaking", "Watch", "Healthy"]}})},
    "get_change_orders": {"fn": get_change_orders, "readOnly": True,
                          "description": "Out-of-scope client requests with the client's words, the SOW clause, hours and the code-computed price.",
                          "schema": _schema({"project": {"type": "string", "description": "Project id, name or client (part is fine)"}})},
    "get_leaks": {"fn": get_leaks, "readOnly": True, "description": "Every margin leak (rework, overrun, write-offs, over-servicing, unbilled scope), largest first.",
                  "schema": _schema({})},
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
                "instructions": "Profit Guard tracks project margins. Start with get_projects or get_leaks; run_profit_guard refreshes the figures."}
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
