#!/usr/bin/env python3
"""MCP server for Roadmap Engine.

Lets Claude Desktop, Claude Code or any MCP client run the roadmap and ask what is on it. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add roadmap-engine -- python3 /full/path/to/26-roadmap-engine/mcp_server.py
    claude mcp add roadmap-engine-demo -- python3 /full/path/to/26-roadmap-engine/mcp_server.py --demo

Tools
    run_roadmap()                    process new feedback into insights, score every feature (RICE) and write the brief;
                                     writes output/latest.json
    get_roadmap(lane?)               the features by lane with their RICE scores (reads output/latest.json)
    get_feature(feature_id)          one feature's score and every customer quote linked to it
    search_feedback(query)           keyword search over the feedback

Nothing here sends, posts or changes anything in another system. run_roadmap writes only local files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from roadmap import workspace as W  # noqa: E402
from roadmap.app import RoadmapApp  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "roadmap-engine", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[RoadmapApp] = None


def app() -> RoadmapApp:
    global _APP
    if _APP is None:
        _APP = RoadmapApp(demo=DEMO)
    return _APP


def run_roadmap() -> dict:
    a = app()
    done = a.process()
    brief = a.brief(regenerate=True)
    path = a.write_latest()
    latest = json.loads(path.read_text(encoding="utf-8"))
    return {"processed": done["processed"], "insights_added": done["insights_added"], "headline": brief.get("headline", ""),
            "brief_by": brief.get("by", ""), "top_features": latest["top_features"][:5], "latest_json": str(path)}


def _latest() -> dict:
    path = app().out_dir / "latest.json"
    if not path.is_file():
        app().write_latest()
    return json.loads(path.read_text(encoding="utf-8"))


def get_roadmap(lane: str = "") -> dict:
    if lane and lane not in W.LANES:
        raise ValueError(f"lane must be one of {', '.join(W.LANES)}")
    latest = _latest()
    scored = {f["id"]: f for f in W.score(app().ws)}
    lanes = [lane] if lane else W.LANES
    return {"product": latest["product"], "generated_at": latest["generated_at"],
            "lanes": {ln: [{"id": i, "title": scored[i]["title"], "rank": scored[i]["rank"], "rice": scored[i]["rice"],
                            "accounts": scored[i]["accounts"]} for i in latest["roadmap"].get(ln, []) if i in scored] for ln in lanes}}


def get_feature(feature_id: str) -> dict:
    f = next((x for x in W.score(app().ws) if x["id"] == feature_id), None)
    if f is None:
        raise ValueError(f"No feature '{feature_id}'. Call get_roadmap for the ids.")
    fb = W.by_id(app().ws["feedback"])
    return {"id": f["id"], "title": f["title"], "lane": f.get("lane"), "rank": f["rank"], "rice": f["rice"], "reach": f["reach"],
            "impact": f["impact"], "confidence": f["confidence"], "effort": f["effort"], "accounts": f["accounts"],
            "quotes": [{"insight": i["id"], "quote": i["quote"], "account": fb.get(i["feedback_id"], {}).get("account", ""),
                        "date": fb.get(i["feedback_id"], {}).get("date", ""), "importance": i["importance"]}
                       for i in app().ws["insights"] if i.get("feature_id") == feature_id]}


def search_feedback(query: str) -> dict:
    return {"results": W.search(app().ws, query)}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_roadmap": {"fn": run_roadmap, "readOnly": False,
                    "description": "Process new feedback into insights, score every feature with RICE and write the roadmap brief. "
                                   "Writes output/latest.json (local files only).", "schema": _schema({})},
    "get_roadmap": {"fn": get_roadmap, "readOnly": True,
                    "description": "The roadmap by lane (now, next, later, shipped) with each feature's RICE rank and accounts.",
                    "schema": _schema({"lane": {"type": "string", "enum": W.LANES}})},
    "get_feature": {"fn": get_feature, "readOnly": True,
                    "description": "One feature's RICE inputs and every customer quote linked to it (quotes are verbatim).",
                    "schema": _schema({"feature_id": {"type": "string"}}, ["feature_id"])},
    "search_feedback": {"fn": search_feedback, "readOnly": True, "description": "Keyword search over customer feedback.",
                        "schema": _schema({"query": {"type": "string"}}, ["query"])},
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
                "instructions": "Roadmap Engine turns customer feedback into a RICE-ranked roadmap. Start with get_roadmap."}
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
