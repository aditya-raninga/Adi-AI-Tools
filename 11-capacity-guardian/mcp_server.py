#!/usr/bin/env python3
"""MCP server for Capacity Guardian. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add capacity-guardian -- python3 /full/path/to/11-capacity-guardian/mcp_server.py
    claude mcp add capacity-guardian-demo -- python3 /full/path/to/11-capacity-guardian/mcp_server.py --demo

Tools
    run_capacity_guardian()          build the grid, alerts and rebalance; write output/latest.json; return the headline numbers
    get_alerts(kind?)                overloads, bookings on days off and spare capacity (from output/latest.json)
    get_person(name)                 one person's utilisation per week (from output/latest.json)
    get_rebalance_moves(person?)     the optimiser's proposed moves (from output/latest.json)

Nothing here changes the team or any other system. run_capacity_guardian writes only output/latest.json.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from guardian.app import GuardianApp  # noqa: E402
from guardian.env import load_env  # noqa: E402
from guardian.first_run import KEY_NAME, TEST_NO_KEY_ENV  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "capacity-guardian", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[GuardianApp] = None


def app() -> GuardianApp:
    global _APP
    if _APP is None:
        env = load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(TEST_NO_KEY_ENV):
            env.pop(KEY_NAME, None)
        _APP = GuardianApp(demo=DEMO, settings_path=TOOL_DIR / "settings.ini", env=env)
    return _APP


def _latest() -> dict:
    f = app().out_dir / "latest.json"
    if not f.is_file():
        app().write_latest()
    return json.loads(f.read_text(encoding="utf-8"))


def run_capacity_guardian() -> dict:
    a = app()
    b = a.brief()
    d = _latest()
    return {"demo": d["demo"], "ai": d["ai"], "team": d["team"], "weeks": [d["weeks"][0], d["weeks"][-1]], "headline": b["headline"],
            "overload_hours_before": d["overload_hours_before"], "overload_hours_after": d["overload_hours_after"],
            "overloaded_people": sorted({x["person_name"] for x in d["alerts"] if x["kind"] == "overload"}), "moves": len(d["moves"]),
            "injection_flags": d["injection_flags"]}


def get_alerts(kind: str = "") -> dict:
    if kind and kind not in ("overload", "time_off", "bench"):
        raise ValueError("kind must be overload, time_off or bench")
    return {"alerts": [{"kind": x["kind"], "person": x["person_name"], "weeks": x["weeks"], "hours": x["excess_hours"], "text": x["text"]}
                       for x in _latest()["alerts"] if not kind or x["kind"] == kind]}


def get_person(name: str) -> dict:
    d = _latest()
    low = (name or "").lower()
    hit = next((n for n in d["utilisation"] if n.lower() == low), None) or next((n for n in d["utilisation"] if low and low in n.lower()), None)
    if hit is None:
        raise ValueError(f"No one called {name}. People: " + ", ".join(d["utilisation"]))
    return {"name": hit, "weeks": [{"week": w, "utilisation_pct": p} for w, p in zip(d["weeks"], d["utilisation"][hit])],
            "alerts": [x["text"] for x in d["alerts"] if x["person_name"] == hit]}


def get_rebalance_moves(person: str = "") -> dict:
    d = _latest()
    low = (person or "").lower()
    names = {p.id: p.name for p in app().team.people}
    rows = [{**m, "person_name": names.get(m["person"], m["person"]), "to_name": names.get(m["to"], m["to"])} for m in d["moves"]]
    if low:
        rows = [m for m in rows if low in m["person_name"].lower() or low in (m["to_name"] or "").lower()]
    return {"hours_over_before": d["overload_hours_before"], "hours_over_after": d["overload_hours_after"], "moves": rows}


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


TOOLS: Dict[str, Dict[str, Any]] = {
    "run_capacity_guardian": {"fn": run_capacity_guardian, "readOnly": False, "schema": _schema({}),
                              "description": "Build the people x weeks grid, alerts and min-cost-flow rebalance; writes output/latest.json."},
    "get_alerts": {"fn": get_alerts, "readOnly": True, "schema": _schema({"kind": {"type": "string", "enum": ["overload", "time_off", "bench"]}}),
                   "description": "Overloads, bookings on days off, and people with spare capacity."},
    "get_person": {"fn": get_person, "readOnly": True, "schema": _schema({"name": {"type": "string"}}, ["name"]),
                   "description": "One person's utilisation (% of capacity) for every week shown, plus their alerts."},
    "get_rebalance_moves": {"fn": get_rebalance_moves, "readOnly": True, "schema": _schema({"person": {"type": "string"}}),
                            "description": "The optimiser's proposed moves (reassign, delay, outside help), optionally for one person."},
}


def _call(params: dict) -> dict:
    tool = TOOLS.get(params.get("name", ""))
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool: {params.get('name')}"}], "isError": True}
    try:
        fn: Callable[..., Any] = tool["fn"]
        result = json.loads(json.dumps(fn(**(params.get("arguments") or {})), default=str))
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}], "structuredContent": result, "isError": False}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict) -> Any:
    method = msg.get("method", "")
    if method == "initialize":
        return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Capacity Guardian shows who is overloaded week by week and how to rebalance. Start with run_capacity_guardian."}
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
