#!/usr/bin/env python3
"""MCP server for Account Research (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add account-research -- python3 /full/path/to/06-account-research/mcp_server.py
    claude mcp add account-research-demo -- python3 /full/path/to/06-account-research/mcp_server.py --demo

Tools
    run_account_research(account)   a call briefing for the account, every item cited; writes output/latest.json
    ask(account, question)          a cited answer from the account's pages
    get_sources(account)            the saved pages, with prompt-injection flags (read-only)
    list_accounts()                 the accounts and their page counts (read-only)

Nothing here posts or submits anything; pages are only read.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from research import first_run  # noqa: E402
from research.app import ResearchApp  # noqa: E402
from research.config import TOOL_DIR as TD  # noqa: E402
from research.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "account-research", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[ResearchApp] = None


def app() -> ResearchApp:
    global _APP
    if _APP is None:
        _APP = ResearchApp(demo=DEMO, env=first_run.ensure_key(load_env([TD, TD.parent]), TD, demo=DEMO, skip=True))
    return _APP


def _acct(name: str):
    a = app().account(name)
    if a is None:
        raise ValueError(f"No account matching '{name}'. Known: " + ", ".join(x.name for x in app().accounts))
    return a


def run_account_research(account: str) -> dict:
    b, err = app().briefing(_acct(account).name)
    if not b:
        raise ValueError(err)
    keep = ("account", "mode", "as_of", "summary", "facts", "news", "priorities", "questions", "watch_outs", "unknowns", "sources")
    out = {k: b.get(k) for k in keep}
    out["sources"] = [{k: s[k] for k in ("n", "id", "url", "title", "flagged")} for s in b["sources"]]
    return out


def ask(account: str, question: str) -> dict:
    th, err = app().ask(question, _acct(account).name)
    if not th:
        raise ValueError(err)
    t = th["turns"][-1]
    return {"question": t["question"], "mode": t["mode"], "answer": [{"text": p["text"], "refs": p["refs"]} for p in t["answer"]],
            "sources": [{k: s[k] for k in ("n", "id", "url", "title", "flagged")} for s in t["sources"]], "follow_ups": t["follow_ups"], "notes": t["notes"]}


def get_sources(account: str) -> dict:
    a = _acct(account)
    return {"account": a.name, "sources": [{k: v for k, v in app().source_row(p).items() if k != "description"} for p in a.pages]}


def list_accounts() -> dict:
    return {"accounts": [{"name": a.name, "kind": a.kind, "pages": len(a.public), "suggested": a.suggested} for a in app().accounts]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


A = {"type": "string", "description": "Account name, or part of it"}
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_account_research": {"fn": run_account_research, "readOnly": False,
                             "description": "A call briefing for one account: summary, facts, news, priorities, questions to ask, watch-outs; every item cites its pages. Saved locally.",
                             "schema": _schema({"account": A}, ["account"])},
    "ask": {"fn": ask, "readOnly": False, "description": "Ask a question about an account; the answer cites numbered sources. Saved to the local history.",
            "schema": _schema({"account": A, "question": {"type": "string"}}, ["account", "question"])},
    "get_sources": {"fn": get_sources, "readOnly": True, "description": "The account's saved pages, with flags for pages that contain text aimed at an AI.",
                    "schema": _schema({"account": A}, ["account"])},
    "list_accounts": {"fn": list_accounts, "readOnly": True, "description": "Accounts with saved research.", "schema": _schema({})},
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
                "instructions": "Account Research answers questions about clients and prospects from their public pages, with citations. Start with list_accounts."}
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
