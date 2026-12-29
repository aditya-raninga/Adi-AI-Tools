#!/usr/bin/env python3
"""MCP server for Autopilot PM. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add autopilot-pm -- python3 /full/path/to/31-autopilot-pm/mcp_server.py
    claude mcp add autopilot-pm-demo -- python3 /full/path/to/31-autopilot-pm/mcp_server.py --demo

Tools
    run_autopilot(cadence, mode?)   run the Monday plan, mid-week risk sweep or Friday report; returns the brief (writes output/latest.json)
    get_last_run()                  the latest run's brief, steps and gaps, from output/latest.json
    list_sibling_tools()            the sibling tools found and what each was last seen offering

The policy trusts read-only annotations and run_ refresh names. Use trusted sibling code only.
Refresh calls can change local sibling workspace state; metadata is not an execution sandbox.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from autopilot.app import AutopilotApp  # noqa: E402
from autopilot.config import CADENCES  # noqa: E402
from autopilot.env import load_env  # noqa: E402
from autopilot.first_run import ensure_key  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "autopilot-pm", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[AutopilotApp] = None


def app() -> AutopilotApp:
    global _APP
    if _APP is None:
        _APP = AutopilotApp(demo=DEMO, env=ensure_key(load_env([TOOL_DIR, TOOL_DIR.parent]), TOOL_DIR, skip=True), speed=50.0)
    return _APP


def run_autopilot(cadence: str, mode: str = "") -> dict:
    mode = mode or ("replay" if DEMO else "live")
    run = app().start(cadence, mode, wait=True)
    snap = run.snapshot()
    b = snap.get("brief") or {}
    return {"run_id": run.id, "cadence": cadence, "mode": mode, "status": run.status, "headline": b.get("headline", ""),
            "bullets": [x["text"] for x in b.get("bullets", [])], "gaps": b.get("gaps", []),
            "steps": [{"step": e.get("step"), "tool": f"{e.get('server')}.{e.get('tool')}", "ok": e.get("ok"), "summary": e.get("summary")}
                      for e in snap["events"] if e["type"] == "result"]}


def get_last_run() -> dict:
    path = app().out_dir / "latest.json"
    if not path.is_file():
        raise ValueError("No run yet. Call run_autopilot first.")
    return json.loads(path.read_text(encoding="utf-8"))


def list_sibling_tools() -> dict:
    return {"siblings": app().siblings()}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_autopilot": {"fn": run_autopilot, "readOnly": False,
                      "description": "Run one weekly cadence (monday plan, midweek risk sweep, friday report) across the sibling tools and return "
                                     "the brief with cited steps and any gaps. mode 'replay' plays the recorded demo run; 'live' calls the siblings. "
                                     "Writes only this tool's own output folder.",
                      "schema": _schema({"cadence": {"type": "string", "enum": sorted(CADENCES)},
                                         "mode": {"type": "string", "enum": ["live", "replay"]}}, ["cadence"])},
    "get_last_run": {"fn": get_last_run, "readOnly": True, "description": "The latest run's headline, bullets, gaps and siblings used.",
                     "schema": _schema({})},
    "list_sibling_tools": {"fn": list_sibling_tools, "readOnly": True,
                           "description": "Sibling tools found next to this one, whether they answered, and the tools each offers.",
                           "schema": _schema({})},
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
                "instructions": "Autopilot PM runs a weekly PM cadence across the other tools. Start with run_autopilot."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                           "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}}
                          for n, t in TOOLS.items()]}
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
