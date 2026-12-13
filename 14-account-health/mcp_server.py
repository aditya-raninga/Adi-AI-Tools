#!/usr/bin/env python3
"""MCP server for Account Health (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add account-health -- python3 /full/path/to/14-account-health/mcp_server.py
    claude mcp add account-health-demo -- python3 /full/path/to/14-account-health/mcp_server.py --demo

Tools
    run_account_health()          score every account now (writes output/latest.json) and return the portfolio summary
    get_portfolio()               read-only: the latest results from output/latest.json
    get_account(name)             read-only: one account's score, parts, people, alerts and recommended plays
    get_alerts(severity?)         read-only: the open churn alerts, worst first

Nothing here sends, posts or changes anything in another system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from health.app import AccountHealth  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "account-health", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[AccountHealth] = None


def app() -> AccountHealth:
    global _APP
    if _APP is None:
        _APP = AccountHealth(demo=DEMO)
        _APP.refresh()
    return _APP


def run_account_health() -> dict:
    a = app()
    a.refresh()
    p = a.portfolio()
    return {"as_of": p["as_of"], "digest": p["digest"], "kpis": p["kpis"], "ai": a.ai_mode(), "latest_json": str(a.out_dir / "latest.json")}


def get_portfolio() -> dict:
    path = app().out_dir / "latest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def get_account(name: str) -> dict:
    acc = app().account(name)
    if acc is None:
        raise ValueError(f"No account matching '{name}'. Known: " + ", ".join(x.name for x in app().ds.accounts))
    return {"account": acc["row"], "summary": acc["summary"], "by_claude": acc["by_claude"], "risks": acc["risks"],
            "parts": [{k: p[k] for k in ("label", "health", "reason")} for p in acc["parts"]],
            "people": [{k: p[k] for k in ("name", "title", "role", "touches_30", "share", "days_since", "leaving")} for p in acc["people"]],
            "alerts": [{k: x[k] for k in ("severity", "title", "detail")} for x in acc["alerts"]],
            "recommended_plays": [{"id": p["id"], "name": p["name"], "triggered_by": p["triggered_by"]} for p in acc["plays"]],
            "draft": acc["draft"]}


def get_alerts(severity: str = "") -> dict:
    if severity and severity not in ("high", "medium"):
        raise ValueError("severity must be high or medium")
    rows = [x for x in app().alerts() if not severity or x["severity"] == severity]
    return {"alerts": [{k: x[k] for k in ("account_name", "severity", "title", "detail", "arr", "status")} for x in rows]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_account_health": {"fn": run_account_health, "readOnly": False,
                           "description": "Score every client account now (health 0-100 against its own baseline, alerts, plays) and write output/latest.json.",
                           "schema": _schema({})},
    "get_portfolio": {"fn": get_portfolio, "readOnly": True, "description": "The latest portfolio results: every account's health, change, status and alerts.",
                      "schema": _schema({})},
    "get_account": {"fn": get_account, "readOnly": True,
                    "description": "One account in detail: score parts, people (relationship map), alerts, recommended save plays and a draft email.",
                    "schema": _schema({"name": {"type": "string", "description": "Account name or part of it"}}, ["name"])},
    "get_alerts": {"fn": get_alerts, "readOnly": True, "description": "Open churn alerts, worst and largest accounts first.",
                   "schema": _schema({"severity": {"type": "string", "enum": ["high", "medium"]}})},
}


def _call(params: dict) -> dict:
    tool = TOOLS.get(params.get("name", ""))
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {params.get('name')}"}], "isError": True}
    try:
        fn: Callable[..., Any] = tool["fn"]
        result = fn(**(params.get("arguments") or {}))
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False, default=str)}],
                "structuredContent": json.loads(json.dumps(result, default=str)), "isError": False}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Account Health scores client accounts against their own normal. Start with get_portfolio or get_alerts."}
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
