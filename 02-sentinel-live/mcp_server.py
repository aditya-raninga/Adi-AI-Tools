#!/usr/bin/env python3
"""MCP server for Sentinel Live (standard library only: JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add sentinel-live -- python3 /full/path/to/02-sentinel-live/mcp_server.py
    claude mcp add sentinel-live-demo -- python3 /full/path/to/02-sentinel-live/mcp_server.py --demo

Tools
    run_sentinel_live(account?, transcript?)  run a whole call through the co-pilot (the scripted demo call, or your
                                              'Name: text' transcript) and return the wrap-up; writes output/latest.json
    get_last_call()                           the latest call's summary, decisions, risks and follow-up draft (output/latest.json)
    get_action_items(owner?, side?)           the latest call's action items, optionally for one person or side
    get_account_context(account)              an account pack: people, budget figures and open records

Nothing here sends, posts or changes anything outside this folder.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from live.app import LiveApp  # noqa: E402
from live.config import TOOL_DIR as _TD  # noqa: E402,F401
from live.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "sentinel-live", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[LiveApp] = None


def app() -> LiveApp:
    global _APP
    if _APP is None:
        import os

        env = {} if os.environ.get("THIRTY_TOOLS_TEST_NO_KEY") else load_env([TOOL_DIR, TOOL_DIR.parent])
        _APP = LiveApp(demo=DEMO, env=env)
    return _APP


def _latest() -> dict:
    path = app().out_dir / "latest.json"
    if not path.is_file():
        raise ValueError("No call has been wrapped up yet. Run run_sentinel_live first, or finish a call in the app.")
    return json.loads(path.read_text(encoding="utf-8"))


def run_sentinel_live(account: str = "", transcript: str = "") -> dict:
    out = app().replay(account, transcript)
    w = out["wrap"]
    return {"call": out["title"], "account": out["account_name"], "lines": len(out["lines"]), "cards_shown": len(out["cards"]),
            "wrap_by": out["wrap_by"], "summary": w["summary"], "decisions": w["decisions"], "actions": w["actions"],
            "risks": w["risks"], "scope_requests": w["scope_requests"], "follow_up_email": w["follow_up_email"]}


def get_last_call() -> dict:
    d = _latest()
    return {k: d.get(k) for k in ("call", "summary", "decisions", "risks", "scope_requests", "follow_up_email", "wrap_by", "injection_flags")}


def get_action_items(owner: str = "", side: str = "") -> dict:
    if side and side not in ("us", "them"):
        raise ValueError("side must be 'us' or 'them'")
    d = _latest()
    rows = [a for a in d.get("actions", []) if (not owner or owner.lower() in a.get("owner", "").lower()) and (not side or a.get("side") == side)]
    return {"call": (d.get("call") or {}).get("title"), "actions": rows}


def get_account_context(account: str) -> dict:
    a = app()
    acc = a.account(account)
    if acc is None:
        raise ValueError(f"No account matching '{account}'. Known: " + ", ".join(x.name for x in a.accounts))
    d = acc.to_dict(a.today())
    d["items"] = [i for i in d["items"] if i["status"].lower() not in ("done", "closed", "paid")]
    return d


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_sentinel_live": {
        "fn": run_sentinel_live, "readOnly": False,
        "description": "Run a whole call through Sentinel Live and return the wrap-up (summary, decisions, actions, risks, scope requests, "
                       "follow-up email draft). With no transcript in demo mode it replays the scripted Kestrel call. Writes output/latest.json.",
        "schema": _schema({"account": {"type": "string", "description": "Account name or id"},
                           "transcript": {"type": "string", "description": "One 'Name: what they said' line per turn"}})},
    "get_last_call": {
        "fn": get_last_call, "readOnly": True,
        "description": "The most recent call's summary, decisions, risks, scope requests and follow-up email draft.",
        "schema": _schema({})},
    "get_action_items": {
        "fn": get_action_items, "readOnly": True,
        "description": "Action items from the most recent call, optionally for one owner or one side (us = the agency, them = the client).",
        "schema": _schema({"owner": {"type": "string"}, "side": {"type": "string", "enum": ["us", "them"]}})},
    "get_account_context": {
        "fn": get_account_context, "readOnly": True,
        "description": "An account's context pack: people, budget figures (hours left, renewal) and open tickets, promises, risks and decisions.",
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
                "instructions": "Sentinel Live is a disclosed call co-pilot. get_last_call and get_action_items read the latest wrap-up."}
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
