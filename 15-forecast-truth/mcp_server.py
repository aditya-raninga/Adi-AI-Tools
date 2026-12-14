#!/usr/bin/env python3
"""MCP server for Forecast Truth (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add forecast-truth -- python3 /full/path/to/15-forecast-truth/mcp_server.py
    claude mcp add forecast-truth-demo -- python3 /full/path/to/15-forecast-truth/mcp_server.py --demo

Tools
    run_forecast_truth()   re-score the pipeline now (writes output/latest.json) and return the forecast
    get_forecast()         read-only: the latest forecast and deals from output/latest.json
    get_deal(deal)         read-only: one deal's probability factors, read, risks and next action
    get_stalled()          read-only: stalled deals with revive drafts (never sent)

Nothing here sends, posts or changes anything in another system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from forecast.app import ForecastTruth  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "forecast-truth", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[ForecastTruth] = None


def app() -> ForecastTruth:
    global _APP
    if _APP is None:
        _APP = ForecastTruth(demo=DEMO)
        _APP.refresh()
    return _APP


def run_forecast_truth() -> dict:
    a = app()
    a.refresh()
    sm = a.summary()
    return {"period": sm["period"], "target": sm["target"], "forecast": {k: sm["forecast"][k] for k in ("won", "commit_call", "best_case_call", "truth_expected", "p10", "p50", "p90")},
            "call_notes": sm["call_notes"], "ai": a.ai_mode(), "latest_json": str(a.out_dir / "latest.json")}


def get_forecast() -> dict:
    return json.loads((app().out_dir / "latest.json").read_text(encoding="utf-8"))


def get_deal(deal: str) -> dict:
    d = app().deal(deal)
    if d is None:
        raise ValueError(f"No open deal matching '{deal}'. Use get_forecast for the deal list.")
    return {"deal": d["row"], "factors": d["factors"], "read": d["read"], "risks": d["risks"], "next_action": d["next_action"], "revive_draft": d["revive"]}


def get_stalled() -> dict:
    return {"stalled": [{k: r[k] for k in ("id", "name", "owner", "amount", "days_quiet", "claimed", "real", "revive")} for r in app().stalled()]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_forecast_truth": {"fn": run_forecast_truth, "readOnly": False,
                           "description": "Re-score the pipeline now: claimed versus evidence-based forecast (P10/P50/P90) for the period; writes output/latest.json.",
                           "schema": _schema({})},
    "get_forecast": {"fn": get_forecast, "readOnly": True, "description": "The latest forecast and every open deal with claimed versus real probability.", "schema": _schema({})},
    "get_deal": {"fn": get_deal, "readOnly": True, "description": "One deal: probability factors with evidence, the deal read, risks and next action.",
                 "schema": _schema({"deal": {"type": "string", "description": "Deal id (HS-...) or part of its name"}}, ["deal"])},
    "get_stalled": {"fn": get_stalled, "readOnly": True, "description": "Stalled deals (no buyer reply in the stall window) with revive email drafts (never sent).",
                    "schema": _schema({})},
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
                "instructions": "Forecast Truth compares the claimed sales forecast with what the evidence supports. Start with get_forecast."}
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
