#!/usr/bin/env python3
"""MCP server for Deck Engine.

Lets Claude Desktop, Claude Code or any MCP client write a deck and read what is on it. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add deck-engine -- python3 /full/path/to/28-deck-engine/mcp_server.py
    claude mcp add deck-engine-demo -- python3 /full/path/to/28-deck-engine/mcp_server.py --demo

Tools
    run_deck(deck_id)        write the deck's words (Claude when a key is set), run the anti-spin guard, write output/latest.json
    list_decks()             every deck with its type, status and honesty findings (read-only)
    get_slides(deck_id)      the deck's slides as structured content (read-only)
    get_honesty(deck_id)     what the anti-spin guard found and fixed (read-only)

Nothing here sends, posts or changes anything in another system. run_deck writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from deck.app import DeckApp  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "deck-engine", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[DeckApp] = None


def app() -> DeckApp:
    global _APP
    if _APP is None:
        _APP = DeckApp(demo=DEMO)
    return _APP


def run_deck(deck_id: str) -> dict:
    r = app().generate(deck_id)
    path = app().write_latest(deck_id)
    v = app().view(deck_id)
    return {"title": v["title"], "status": v["status"], "headline": v["content"]["headline"], "written_by": r["by"], "checks": r["checks"],
            "honesty_findings": r["honesty"], "slides": len([s for s in v["slides"] if not s["hidden"]]), "latest_json": str(path)}


def list_decks() -> dict:
    return {"decks": app().summaries()}


def get_slides(deck_id: str) -> dict:
    v = app().view(deck_id)
    return {"title": v["title"], "theme": v["theme"],
            "slides": [{k: s[k] for k in s if k not in ("notes",)} for s in v["slides"] if not s["hidden"]]}


def get_honesty(deck_id: str) -> dict:
    v = app().view(deck_id)
    return {"title": v["title"], "status": v["status"], "status_why": v["status_why"], "first_draft_findings": v["spin"].get("first_draft", []),
            "fixed_by_rules": v["checks"], "open_findings": v["honesty"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


DID = {"deck_id": {"type": "string", "description": "Deck id from list_decks, e.g. d1"}}
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_deck": {"fn": run_deck, "readOnly": False,
                 "description": "Write a deck's words from its numbers and notes, with the anti-spin guard (misses stay misses). Writes local files only.",
                 "schema": _schema(DID, ["deck_id"])},
    "list_decks": {"fn": list_decks, "readOnly": True, "description": "Every deck with its type, status and open honesty findings.", "schema": _schema({})},
    "get_slides": {"fn": get_slides, "readOnly": True, "description": "One deck's slides as structured content.", "schema": _schema(DID, ["deck_id"])},
    "get_honesty": {"fn": get_honesty, "readOnly": True, "description": "What the anti-spin guard found in the first draft, what it fixed and what is still open.",
                    "schema": _schema(DID, ["deck_id"])},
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
                "instructions": "Deck Engine writes honest SteerCo, QBR and board decks. Start with list_decks."}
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
