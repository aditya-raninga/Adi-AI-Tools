"""Resolve task-level accountability from an explicit override or an exact RACI deliverable match.

A task row takes precedence over a group row. Missing, invalid or ambiguous coverage is reported, never guessed.
"""
from __future__ import annotations


def resolve(people, board, item):
    valid = {p["id"] for p in people}
    if "accountable" in item:
        pid = item["accountable"]
        if pid is None or pid == "":
            return {"person": None, "source": "task", "issue": "missing", "detail": "No Accountable person assigned to this task."}
        if not isinstance(pid, str) or pid not in valid:
            return {"person": None, "source": "task", "issue": "invalid_person", "detail": "The task's Accountable person is no longer on the team."}
        return {"person": pid, "source": "task", "issue": None, "detail": "Explicit task assignment."}

    def normal(value):
        return str(value or "").strip().casefold()

    task = normal(item.get("name"))
    group = next((normal(g["title"]) for g in board["groups"] if g["id"] == item.get("group")), "")
    rows = [r for r in board.get("raci", []) if task and normal(r.get("deliverable")) == task]
    source = "raci_task"
    if not rows:
        rows = [r for r in board.get("raci", []) if group and normal(r.get("deliverable")) == group]
        source = "raci_group"
    if not rows:
        return {"person": None, "source": "none", "issue": "missing", "detail": "No task assignment or matching task/group RACI row."}
    if any(not isinstance(r.get("A"), str) or r["A"] not in valid for r in rows):
        return {"person": None, "source": source, "issue": "invalid_person", "detail": "The matching RACI row needs a valid Accountable team member."}
    assigned = {r["A"] for r in rows}
    if len(assigned) != 1:
        return {"person": None, "source": source, "issue": "ambiguous", "detail": "Matching RACI rows disagree on who is Accountable."}
    return {"person": next(iter(assigned)), "source": source, "issue": None,
            "detail": "Inherited from the matching task RACI row." if source == "raci_task" else "Inherited from the matching group RACI row."}


def gaps(people, board):
    out = []
    for item in board["items"]:
        result = resolve(people, board, item)
        if result["issue"]:
            out.append(dict(result, board=board["id"], board_name=board["name"], item=item["id"], name=item["name"]))
    return out
