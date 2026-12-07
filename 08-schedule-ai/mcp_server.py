#!/usr/bin/env python3
"""MCP server for Schedule AI. Standard library only: JSON-RPC 2.0 over stdio, one message per line.

    claude mcp add schedule-ai -- python3 /full/path/to/08-schedule-ai/mcp_server.py
    claude mcp add schedule-ai-demo -- python3 /full/path/to/08-schedule-ai/mcp_server.py --demo

Tools
    run_schedule_ai()                         schedule and simulate every plan, write output/latest.json, return the headlines
    get_critical_path(plan)                   the tasks that set the date, with dates and float (from output/latest.json + the plan)
    get_milestones(plan)                      planned, P50, P85 and target odds for each milestone
    what_if(plan, task, new_duration_days)    re-run the maths with one change; nothing is saved

Nothing here changes a plan or any other system. run_schedule_ai writes only output/latest.json.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

from scheduleai import ai, cpm  # noqa: E402
from scheduleai.app import ScheduleApp  # noqa: E402
from scheduleai.config import TOOL_DIR as _TD  # noqa: E402,F401
from scheduleai.env import load_env  # noqa: E402
from scheduleai.first_run import KEY_NAME, TEST_NO_KEY_ENV  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "schedule-ai", "version": "2.0.0"}
DEMO = "--demo" in sys.argv[1:]
_APP: Optional[ScheduleApp] = None


def app() -> ScheduleApp:
    global _APP
    if _APP is None:
        env = load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(TEST_NO_KEY_ENV):
            env.pop(KEY_NAME, None)  # evals: never use a saved key
        _APP = ScheduleApp(demo=DEMO, settings_path=TOOL_DIR / "settings.ini", env=env)
    return _APP


def _plan(plan: str) -> str:
    a = app()
    if plan in a.projects:
        return plan
    low = (plan or "").lower()
    for pid, p in a.projects.items():
        if low and (low in p.name.lower() or low in p.client.lower() or low in pid):
            return pid
    raise ValueError(f"No plan matching '{plan}'. Known: " + ", ".join(f"{pid} ({p.client or p.name})" for pid, p in a.projects.items()))


def run_schedule_ai() -> dict:
    data = app().analyse_all()
    return {"demo": data["demo"], "ai": data["ai"], "plans": [
        {"id": r["id"], "name": r["name"], "client": r["client"], "planned_finish": r["finish"], "p50": r["p50"], "p85": r["p85"],
         "target": r["target"], "odds_on_target": r["odds"], "status": r["status"], "headline": r["headline"]} for r in data["projects"]],
        "injection_flags": data["injection_flags"], "claude_usage": data["claude_usage"]}


def _latest() -> dict:
    f = app().out_dir / "latest.json"
    if not f.is_file():
        app().analyse_all()
    return json.loads(f.read_text(encoding="utf-8"))


def get_critical_path(plan: str) -> dict:
    pid = _plan(plan)
    row = next((r for r in _latest()["projects"] if r["id"] == pid), None)
    a = app().analyse(pid, scenario=False)
    p, s, fc = a["project"], a["schedule"], a["forecast"]
    ids = row["critical_path"] if row else s.critical_path
    return {"plan": pid, "planned_finish": s.finish_date.isoformat(), "critical_path": [
        {"id": t, "name": p.task(t).name, "start": s.rows[t].start.isoformat(), "finish": s.rows[t].finish.isoformat(),
         "duration": p.task(t).duration, "owner": p.task(t).owner, "criticality": round(fc.criticality.get(t, 0), 2)} for t in ids if p.task(t)]}


def get_milestones(plan: str) -> dict:
    pid = _plan(plan)
    v = app().plan_view(pid)
    return {"plan": pid, "milestones": v["milestones"], "p50": v["forecast"]["p50"], "p85": v["forecast"]["p85"]}


def what_if(plan: str, task: str, new_duration_days: float) -> dict:
    pid = _plan(plan)
    p = app().projects[pid]
    if not p.task(task):
        raise ValueError(f"No task {task} in {pid}.")
    return ai.run_what_if(p, [{"op": "duration", "task": task, "value": new_duration_days}], max(400, app().s.simulations // 4))


def _schema(props: Dict[str, dict], required=()) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(required)}


PLAN = {"type": "string", "description": "Plan id, client or plan name (or part of it)"}
TOOLS: Dict[str, Dict[str, Any]] = {
    "run_schedule_ai": {"fn": run_schedule_ai, "readOnly": False,
                        "description": "Schedule (critical path) and simulate (Monte Carlo) every plan; returns planned finish, P50, P85 and the odds of "
                                       "hitting each go-live target. Writes output/latest.json.",
                        "schema": _schema({})},
    "get_critical_path": {"fn": get_critical_path, "readOnly": True,
                          "description": "The chain of zero-float tasks that sets a plan's finish date, with dates, owners and criticality index.",
                          "schema": _schema({"plan": PLAN}, ["plan"])},
    "get_milestones": {"fn": get_milestones, "readOnly": True,
                       "description": "Every milestone's planned date, P50, P85, P95, target date and odds of hitting it.",
                       "schema": _schema({"plan": PLAN}, ["plan"])},
    "what_if": {"fn": what_if, "readOnly": True,
                "description": "Re-run the critical path and Monte Carlo with one task's most-likely duration changed. Nothing is saved.",
                "schema": _schema({"plan": PLAN, "task": {"type": "string", "description": "Task id, e.g. T13"},
                                   "new_duration_days": {"type": "number"}}, ["plan", "task", "new_duration_days"])},
}


def _tool_list() -> dict:
    return {"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"],
                       "annotations": {"readOnlyHint": t["readOnly"], "destructiveHint": False, "openWorldHint": False}} for n, t in TOOLS.items()]}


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
                "instructions": "Schedule AI computes critical paths and Monte Carlo dates for project plans. Start with run_schedule_ai."}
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
