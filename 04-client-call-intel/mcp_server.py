#!/usr/bin/env python3
"""MCP server for Client Call Intel (standard library only: JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add call-intel -- python3 /full/path/to/04-client-call-intel/mcp_server.py
    claude mcp add call-intel-demo -- python3 /full/path/to/04-client-call-intel/mcp_server.py --demo

Tools
    run_call_intel()                         analyse every call again and return the headline; writes output/latest.json
    get_call(call_id)                        one call's scorecard, brief, commitments and moments
    search_moments(query?, tracker?, account?)  find call lines by keyword and tracker
    get_account_trend(account)               risk and sentiment across an account's calls (output/latest.json + library)

Business services are read-only. Live Claude receives relevant call text; local reports are written to output/.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from intel.app import IntelApp  # noqa: E402
from intel.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "client-call-intel", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[IntelApp] = None


def app() -> IntelApp:
    global _APP
    if _APP is None:
        import os

        env = {} if os.environ.get("THIRTY_TOOLS_TEST_NO_KEY") else load_env([TOOL_DIR, TOOL_DIR.parent])
        _APP = IntelApp(demo=DEMO, env=env)
    return _APP


def run_call_intel() -> dict:
    a = app()
    a.refresh()
    d = json.loads((a.out_dir / "latest.json").read_text(encoding="utf-8"))
    return {k: d[k] for k in ("calls_analysed", "riskiest_calls", "accounts", "coaching", "briefs_by", "injection_flags")}


def get_call(call_id: str) -> dict:
    c = app().call(call_id) if call_id in app().metrics else None
    if c is None:
        raise ValueError(f"No call '{call_id}'. Call run_call_intel or search_moments for ids.")
    m = c["metrics"]
    return {"id": c["id"], "title": c["title"], "account": c.get("account"), "date": c.get("date"), "brief": c["brief"], "brief_by": c["brief_by"],
            "scorecard": {k: m[k] for k in ("risk", "risk_level", "sentiment", "talk_ratio", "longest_monologue", "coaching_score", "coaching_parts", "counts")},
            "commitments": m["commitments"], "moments": m["moments"]}


def search_moments(query: str = "", tracker: str = "", account: str = "") -> dict:
    return app().search(query, tracker, account)


def get_account_trend(account: str) -> dict:
    a = app()
    hit = next((x for x in a.accounts() if account.lower() in x["account"].lower()), None) if account else None
    if hit is None:
        raise ValueError(f"No account matching '{account}'. Known: " + ", ".join(x["account"] for x in a.accounts()))
    return hit


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_call_intel": {"fn": run_call_intel, "readOnly": False,
                       "description": "Analyse every call (risk, sentiment, talk ratio, commitments, scope requests, coaching) and return the headline: "
                                      "riskiest calls, account trends and coaching. Writes output/latest.json.", "schema": _schema({})},
    "get_call": {"fn": get_call, "readOnly": True, "description": "One call's scorecard, brief, commitments and tracked moments.",
                 "schema": _schema({"call_id": {"type": "string"}}, ["call_id"])},
    "search_moments": {"fn": search_moments, "readOnly": True,
                       "description": "Find call lines by keyword, tracker (escalation, risk, scope, budget, competitor, praise, decision, commitment) and account.",
                       "schema": _schema({"query": {"type": "string"}, "tracker": {"type": "string"}, "account": {"type": "string"}})},
    "get_account_trend": {"fn": get_account_trend, "readOnly": True, "description": "Risk and sentiment across one account's calls, with its trend.",
                          "schema": _schema({"account": {"type": "string"}}, ["account"])},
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
                "instructions": "Client Call Intel scores delivery calls. Start with run_call_intel, then get_call or search_moments."}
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
