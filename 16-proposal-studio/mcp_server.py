#!/usr/bin/env python3
"""MCP server for Proposal Studio (stdlib JSON-RPC 2.0 over stdio, one message per line).

    claude mcp add proposal-studio -- python3 /full/path/to/16-proposal-studio/mcp_server.py
    claude mcp add proposal-studio-demo -- python3 /full/path/to/16-proposal-studio/mcp_server.py --demo

Tools
    run_proposal_studio(brief, client, title?)   draft and price a new proposal from a brief (saved locally)
    list_proposals()                             read-only: every proposal with status, chosen option and value
    get_proposal(id)                             read-only: one proposal's scope, sections and good/better/best pricing
    get_pricing_basis()                          read-only: the past-project medians, rate card and contingency behind every price

Nothing here sends, posts or changes anything in another system.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from studio.app import ProposalStudio  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "proposal-studio", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[ProposalStudio] = None


def app() -> ProposalStudio:
    global _APP
    if _APP is None:
        _APP = ProposalStudio(demo=DEMO)
        _APP.refresh()
    return _APP


def _summary(v: dict) -> dict:
    p, pr = v["proposal"], v["pricing"]
    return {"id": p["id"], "title": p["title"], "client": p["client"], "status": p["status"], "by_claude": p["by_claude"], "notes": p["notes"],
            "budget": [p["budget_low"], p["budget_high"]], "deadline": p["deadline"], "headline": pr["headline"], "recommended": pr["recommended"],
            "options": [{k: o[k] for k in ("level", "tag", "name", "price", "total_days", "end", "fits_budget", "fits_deadline", "margin")} for o in pr["options"]],
            "scope": [{k: i[k] for k in ("id", "name", "tier", "included", "days", "basis")} for i in p["scope"]], "sections": p["sections"]}


def run_proposal_studio(brief: str, client: str, title: str = "") -> dict:
    v, err = app().create(brief, client, title)
    if v is None:
        raise ValueError(err)
    return _summary(v)


def list_proposals() -> dict:
    return {"proposals": app().listing()}


def get_proposal(id: str) -> dict:  # noqa: A002
    v = app().view(id)
    if v is None:
        raise ValueError(f"No proposal '{id}'. Use list_proposals for the ids.")
    return _summary(v)


def get_pricing_basis() -> dict:
    return app().basis()


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_proposal_studio": {"fn": run_proposal_studio, "readOnly": False,
                            "description": "Draft and price a proposal from a client brief: scope from your library, days from past-project medians, good/better/best options. Saved locally only.",
                            "schema": _schema({"brief": {"type": "string"}, "client": {"type": "string"}, "title": {"type": "string"}}, ["brief", "client"])},
    "list_proposals": {"fn": list_proposals, "readOnly": True, "description": "Every proposal with status, chosen or recommended option and value.", "schema": _schema({})},
    "get_proposal": {"fn": get_proposal, "readOnly": True, "description": "One proposal: scope, sections and good/better/best pricing with timeline and budget fit.",
                     "schema": _schema({"id": {"type": "string"}}, ["id"])},
    "get_pricing_basis": {"fn": get_pricing_basis, "readOnly": True, "description": "The past-project medians, rate card and contingency behind every price.",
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
                "instructions": "Proposal Studio drafts and prices proposals from your past projects. Start with list_proposals or run_proposal_studio."}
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
