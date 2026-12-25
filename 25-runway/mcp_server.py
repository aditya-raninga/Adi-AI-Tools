#!/usr/bin/env python3
"""MCP server for Runway (JSON-RPC 2.0 over stdio, one message per line, standard library only).

    claude mcp add runway -- python3 /full/path/to/25-runway/mcp_server.py
    claude mcp add runway-demo -- python3 /full/path/to/25-runway/mcp_server.py --demo

Tools
    run_runway()                         run the forecast now and write output/latest.json; returns the headline
    get_forecast()                       the 13 weeks: P10/P50/P90 closing cash and the chance of ending below the buffer
    get_chase_list()                     overdue invoices in chase order, with impact, risk and the suggested tone
    run_scenario(...)                    a what-if: hires, cost cuts, slower payers, losing a client, the pipeline

Nothing here sends, posts or changes anything in another system. run_runway writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from runway.app import Runway  # noqa: E402
from runway.config import output_dir  # noqa: E402
from runway.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "runway", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP = None


def app() -> Runway:
    global _APP
    if _APP is None:
        _APP = Runway(demo=DEMO, env={} if DEMO else load_env([TOOL_DIR, TOOL_DIR.parent]))
        _APP.analyse()
    return _APP


def _latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file() or bool(json.loads(path.read_text(encoding="utf-8")).get("demo")) != DEMO:
        if not app().ensure().get("ready"):
            raise ValueError("No forecast yet. Configure your cash balance and data, then run_runway.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_runway() -> dict:
    global _APP
    _APP = None
    res = app().result
    return {"as_of": res["as_of"], "demo": res["demo"], "ai_mode": res["ai_mode"], "cash": res.get("cash"), "buffer": res.get("buffer"),
            "headline": res.get("headline"), "notes": res["notes"], "file": "output/latest.json"}


def get_forecast() -> dict:
    d = _latest()
    return {k: d[k] for k in ("as_of", "symbol", "cash", "buffer", "headline", "weeks")}


def get_chase_list() -> dict:
    d = _latest()
    return {"symbol": d["symbol"], "total": sum(c["amount"] for c in d["chase"]), "chase": d["chase"]}


def run_scenario(pay_delay_days: float = 0, cost_cut_pct: float = 0, lose_client: str = "", hire_monthly_cost: float = 0,
                 hire_start_week: int = 1, pipeline_factor: float = 1) -> dict:
    a = app()
    if lose_client and lose_client not in a.result["scenario_defaults"]["clients"]:
        raise ValueError("lose_client must be one of: " + ", ".join(a.result["scenario_defaults"]["clients"]))
    sc = {"pay_delay_days": pay_delay_days, "cost_cut_pct": cost_cut_pct, "lose_client": lose_client, "pipeline_factor": pipeline_factor,
          "hires": [{"role": "new hire", "monthly_cost": hire_monthly_cost, "start_week": hire_start_week}] if hire_monthly_cost else []}
    out = a.scenario(sc)
    return {"scenario": out["scenario"], "headline": out["headline"], "base_headline": out["base_headline"],
            "weeks": [{k: w[k] for k in ("index", "p10", "p50", "p90", "p_below_buffer")} for w in out["weeks"]]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_runway": {"fn": run_runway, "readOnly": False, "schema": _schema({}),
                   "description": "Run the 13-week cash forecast now (2,000 seeded simulations of when each client pays) and write output/latest.json."},
    "get_forecast": {"fn": get_forecast, "readOnly": True, "schema": _schema({}),
                     "description": "Weekly P10/P50/P90 closing cash, the chance of ending below the buffer, and the headline."},
    "get_chase_list": {"fn": get_chase_list, "readOnly": True, "schema": _schema({}),
                       "description": "Overdue invoices in chase order with cash impact, risk, suggested tone and status."},
    "run_scenario": {"fn": run_scenario, "readOnly": True,
                     "description": "What-if on the same simulation: payers later or earlier (days), cost cut (0-0.5), lose a retainer client, a new hire's monthly cost and start week, pipeline probability factor.",
                     "schema": _schema({"pay_delay_days": {"type": "number"}, "cost_cut_pct": {"type": "number"}, "lose_client": {"type": "string"},
                                        "hire_monthly_cost": {"type": "number"}, "hire_start_week": {"type": "integer"}, "pipeline_factor": {"type": "number"}})},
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
                "instructions": "Runway forecasts cash 13 weeks out from how clients really pay. Start with get_forecast."}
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
