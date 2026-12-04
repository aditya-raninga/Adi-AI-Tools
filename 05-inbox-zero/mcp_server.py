#!/usr/bin/env python3
"""MCP server for Inbox Zero (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add inbox-zero -- python3 /full/path/to/05-inbox-zero/mcp_server.py
    claude mcp add inbox-zero-demo -- python3 /full/path/to/05-inbox-zero/mcp_server.py --demo

Tools
    run_inbox_zero()              triage the inbox now; writes output/latest.json and returns the headline
    get_threads(split?, account?) threads from output/latest.json's last run, ranked (read-only)
    get_scope_creep(account?)     out-of-scope and over-limit requests found in emails (read-only)
    get_follow_ups()              threads waiting on them and promises you owe (read-only)

Nothing here sends email or changes a mailbox.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from inboxzero import first_run  # noqa: E402
from inboxzero.app import InboxApp  # noqa: E402
from inboxzero.config import TOOL_DIR as TD, output_dir  # noqa: E402
from inboxzero.env import load_env  # noqa: E402
from inboxzero.triage import SPLITS  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "inbox-zero", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _latest() -> dict:
    p = output_dir() / "latest.json"
    if not p.is_file():
        run_inbox_zero()
    return json.loads(p.read_text(encoding="utf-8"))


def run_inbox_zero() -> dict:
    app = InboxApp(demo=DEMO, env=first_run.ensure_key(load_env([TD, TD.parent]), TD, demo=DEMO, skip=True))
    app.refresh()
    data = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
    return {"generated_at": data["generated_at"], "demo": data["demo"], "ai": data["ai"], "headline": data["headline"],
            "accounts": [{k: a[k] for k in ("name", "risk", "risk_score", "open")} for a in data["accounts"]],
            "top_threads": data["top_threads"][:5], "injection_flags": data["injection_flags"], "claude_usage": data["claude_usage"]}


def get_threads(split: str = "", account: str = "") -> dict:
    data = _latest()
    ids = [s for s, _ in SPLITS]
    if split and split not in ids:
        raise ValueError(f"split must be one of {', '.join(ids)}")
    rows = data["top_threads"]
    if account:
        names = [a["name"] for a in data["accounts"] if account.lower() in a["name"].lower()]
        if not names:
            raise ValueError(f"No account matching '{account}'. Known: " + ", ".join(a["name"] for a in data["accounts"]))
        rows = [r for r in rows if r["account"] in names]
    if split == "follow_ups":
        rows = data["follow_ups"]
    elif split == "priority":
        rows = [r for r in rows if r["bucket"] in ("urgent", "today")]
    return {"generated_at": data["generated_at"], "threads": rows}


def get_scope_creep(account: str = "") -> dict:
    data = _latest()
    rows = [r for r in data["scope_creep"] if not account or account.lower() in r["account"].lower()]
    return {"items": rows, "given_away": sum(1 for r in rows if r["given_away"])}


def get_follow_ups() -> dict:
    data = _latest()
    return {"follow_ups": data["follow_ups"], "promises": data["promises"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_inbox_zero": {"fn": run_inbox_zero, "readOnly": False,
                       "description": "Triage the inbox now (read-only on the mailbox; writes output/latest.json). Returns counts, account risk and the top threads.",
                       "schema": _schema({})},
    "get_threads": {"fn": get_threads, "readOnly": True,
                    "description": "Threads that need a reply, ranked, from the last run. Optional split (priority, follow_ups...) and account filter.",
                    "schema": _schema({"split": {"type": "string", "enum": [s for s, _ in SPLITS]}, "account": {"type": "string"}})},
    "get_scope_creep": {"fn": get_scope_creep, "readOnly": True,
                        "description": "Client requests in emails that the SOW excludes, that exceed a limit, or that the SOW does not cover; and whether the team already agreed.",
                        "schema": _schema({"account": {"type": "string"}})},
    "get_follow_ups": {"fn": get_follow_ups, "readOnly": True,
                       "description": "Threads waiting on the client, and promises your team made that are open or overdue.",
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
                "instructions": "Inbox Zero triages a client inbox. Call run_inbox_zero first, then the get_ tools."}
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
