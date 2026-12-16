#!/usr/bin/env python3
"""MCP server for Contract Guard.

Lets Claude Desktop, Claude Code or any MCP client review your contracts and ask about them. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add contract-guard -- python3 /full/path/to/17-contract-guard/mcp_server.py
    claude mcp add contract-guard-demo -- python3 /full/path/to/17-contract-guard/mcp_server.py --demo

Tools
    run_contract_guard()            re-read and review every contract; writes output/latest.json; returns the headline results
    list_contracts(status?)         the repository: status, risk score, findings counts, next key date (from output/latest.json)
    get_contract(id)                one contract's open findings, with quotes and what to ask for
    upcoming_dates(days?)           renewal notice deadlines, term ends and other key dates in the next N days

Nothing here sends, posts or changes anything. run_contract_guard writes only local files (output/), so it is not marked read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from contract_guard.app import STATUSES, App  # noqa: E402
from contract_guard.config import output_dir  # noqa: E402
from contract_guard.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "contract-guard", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _latest() -> dict:
    path = output_dir() / "latest.json"
    if not path.is_file():
        run_contract_guard()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("demo") != DEMO:  # the web app last ran on the other data set: refresh so answers match this server
        run_contract_guard()
        data = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_contract_guard() -> dict:
    app = App(demo=DEMO, env=load_env([TOOL_DIR, TOOL_DIR.parent]), settings_path=TOOL_DIR / "settings.ini")
    app.refresh()
    data = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
    return {"generated_at": data["generated_at"], "ai": data["ai"], "kpis": data["kpis"], "warnings": app.warnings,
            "injection_flags": data["injection_flags"],
            "contracts": [{k: c[k] for k in ("id", "client", "name", "status", "risk", "verdict", "counts")} for c in data["contracts"]]}


def list_contracts(status: str = "") -> dict:
    if status and status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    data = _latest()
    rows = [c for c in data["contracts"] if not status or c["status"] == status]
    return {"as_of": data["as_of"], "demo": data["demo"], "kpis": data["kpis"],
            "contracts": [{k: c.get(k) for k in ("id", "client", "name", "type", "status", "owner", "value", "risk", "verdict", "counts", "next_date")}
                          for c in rows]}


def get_contract(id: str) -> dict:  # noqa: A002 - matches the tool's argument name
    data = _latest()
    c = next((x for x in data["contracts"] if x["id"] == id or x["client"].lower() == id.lower()), None)
    if c is None:
        raise ValueError(f"No contract '{id}'. Known ids: " + ", ".join(x["id"] for x in data["contracts"]))
    return {**c, "key_dates": [d for d in data["key_dates"] if d["contract_id"] == c["id"]],
            "obligations": [o for o in data["obligations"] if o["contract_id"] == c["id"]]}


def upcoming_dates(days: int = 90) -> dict:
    data = _latest()
    days = max(1, min(int(days), 3650))
    return {"as_of": data["as_of"], "days": days, "dates": [d for d in data["key_dates"] if 0 <= d["days"] <= days]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_contract_guard": {"fn": run_contract_guard, "readOnly": False,
                           "description": "Re-read every contract and review it against the playbook (rules, plus Claude when a key is set). "
                                          "Writes output/latest.json and returns the repository's headline results.",
                           "schema": _schema({})},
    "list_contracts": {"fn": list_contracts, "readOnly": True,
                       "description": "The contract repository: each contract's status, risk score (0-100), findings counts and next key date.",
                       "schema": _schema({"status": {"type": "string", "enum": STATUSES}})},
    "get_contract": {"fn": get_contract, "readOnly": True,
                     "description": "One contract's open findings (rating, clause, quote, what to ask for), key dates and obligations. "
                                    "Pass the contract id from list_contracts, or the client name.",
                     "schema": _schema({"id": {"type": "string"}}, ["id"])},
    "upcoming_dates": {"fn": upcoming_dates, "readOnly": True,
                       "description": "Renewal notice deadlines, term ends and other key dates in signed contracts within the next N days.",
                       "schema": _schema({"days": {"type": "integer", "minimum": 1}})},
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
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False, default=str)}],
                "structuredContent": result, "isError": False}
    except Exception as exc:  # tool errors go back to the model, not as protocol errors
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Contract Guard reviews contracts against the owner's playbook and tracks obligations. Start with list_contracts."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return _tool_list()
    if method == "tools/call":
        return _call(msg.get("params") or {})
    raise LookupError(method)


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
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
