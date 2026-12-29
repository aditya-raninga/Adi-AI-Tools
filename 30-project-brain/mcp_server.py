#!/usr/bin/env python3
"""MCP server for Project Brain. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add project-brain -- python3 /full/path/to/30-project-brain/mcp_server.py
    claude mcp add project-brain-demo -- python3 /full/path/to/30-project-brain/mcp_server.py --demo

Tools
    run_project_brain()                 rebuild every project's wiki; returns status, top risks and decisions (writes output/latest.json)
    ask_project(question, project?)     answer a question with verified citations
    get_wiki_page(page, project?)       one wiki page: overview, decisions, risks, actions, people, glossary or timeline
    get_new_pm_briefing(project?)       the new project manager briefing

Read-only: nothing is sent, posted or changed in Slack, Jira, Gmail or anywhere else.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from brain.app import BrainApp  # noqa: E402
from brain.env import load_env  # noqa: E402
from brain.first_run import ensure_key  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "project-brain", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[BrainApp] = None
PAGES = ["overview", "decisions", "risks", "actions", "questions", "people", "glossary", "timeline"]


def app() -> BrainApp:
    global _APP
    if _APP is None:
        _APP = BrainApp(demo=DEMO, env=ensure_key(load_env([TOOL_DIR, TOOL_DIR.parent]), TOOL_DIR, skip=True))
        _APP.refresh()
    return _APP


def _project(project: str) -> str:
    a = app()
    if not project:
        if not a.data:
            raise ValueError("No projects configured.")
        return next(iter(a.data))
    d = a.project(project)
    if d is None:
        raise ValueError(f"No project matching '{project}'. Known: " + ", ".join(x["project"].name for x in a.data.values()))
    return d["project"].id


def run_project_brain(demo: bool = True) -> dict:
    global _APP, DEMO
    if demo != DEMO:
        DEMO, _APP = demo, None
    a = app()
    a.refresh()
    return json.loads((a.out_dir / "latest.json").read_text(encoding="utf-8"))


def ask_project(question: str, project: str = "") -> dict:
    r = app().ask(_project(project), question)
    return {"answer": r["answer"], "mode": r["mode"],
            "citations": [{"source_id": c["source_id"], "quote": c["quote"], "source": (c.get("source") or {}).get("title", ""),
                           "kind": (c.get("source") or {}).get("kind", ""), "when": (c.get("source") or {}).get("when", "")} for c in r["citations"]]}


def get_wiki_page(page: str, project: str = "") -> dict:
    if page not in PAGES:
        raise ValueError("page must be one of " + ", ".join(PAGES))
    pg = app().page(_project(project))
    if page == "overview":
        return {k: pg[k] for k in ("name", "client", "summary", "overview_summary", "status", "milestones", "new_this_week")}
    return {"project": pg["name"], page: pg[page]}


def get_new_pm_briefing(project: str = "") -> dict:
    pg = app().page(_project(project))
    b = pg["briefing"]
    return {"project": pg["name"], "client": pg["client"], "tldr": b["tldr_ai"] or b["tldr"], "status": pg["status"], "first_week": b["advice"],
            "who_to_meet": b["who_to_meet"], "top_risks": [r["text"] for r in b["top_risks"]], "open_questions": [q["text"] for q in b["open_questions"]],
            "landmines": b["landmines"], "upcoming": b["upcoming"]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


PROJ = {"type": "string", "description": "Project or client name (default: the first project)"}
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_project_brain": {"fn": run_project_brain, "readOnly": True,
                          "description": "Rebuild the project wikis from Slack, Jira, email and meeting notes. Returns each project's status (RAG, % done, "
                                         "days to go-live), top risks, recent decisions and open questions.",
                          "schema": _schema({"demo": {"type": "boolean", "description": "Use the made-up demo projects (default true)."}})},
    "ask_project": {"fn": ask_project, "readOnly": True,
                    "description": "Ask a question about a project. Every citation is checked word for word against its source.",
                    "schema": _schema({"question": {"type": "string"}, "project": PROJ}, ["question"])},
    "get_wiki_page": {"fn": get_wiki_page, "readOnly": True, "description": "One wiki page for a project.",
                      "schema": _schema({"page": {"type": "string", "enum": PAGES}, "project": PROJ}, ["page"])},
    "get_new_pm_briefing": {"fn": get_new_pm_briefing, "readOnly": True,
                            "description": "Briefing for a project manager taking over: one-line summary, first-week advice, who to meet, risks, landmines.",
                            "schema": _schema({"project": PROJ})},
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
                "instructions": "Project Brain keeps a cited wiki per project. Start with run_project_brain or get_new_pm_briefing."}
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
