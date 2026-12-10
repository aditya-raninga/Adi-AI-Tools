"""Claude explains the rebalance and drafts the messages; code does every hour, percentage and move.

- Brief: Claude reads the grid summary, the alerts and the moves the min-cost flow chose, and writes a headline, a
  summary, a note and a short draft message for each move (to the people involved; never sent), and the risks.
- Ask: an agent loop with two read-only tools (person_schedule, find_spare) answers free questions.

Checks on every answer, live or saved: move ids and people must exist; every number, percentage and date must appear
in the facts or a tool result. A failing answer goes back to Claude once; if it still fails, the computed version is
shown. Without a key, code answers the common questions (who is overloaded, who has room, how busy is someone).
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .model import Grid, Team, pdate
from .rebalance import can_cover

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATE_TEXT = re.compile(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_DATE_DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(MONTHS) + r")[a-z]*\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_NUM = re.compile(r"(?<![A-Za-z\d.\-])\d[\d,]*(?:\.\d+)?")
_MOVE = re.compile(r"\bM\d+\b")


def wk(d: date) -> str:
    return f"{d:%b} {d.day}"


class Facts:
    def __init__(self, text: str):
        self.numbers: Set[float] = set()
        self.dates: Set[Tuple[int, int]] = set()
        self.add(text)

    def add(self, text: str) -> None:
        for m in _NUM.finditer((text or "").replace("-", " ")):
            try:
                self.numbers.add(float(m.group(0).replace(",", "")))
            except ValueError:
                pass
        for m in _ISO.finditer(text or ""):
            self.dates.add((int(m.group(2)), int(m.group(3))))
        for m in _DATE_TEXT.finditer(text or ""):
            self.dates.add((MONTHS.index(m.group(1)[:3].lower()) + 1, int(m.group(2))))

    def add_trace(self, trace: List[dict]) -> None:
        for t in trace:
            if not t.get("error"):
                self.add(json.dumps(t.get("input") or {}))
                self.add(t.get("result") or "")


def text_problems(where: str, text: str, facts: Facts, move_ids: Set[str]) -> List[str]:
    out = []
    for m in list(_DATE_TEXT.finditer(text or "")) + list(_DATE_DM.finditer(text or "")):
        g = m.groups()
        mon, day = (g[0], g[1]) if not g[0].isdigit() else (g[1], g[0])
        if (MONTHS.index(mon[:3].lower()) + 1, int(day)) not in facts.dates:
            out.append(f'{where}: the date "{m.group(0)}" is not a date from the schedule or a tool result.')
    rest = _ISO.sub(" ", _DATE_TEXT.sub(" ", _DATE_DM.sub(" ", text or "")))
    for ref in _MOVE.findall(rest):
        if ref not in move_ids:
            out.append(f"{where}: move {ref} does not exist.")
    rest = _MOVE.sub(" ", rest)
    for m in _NUM.finditer(rest):
        v = float(m.group(0).replace(",", ""))
        if not any(abs(v - n) <= 0.51 for n in facts.numbers):
            out.append(f'{where}: the number "{m.group(0)}" is not in the schedule facts or a tool result.')
    return out


def facts_prompt(t: Team, g: Grid, alerts: List[dict], moves: List[dict], threshold: float, before_over: float, after_over: float,
                 guard: Optional[GuardLog] = None) -> str:
    people = {p.id: p for p in t.people}
    projects = {p.id: p for p in t.projects}
    lines = [f"TEAM: {t.name}. {len(t.people)} people, {len(t.projects)} projects. Weeks shown: {wk(g.weeks[0])} to {wk(g.weeks[-1])}, {g.weeks[-1].year}.",
             f"Overload limit: {threshold:g}% of each person's capacity. Hours above the limit across the team: {before_over:g} before the rebalance, "
             f"{after_over:g} after.", "", "ALERTS"]
    lines += [f"- {a['text']}" for a in alerts] or ["- none"]
    lines += ["", "PEOPLE (role, weekly hours; utilisation % per week)"]
    for p in t.people:
        row = g.cells[p.id]
        lines.append(f"- {p.name} ({p.role}, {p.weekly_hours:g}h): " + ", ".join(f"{wk(g.weeks[i])} {c.pct:g}%" if c.pct is not None else f"{wk(g.weeks[i])} off"
                                                                              for i, c in enumerate(row)))
    lines += ["", "PROJECTS"]
    for pr in t.projects:
        lines.append(f"- {pr.name} ({pr.client or 'internal'}): priority {pr.priority}" + (", flexible" if pr.flexible else "")
                     + (f", deadline {pr.deadline:%b} {pr.deadline.day}" if pr.deadline else "") + (", tentative" if pr.tentative else ""))
    lines += ["", "MOVES CHOSEN BY THE OPTIMISER (min-cost flow)"]
    for m in moves:
        who, to, pr = people[m["person"]].name, people[m["to"]].name if m["to"] in people else "", projects.get(m["project"])
        what = (f"move {m['hours']:g}h of {pr.name if pr else m['project']} from {who} to {to} in the week of {wk(pdate(m['week']))}" if m["kind"] == "reassign" else
                f"push {m['hours']:g}h of {pr.name if pr else m['project']} for {who} from the week of {wk(pdate(m['week']))} to the week of {wk(pdate(m['to_week']))}"
                if m["kind"] == "delay" else f"{m['hours']:g}h for {who} in the week of {wk(pdate(m['week']))} still need outside help")
        lines.append(f"- {m['id']}: {what}. {m['why']}")
    notes = [a for a in t.allocations if a.note]
    if notes:
        body = "\n".join(f"* {people[a.person].name if a.person in people else a.person} on {projects[a.project].name if a.project in projects else a.project}: {a.note}"
                         for a in notes[:30])
        if guard is not None:
            for a in notes[:30]:
                guard.scan(f"booking {a.id}", a.note)
        lines += ["", "BOOKING NOTES (written by the team)", untrusted(body, "booking notes")]
    return "\n".join(lines)


BRIEF_SYSTEM = """You are a resource manager at a digital agency explaining next weeks' capacity plan to the managing director.
You get the team's utilisation by week, the alerts, and the moves an optimiser already chose to clear overloads (reassign hours to
someone who can do the role, push flexible work to a later week, or outside help for what is left). Write:
- headline: one sentence on the state of the team and what the rebalance fixes.
- summary: three plain sentences.
- moves: for each move id worth discussing (most important first, at most 8): a one-line note for the director and a short, friendly
  draft message to the person giving or taking the work (the user sends it; never promise anything the move does not say).
- risks: up to three lines on what the moves do not fix.
Every number and date must come from the facts. Use people's names as given. Never invent people, projects or moves."""
S = {"type": "string"}
BRIEF_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["headline", "summary", "moves", "risks"],
                "properties": {"headline": S, "summary": S, "risks": {"type": "array", "items": S},
                               "moves": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                    "required": ["move_id", "note", "message"],
                                                                    "properties": {"move_id": S, "note": S, "message": S}}}}}


def brief_problems(raw: dict, moves: List[dict], facts: Facts) -> List[str]:
    ids = {m["id"] for m in moves}
    out = text_problems("headline", raw.get("headline", ""), facts, ids) + text_problems("summary", raw.get("summary", ""), facts, ids)
    for i, r in enumerate(raw.get("risks") or []):
        out += text_problems(f"risk {i + 1}", r, facts, ids)
    for m in raw.get("moves") or []:
        if m.get("move_id") not in ids:
            out.append(f"move_id {m.get('move_id')} is not one of the optimiser's moves.")
            continue
        out += text_problems(f"note on {m['move_id']}", m.get("note", ""), facts, ids)
        out += text_problems(f"message for {m['move_id']}", m.get("message", ""), facts, ids)
    return out


def template_brief(t: Team, alerts: List[dict], moves: List[dict], before_over: float, after_over: float) -> dict:
    people = {p.id: p for p in t.people}
    over = [a for a in alerts if a["kind"] == "overload"]
    head = (f"{len(over)} people are over capacity; the rebalance cuts the hours over the limit from {before_over:g} to {after_over:g}."
            if over else "Nobody is over capacity in the weeks shown.")
    notes = []
    for m in moves[:8]:
        g = people[m["person"]].name
        if m["kind"] == "reassign":
            r = people[m["to"]].name
            notes.append({"move_id": m["id"], "note": m["why"],
                          "message": f"Hi {r.split()[0]}, could you pick up {m['hours']:g} hours from {g.split()[0]} in the week of {wk(pdate(m['week']))}?"})
        elif m["kind"] == "delay":
            notes.append({"move_id": m["id"], "note": m["why"], "message": f"Hi {g.split()[0]}, let's move {m['hours']:g} hours to the week of {wk(pdate(m['to_week']))}."})
        else:
            notes.append({"move_id": m["id"], "note": m["why"], "message": ""})
    return {"headline": head, "summary": "; ".join(a["text"] for a in over[:3]), "moves": notes, "risks": [], "template": True}


# ----------------------------------------------------------------------------- ask


ASK_SYSTEM = """You answer a project lead's questions about the team's capacity. The facts follow. Use the tools to check a person's
weeks or to find who has room. Answer in two to five plain sentences. Every number and date must come from the facts or a tool result."""
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "people"],
              "properties": {"answer": S, "people": {"type": "array", "items": S}}}


def person_schedule(t: Team, g: Grid, name: str) -> dict:
    p = t.find_person(name)
    if p is None:
        raise ValueError(f"No one called {name}. People: " + ", ".join(x.name for x in t.people))
    projects = {x.id: x.name for x in t.projects}
    return {"name": p.name, "role": p.role, "skills": p.skills, "weeks": [
        {"week": g.weeks[i].isoformat(), "capacity_h": c.capacity, "booked_h": c.booked, "pct": c.pct, "off": c.off_reasons,
         "projects": {projects.get(k, k): v for k, v in c.by_project.items()}} for i, c in enumerate(g.cells[p.id])]}


def find_spare(t: Team, g: Grid, role: str, week: str, threshold: float) -> dict:
    d = pdate(week)
    idx = 0
    if d:
        idx = max([i for i, w in enumerate(g.weeks) if w <= d] or [0])
    out = []
    for p in t.people:
        if role and not can_cover(p, role) and role.lower() not in p.role.lower():
            continue
        c = g.cells[p.id][idx]
        spare = round(c.capacity * threshold / 100 - c.booked, 1)
        if spare > 0:
            out.append({"name": p.name, "role": p.role, "spare_h": spare, "pct": c.pct})
    return {"week": g.weeks[idx].isoformat(), "role": role or "any", "people": sorted(out, key=lambda x: -x["spare_h"])}


def tools_for(t: Team, g: Grid, threshold: float) -> List[Tool]:
    return [Tool("person_schedule", "One person's capacity, bookings by project and time off for every week shown.",
                 {"name": {"type": "string"}}, lambda name: person_schedule(t, g, name)),
            Tool("find_spare", "People with spare hours under the limit in a week, optionally only those who can do a role (empty for any).",
                 {"role": {"type": "string"}, "week": {"type": "string", "description": "YYYY-MM-DD, any day in the week"}},
                 lambda role, week: find_spare(t, g, role, week, threshold))]


def ask_problems(raw: dict, t: Team, facts: Facts, move_ids: Optional[Set[str]] = None) -> List[str]:
    out = text_problems("answer", raw.get("answer", ""), facts, move_ids or set())
    names = {p.name for p in t.people}
    out += [f"{n} is not on the team." for n in raw.get("people") or [] if n not in names]
    return out


_ROLE_WORDS = {"design": "Design", "designer": "Design", "dev": "Development", "developer": "Development", "development": "Development",
               "qa": "QA", "test": "QA", "tester": "QA", "testing": "QA", "delivery": "Delivery", "pm": "Delivery", "content": "Content"}


def _week_in(text: str, g: Grid) -> int:
    for m in _DATE_TEXT.finditer(text or ""):
        mon, day = MONTHS.index(m.group(1)[:3].lower()) + 1, int(m.group(2))
        for i, w in enumerate(g.weeks):
            for k in range(7):
                d = date.fromordinal(w.toordinal() + k)
                if d.month == mon and d.day == day:
                    return i
    if re.search(r"next week", text or "", re.I):
        return min(1, len(g.weeks) - 1)
    return 0


def rule_answer(t: Team, g: Grid, alerts: List[dict], question: str, threshold: float) -> dict:
    q = (question or "").lower()
    if re.search(r"over|too much|burn|overload|stretched", q):
        over = [a for a in alerts if a["kind"] == "overload"]
        names = [t.person(a["person"]).name for a in over]
        return {"answer": (" ".join(a["text"] for a in over[:5]) if over else "Nobody is over capacity in the weeks shown."), "people": names, "mode": "rules"}
    if re.search(r"free|spare|room|capacity|available|who can|bench", q):
        role = next((v for k, v in _ROLE_WORDS.items() if re.search(rf"\b{k}\b", q)), "")
        i = _week_in(question, g)
        res = find_spare(t, g, role, g.weeks[i].isoformat(), threshold)
        top = res["people"][:5]
        if not top:
            return {"answer": f"Nobody{' in ' + role if role else ''} has spare hours in the week of {wk(g.weeks[i])}.", "people": [], "mode": "rules"}
        return {"answer": f"In the week of {wk(g.weeks[i])}, most room{' for ' + role.lower() + ' work' if role else ''}: "
                          + "; ".join(f"{x['name']} ({x['role']}) {x['spare_h']:g}h spare" for x in top) + ".",
                "people": [x["name"] for x in top], "mode": "rules"}
    for p in t.people:
        if p.name.lower().split()[0] in q.split() or p.name.lower() in q:
            row = g.cells[p.id]
            hot = [f"{wk(g.weeks[i])} {c.pct:g}%" for i, c in enumerate(row) if c.pct is not None][:6]
            return {"answer": f"{p.name} ({p.role}, {p.weekly_hours:g}h a week): " + ", ".join(hot) + ".", "people": [p.name], "mode": "rules"}
    return {"answer": "Ask who is overloaded, who has room (for a role, in a week), or how busy someone is, e.g. \"who has design capacity the week of Dec 7?\"",
            "people": [], "mode": "rules"}


class Analyst:
    def __init__(self, engine: Engine):
        self.engine = engine

    def brief(self, prompt: str, moves: List[dict]) -> dict:
        facts = Facts(prompt)
        return self.engine.ask("capacity brief", system_blocks(BRIEF_SYSTEM), prompt, BRIEF_SCHEMA, effort="medium",
                               validate=lambda r: brief_problems(r, moves, facts))

    def ask(self, t: Team, g: Grid, prompt: str, question: str, threshold: float) -> Tuple[dict, List[dict], Facts]:
        raw, trace = self.engine.agent("ask", system_blocks(ASK_SYSTEM, shared=prompt), "Question:\n" + untrusted(question, "question"),
                                       tools_for(t, g, threshold), ASK_SCHEMA, effort="medium", max_turns=5)
        facts = Facts(prompt)
        facts.add_trace(trace)
        return raw, trace, facts
