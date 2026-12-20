#!/usr/bin/env python3
"""MCP server for Incident Command.

Lets Claude Desktop, Claude Code or any MCP client see what is on fire and how past incidents went. Standard library only:
JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add incident-command -- python3 /full/path/to/20-incident-command/mcp_server.py
    claude mcp add incident-command-demo -- python3 /full/path/to/20-incident-command/mcp_server.py --demo

Tools
    run_incident_command()       re-read alerts and Slack incident channels; writes output/latest.json; returns the headline numbers
    list_incidents(status?)      incidents with severity, status, duration, time to acknowledge (from output/latest.json)
    get_incident(id)             one incident's timeline, metrics, comms drafts and postmortem
    open_action_items()          postmortem action items not yet done, across incidents

Nothing here posts, pages or emails anyone. run_incident_command writes only local files (output/), so it is not marked read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from incident.app import App  # noqa: E402
from incident.config import output_dir  # noqa: E402
from incident.env import load_env  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "incident-command", "version": "1.0.0"}
DEMO = "--demo" in sys.argv[1:]


def _app() -> App:
    app = App(demo=DEMO, env={} if DEMO else load_env([TOOL_DIR, TOOL_DIR.parent]), settings_path=TOOL_DIR / "settings.ini")
    app.refresh()
    return app


def _latest() -> dict:
    path = output_dir() / ("latest-demo.json" if DEMO else "latest.json")
    if not path.is_file():
        run_incident_command()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("demo") != DEMO:
        run_incident_command()
        data = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_incident_command() -> dict:
    app = _app()
    if not app.generated_at:
        raise ValueError("Check the incident workspace before refreshing.")
    d = json.loads(app.latest_path.read_text(encoding="utf-8"))
    return {"generated_at": d["generated_at"], "ai": d["ai"], "kpis": d["kpis"], "warnings": app.warnings, "injection_flags": d["injection_flags"]}


def list_incidents(status: str = "") -> dict:
    if status and status not in ("active", "resolved"):
        raise ValueError("status must be active or resolved")
    d = _latest()
    rows = [i for i in d["incidents"] if not status or (i["status"] == "Resolved") == (status == "resolved")]
    return {"kpis": d["kpis"], "incidents": rows, "demo": d["demo"]}


def get_incident(id: str) -> dict:  # noqa: A002 - matches the tool's argument name
    det = _app().detail(id.upper())
    if det is None:
        raise ValueError(f"No incident '{id}'. Call list_incidents for the ids.")
    out = {k: det[k] for k in ("id", "title", "severity", "status", "client", "service", "users_affected", "metrics", "roles", "drafts", "postmortem")}
    out["timeline"] = [{k: e[k] for k in ("at", "label", "who", "text")} for e in det["timeline"]]
    return out


def open_action_items() -> dict:
    d = _latest()
    return {"actions": [dict(a, incident=iid) for iid, pm in d["postmortems"].items() for a in pm["actions"] if not a["done"]]}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_incident_command": {"fn": run_incident_command, "readOnly": False,
                             "description": "Re-read the alerts and Slack incident channels (read-only) and rebuild every timeline; writes output/latest.json.",
                             "schema": _schema({})},
    "list_incidents": {"fn": list_incidents, "readOnly": True,
                       "description": "Incidents with severity, status, client, duration and time to acknowledge, plus team response metrics.",
                       "schema": _schema({"status": {"type": "string", "enum": ["active", "resolved"]}})},
    "get_incident": {"fn": get_incident, "readOnly": True,
                     "description": "One incident: timeline from alerts and Slack, metrics, roles, client and internal update drafts, and the postmortem.",
                     "schema": _schema({"id": {"type": "string"}}, ["id"])},
    "open_action_items": {"fn": open_action_items, "readOnly": True,
                          "description": "Postmortem action items not yet done, with owner and due date.",
                          "schema": _schema({})},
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
                "instructions": "Incident Command tracks incidents from alerts and Slack. Start with list_incidents."}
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
