"""Turning "how we run projects" into a board: templates, a rule-based generator, and Claude.

Every spec, whoever wrote it, goes through boards.validate_spec before it becomes a board. Claude's spec also gets
one repair turn with the exact problems if it fails.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .boards import validate_spec
from .claude_engine import Engine, system_blocks
from .config import ACTIONS, COLUMN_TYPES, TRIGGERS

STATUS = ["Not started", "Working on it", "Waiting on client", "Stuck", "Done"]
APPROVAL = ["Not needed", "Pending", "Approved", "Changes requested"]
STAGES = [("discovery", "Discovery"), ("research", "Research"), ("strategy", "Strategy"), ("content", "Content"), ("design", "Design"),
          ("build", "Build"), ("develop", "Build"), ("qa", "QA"), ("test", "QA"), ("review", "Client review"), ("launch", "Launch"),
          ("go-live", "Launch"), ("go live", "Launch"), ("handover", "Handover"), ("support", "Support"), ("report", "Reporting")]
STAGE_ITEMS = {
    "Discovery": ["Kick-off workshop", "Stakeholder interviews"], "Research": ["Audience research", "Competitor review"],
    "Strategy": ["Goals and success measures", "Roadmap sign-off"], "Content": ["Content plan", "Copy for key pages"],
    "Design": ["Wireframes", "Visual design"], "Build": ["Front-end build", "Integrations"], "QA": ["Test plan", "Bug bash"],
    "Client review": ["Client walkthrough", "Feedback round"], "Launch": ["Go-live checklist", "Launch day"],
    "Handover": ["Training session", "Handover documents"], "Support": ["Warranty fixes", "Monthly check-in"],
    "Reporting": ["Monthly report", "Results review"],
}
ROLE_HINTS = {"Discovery": ("account", "lead", "manager"), "Research": ("design", "account"), "Strategy": ("lead", "account"),
              "Content": ("content", "account", "design"), "Design": ("design",), "Build": ("engineer", "developer", "frontend", "backend"),
              "QA": ("qa", "test"), "Client review": ("account", "lead"), "Launch": ("lead", "engineer"), "Handover": ("account", "lead"),
              "Support": ("engineer", "qa"), "Reporting": ("data", "account")}


def pick(people: List[dict], hints: Tuple[str, ...], fallback: int = 0) -> Optional[str]:
    for h in hints:
        for p in people:
            if h in (p.get("role") or "").lower():
                return p["id"]
    return people[fallback % len(people)]["id"] if people else None


def raci_for(groups: List[str], people: List[dict], lead: Optional[str]) -> List[dict]:
    if not people:
        return []
    lead = lead or people[0]["id"]
    rows = []
    for g in groups:
        r = pick(people, ROLE_HINTS.get(g, ()), len(rows) + 1)
        c = [x for x in [pick(people, ("account",))] if x and x not in (r, lead)]
        i = [p["id"] for p in people if p["id"] not in (r, lead) and p["id"] not in c][:2]
        rows.append({"deliverable": g, "R": [r], "A": lead, "C": c, "I": i})
    return rows


def rules_spec(description: str, people: List[dict], lead: Optional[str] = None, today: Optional[date] = None, name: str = "") -> dict:
    """The no-Claude generator: reads stage words and practices from the description and builds a sensible board."""
    text = (description or "").lower()
    today = today or date.today()
    groups: List[str] = []
    for word, title in sorted(STAGES, key=lambda s: text.find(s[0]) if s[0] in text else 10 ** 6):
        if word in text and title not in groups:
            groups.append(title)
    if len(groups) < 2:
        groups = ["Discovery", "Design", "Build", "QA", "Launch"]
    approvals = bool(re.search(r"approv|sign[- ]?off|client review|feedback", text))
    hours = bool(re.search(r"hour|budget|fixed[- ]fee|retainer|time", text))
    priority = bool(re.search(r"priorit|urgent", text))
    status = list(STATUS) if re.search(r"client|waiting|feedback", text) else [s for s in STATUS if s != "Waiting on client"]
    cols = [{"title": "Owner", "type": "person", "options": []}, {"title": "Status", "type": "status", "options": status},
            {"title": "Due date", "type": "date", "options": []}]
    if approvals:
        cols.append({"title": "Client approval", "type": "status", "options": APPROVAL})
    if hours:
        cols += [{"title": "Budget hours", "type": "number", "options": []}, {"title": "Hours used", "type": "number", "options": []}]
    if priority:
        cols.append({"title": "Priority", "type": "dropdown", "options": ["High", "Medium", "Low"]})
    cols.append({"title": "Notes", "type": "text", "options": []})
    autos = [{"when": {"type": "date_arrived", "column": "Due date"}, "then": {"type": "set_status", "column": "Status", "value": "Stuck"}},
             {"when": {"type": "status_change", "column": "Status", "to": "Stuck"},
              "then": {"type": "notify", "person": "owner", "column": "Owner", "message": "{item} is stuck: check what is blocking it."}}]
    if lead:
        autos.append({"when": {"type": "status_change", "column": "Status", "to": "Stuck"},
                      "then": {"type": "notify", "person": lead, "column": None, "message": "{item} on {board} is stuck."}})
    if approvals:
        autos += [{"when": {"type": "status_change", "column": "Client approval", "to": "Changes requested"},
                   "then": {"type": "set_status", "column": "Status", "value": "Working on it"}},
                  {"when": {"type": "status_change", "column": "Client approval", "to": "Approved"},
                   "then": {"type": "set_status", "column": "Status", "value": "Done"}}]
    if "Waiting on client" in status:
        autos.append({"when": {"type": "status_change", "column": "Status", "to": "Waiting on client"},
                      "then": {"type": "set_date", "column": "Due date", "days": 3}})
    items = []
    for k, g in enumerate(groups):
        owner = pick(people, ROLE_HINTS.get(g, ()), k)
        for j, nm in enumerate(STAGE_ITEMS.get(g, [f"{g} tasks"])):
            v = {"Due date": (today + timedelta(days=7 * (k + 1) + 2 * j)).isoformat()}
            if owner:
                v["Owner"] = owner
            if hours:
                v["Budget hours"] = 8 if j else 4
            items.append({"name": nm, "group": g, "values": v})
    return {"name": name or "New project board", "description": description.strip()[:500], "columns": cols,
            "groups": [{"title": g} for g in groups], "automations": autos, "raci": raci_for(groups, people, lead), "items": items}


# ----------------------------------------------------------------------------- Claude

INSTRUCTIONS = """You design project boards for Project OS, a local work OS for agencies. The user describes how they run projects.
Return ONE board that fits their way of working:
- groups: the stages or phases they described, in order (2-8).
- columns: an Owner person column, one Status column (whose options include Done), a Due date column, plus only the extra columns
  their description needs (client approval, budget hours, priority, type...). Allowed types: status, person, date, number, text, dropdown.
  Status and dropdown columns need options; other types use an empty options list.
- automations: 3-6 rules using only these triggers and actions, referring to columns, options and groups exactly as you named them.
  Triggers: status_change(column, to), item_created(group), date_arrived(column), person_assigned(column).
  Actions: set_status(column, value), move_to_group(group), assign(column, person), notify(person: a team id or "owner" with column),
  set_date(column, days). Use null for fields an action or trigger does not use.
- raci: one row per stage; R and A, C, I use team ids only; exactly one A per row.
- items: 1-3 starter items per stage, values only for columns you defined, people as team ids, dates as YYYY-MM-DD after today.
Never invent people: use only the team ids given."""

NULLS = {"type": ["string", "null"]}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["name", "description", "columns", "groups", "automations", "raci", "items"],
    "properties": {
        "name": {"type": "string"}, "description": {"type": "string"},
        "columns": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["title", "type", "options"],
                                               "properties": {"title": {"type": "string"}, "type": {"type": "string", "enum": COLUMN_TYPES},
                                                              "options": {"type": "array", "items": {"type": "string"}}}}},
        "groups": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["title"], "properties": {"title": {"type": "string"}}}},
        "automations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["when", "then"], "properties": {
            "when": {"type": "object", "additionalProperties": False, "required": ["type", "column", "to", "group"],
                     "properties": {"type": {"type": "string", "enum": TRIGGERS}, "column": NULLS, "to": NULLS, "group": NULLS}},
            "then": {"type": "object", "additionalProperties": False, "required": ["type", "column", "value", "group", "person", "message", "days"],
                     "properties": {"type": {"type": "string", "enum": ACTIONS}, "column": NULLS, "value": NULLS, "group": NULLS, "person": NULLS,
                                    "message": NULLS, "days": {"type": ["integer", "null"]}}}}}},
        "raci": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["deliverable", "R", "A", "C", "I"], "properties": {
            "deliverable": {"type": "string"}, "R": {"type": "array", "items": {"type": "string"}}, "A": {"type": "string"},
            "C": {"type": "array", "items": {"type": "string"}}, "I": {"type": "array", "items": {"type": "string"}}}}},
        "items": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "group", "values"], "properties": {
            "name": {"type": "string"}, "group": {"type": "string"},
            "values": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["column", "value"],
                                                  "properties": {"column": {"type": "string"}, "value": {"type": ["string", "number", "null"]}}}}}}},
    },
}


def from_answer(ans: dict) -> dict:
    """Claude's strict-schema answer -> a board spec (nulls dropped, item values as a dict)."""
    spec = {k: ans.get(k) for k in ("name", "description", "columns", "groups", "raci")}
    spec["automations"] = [{"when": {k: v for k, v in (a.get("when") or {}).items() if v is not None},
                            "then": {k: v for k, v in (a.get("then") or {}).items() if v is not None}} for a in ans.get("automations") or []]
    spec["items"] = [{"name": it.get("name"), "group": it.get("group"),
                      "values": {v["column"]: v["value"] for v in it.get("values") or [] if v.get("value") not in (None, "")}}
                     for it in ans.get("items") or []]
    return spec


def to_answer(spec: dict) -> dict:
    """The inverse, used to store saved demo answers in the exact shape Claude returns."""
    when_keys, then_keys = ("type", "column", "to", "group"), ("type", "column", "value", "group", "person", "message", "days")
    return {"name": spec["name"], "description": spec.get("description", ""),
            "columns": [{"title": c["title"], "type": c["type"], "options": c.get("options") or []} for c in spec["columns"]],
            "groups": [{"title": g["title"]} for g in spec["groups"]],
            "automations": [{"when": {k: a["when"].get(k) for k in when_keys}, "then": {k: a["then"].get(k) for k in then_keys}} for a in spec["automations"]],
            "raci": spec.get("raci") or [],
            "items": [{"name": i["name"], "group": i["group"], "values": [{"column": k, "value": v} for k, v in (i.get("values") or {}).items()]}
                      for i in spec.get("items") or []]}


def answer_problems(ans: dict, people: List[str], today: date) -> List[str]:
    spec = from_answer(ans)
    probs = validate_spec(spec, people)
    if not 2 <= len(spec.get("groups") or []) <= 8:
        probs.append("use 2 to 8 groups")
    if not 1 <= len(spec["automations"]) <= 8:
        probs.append("give 1 to 8 automations")
    dates = {c["title"].lower() for c in spec.get("columns") or [] if c.get("type") == "date"}
    for it in spec["items"]:
        for k, v in it["values"].items():
            if k.lower() in dates and isinstance(v, str) and v[:10] < today.isoformat():
                probs.append(f"item '{it['name']}': date {v} is in the past")
    return probs


def generate(engine: Engine, description: str, people: List[dict], today: date) -> Tuple[Optional[dict], List[str]]:
    team = "\n".join(f"- {p['id']}: {p['name']} ({p.get('role', '')})" for p in people) or "- (no team yet: leave people empty)"
    user = f"Today is {today.isoformat()}.\nTeam ids:\n{team}\n\nHow we run projects (written by the user):\n{description.strip()[:4000]}"
    ids = [p["id"] for p in people]
    validate = lambda raw: answer_problems(raw, ids, today)  # noqa: E731
    ans = engine.ask("board", system_blocks(INSTRUCTIONS), user, SCHEMA, effort="medium", validate=validate)
    probs = validate(ans)
    return (None, probs) if probs else (from_answer(ans), [])


# ----------------------------------------------------------------------------- templates

TEMPLATES = {
    "client_delivery": ("Client delivery", "Fixed-scope client project from discovery to launch, with client sign-off at each stage.",
                        "We run fixed-fee client projects: discovery, design, build, QA and launch. The client approves designs and gives "
                        "feedback before launch. We track budget hours. Anything past its due date should be flagged."),
    "retainer": ("Monthly retainer", "Recurring monthly work with an hours budget and a monthly report.",
                 "Monthly retainer: requests come in, we prioritise them, build, client review, and a monthly report. Track hours used "
                 "against the budget hours. Urgent requests jump the queue."),
    "website_launch": ("Website launch", "Content, design, build, QA and go-live with a launch checklist.",
                       "Website launch: strategy, content, design, build, testing, go-live, then handover and training. Client sign-off on "
                       "content and design."),
    "onboarding": ("Client onboarding", "The first 30 days with a new client: access, kick-off, first deliverable.",
                   "Client onboarding: discovery and access requests, kick-off, strategy and the first report. Waiting on client is common."),
}


def template_spec(key: str, people: List[dict], lead: Optional[str], today: date, name: str = "") -> Optional[dict]:
    if key not in TEMPLATES:
        return None
    title, _, desc = TEMPLATES[key]
    return rules_spec(desc, people, lead, today, name=name or title)
