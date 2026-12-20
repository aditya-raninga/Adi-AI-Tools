#!/usr/bin/env python3
"""MCP server for Process X-Ray.

Lets Claude Desktop, Claude Code or any MCP client run the process analysis and read its results.
Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add process-xray -- python3 /full/path/to/21-process-xray/mcp_server.py
    claude mcp add process-xray-demo -- python3 /full/path/to/21-process-xray/mcp_server.py --demo

Tools
    run_process_xray(client?)     analyse the event log (demo, imported CSV or Jira), write output/latest.json, return the X-Ray
    get_bottlenecks()             the steps holding the most time, from output/latest.json
    get_rework_and_deviations()   rework loops and departures from the intended flow, from output/latest.json
    get_variants()                the most common paths through the process, from output/latest.json

Nothing here changes anything in Jira. run_process_xray writes only output/latest.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from xray.app import App  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "process-xray", "version": "1.0.0"}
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
        raise ValueError("No analysis yet. Call run_process_xray first.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_process_xray(client: str = "") -> dict:
    a = app()
    if not a.log.cases:
        raise ValueError("No event log loaded. Import a CSV or connect Jira in the app (python3 run.py), or use --demo.")
    filters = {}
    if client:
        names = a.analysis({}).get("attributes", {}).get("client", [])
        match = next((n for n in names if client.lower() in n.lower()), None)
        if match is None:
            raise ValueError(f"No client matching '{client}'. Known: {', '.join(names)}")
        filters["client"] = match
    result = a.analysis(filters)
    x = a.explain(filters)
    if filters:
        a.write_latest()
    return {"demo": a.demo, "source": a.source, "filters": filters, "summary": result["summary"],
            "headline": x.get("headline", ""), "findings": [{k: f.get(k) for k in ("title", "detail", "activity", "severity", "evidence_cases")}
                                                           for f in x.get("findings", [])],
            "recommendations": x.get("recommendations", []), "explained_by": x.get("mode"),
            "numbers_verified": f"{x.get('numbers_verified', 0)}/{x.get('numbers_checked', 0)}",
            "injection_flags": len(x.get("injection_flags", []))}


def get_bottlenecks() -> dict:
    d = _latest()
    return {"summary": d.get("summary", {}), "bottlenecks": [{k: b.get(k) for k in ("name", "median_days", "p90_days", "total_days", "share_of_time", "open_now", "slowest_cases")}
                                                              for b in d.get("bottlenecks", [])]}


def get_rework_and_deviations() -> dict:
    d = _latest()
    return {"rework_rate": d.get("summary", {}).get("rework_rate"), "conformance_rate": d.get("summary", {}).get("conformance_rate"),
            "rework_loops": d.get("rework_loops", []), "deviations": d.get("deviations", []), "drivers": d.get("drivers", []),
            "intended_flow": d.get("model", {})}


def get_variants() -> dict:
    d = _latest()
    return {"variants": d.get("variants", [])}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_process_xray": {
        "fn": run_process_xray, "readOnly": False,
        "description": "Analyse the ticket event log: throughput, bottlenecks, rework loops, conformance, with a plain-English X-Ray "
                       "whose every number is checked against the computed figures. Optionally only one client. Writes output/latest.json.",
        "schema": _schema({"client": {"type": "string", "description": "Client name, or part of it (optional)"}})},
    "get_bottlenecks": {
        "fn": get_bottlenecks, "readOnly": True,
        "description": "The process steps holding the most time (median, P90, total days, share of time), from the last analysis.",
        "schema": _schema({})},
    "get_rework_and_deviations": {
        "fn": get_rework_and_deviations, "readOnly": True,
        "description": "Rework loops, deviations from the intended flow and which clients/types drive them, from the last analysis.",
        "schema": _schema({})},
    "get_variants": {
        "fn": get_variants, "readOnly": True,
        "description": "The most common paths tickets take through the process, with case counts and durations, from the last analysis.",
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
                "instructions": "Process X-Ray mines ticket status histories. Start with run_process_xray."}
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
