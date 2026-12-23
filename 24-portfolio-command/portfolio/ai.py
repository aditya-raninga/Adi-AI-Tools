"""Claude explains the portfolio calls; code makes them.

- Brief: headline, summary, a note per project call worth discussing, scenario advice and risks, from the computed scores,
  decisions, sensitivity, queue and scenario totals.
- Ask: an agent loop with two read-only tools (get_project, try_choice, which re-totals a scenario with one change).

Checks on every answer, live or saved: project ids must exist; every number, percentage, money amount and date must appear
in the facts or a tool result; quotes from sponsor notes must be word for word. One repair round, then the computed version.
Without a key, code answers the common questions (what to kill, why a project got its call, what funding one would do).
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from . import calc
from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATE_TEXT = re.compile(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_NUM = re.compile(r"(?<![A-Za-z\d.\-])\d[\d,]*(?:\.\d+)?(?:\s?[kKmM]\b)?")
_PID = re.compile(r"\bP\d{2,3}\b")


def _val(tok: str) -> float:
    t = tok.replace(",", "").strip()
    mult = 1.0
    if t[-1:] in "kK":
        mult, t = 1e3, t[:-1].strip()
    elif t[-1:] in "mM":
        mult, t = 1e6, t[:-1].strip()
    return float(t) * mult


class Facts:
    def __init__(self, text: str):
        self.numbers: Set[float] = set()
        self.dates: Set[Tuple[int, int]] = set()
        self.add(text)

    def add(self, text: str) -> None:
        for m in _NUM.finditer((text or "").replace("-", " ")):
            try:
                self.numbers.add(_val(m.group(0)))
            except ValueError:
                pass
        for m in _ISO.finditer(text or ""):
            self.dates.add((int(m.group(2)), int(m.group(3))))
        for m in _DATE_TEXT.finditer(text or ""):
            self.dates.add((MONTHS.index(m.group(1)[:3].lower()) + 1, int(m.group(2))))

    def ok_number(self, v: float) -> bool:
        return any(abs(v - n) <= max(0.51, 0.006 * abs(n)) for n in self.numbers)


def text_problems(where: str, text: str, facts: Facts, ids: Set[str]) -> List[str]:
    out = []
    for m in _DATE_TEXT.finditer(text or ""):
        if (MONTHS.index(m.group(1)[:3].lower()) + 1, int(m.group(2))) not in facts.dates:
            out.append(f'{where}: the date "{m.group(0)}" is not in the facts.')
    rest = _ISO.sub(" ", _DATE_TEXT.sub(" ", text or ""))
    for ref in _PID.findall(rest):
        if ref not in ids:
            out.append(f"{where}: project {ref} does not exist.")
    rest = _PID.sub(" ", rest)
    for m in _NUM.finditer(rest):
        try:
            v = _val(m.group(0))
        except ValueError:
            continue
        if not facts.ok_number(v):
            out.append(f'{where}: the number "{m.group(0).strip()}" is not in the facts or a tool result.')
    return out


def money(v: Optional[float], sym: str = "$") -> str:
    return "-" if v is None else f"{sym}{v:,.0f}"


def facts_prompt(pf: calc.Portfolio, assessed: List[calc.Assessed], flips: List[dict], q: dict, scen: Dict[str, dict], sym: str,
                 guard: Optional[GuardLog] = None) -> str:
    lines = [f"PORTFOLIO: {pf.name}. Capacity for project work: {pf.capacity_fte:g} people.", "", "GOALS"]
    lines += [f"- {g.name} (weight {g.weight} of 5{'' if g.current else ', retired'})" for g in pf.goals]
    lines += ["", "ACTIVE PROJECTS (computed call, score, fit, odds, value for money)"]
    notes = []
    for a in sorted(assessed, key=lambda x: x.rank):
        p = a.p
        lines.append(f"- {p.id} {p.name} ({p.client or 'internal'}): call {a.decision.upper()}, score {a.score:g}, rank {a.rank}; fit {a.fit or 'unknown'} "
                     f"({a.fit_why}); odds {a.odds:.0%} ({a.odds_why}); {money(p.remaining, sym)} left to spend for {money(a.risk_value, sym)} risk-adjusted value"
                     + (f" ({a.ratio:g} to 1)" if a.ratio is not None else "") + f"; {p.fte:g} people; spent {money(p.spent, sym)}. Reasons: " + " ".join(a.reasons))
        if p.note:
            notes.append(f"* {p.id}: {p.note}")
    lines += ["", "QUEUE OF PROPOSED PROJECTS (ranked by CD3 = cost of delay per week / weeks to deliver)"]
    for r in q["rows"]:
        p = pf.project(r["id"])
        weeks = f"{p.weeks:g}" if p.weeks is not None else "unknown"
        lines.append(f"- {p.id} {p.name}: CD3 {r['cd3']:g}, cost of delay {money(r['cod_month'], sym)} a month, {weeks} weeks, {p.fte:g} people, "
                     f"budget {money(p.remaining, sym)}; {'funded' if r['funded'] else 'waits'} in the recommended plan.")
        if p.note:
            notes.append(f"* {p.id}: {p.note}")
    lines.append(f"Value lost while waiting over 52 weeks: {money(q['waiting_cost_submitted'], sym)} in submission order, {money(q['waiting_cost_cd3'], sym)} in CD3 order.")
    lines += ["", "SCENARIOS"]
    for name, s in scen.items():
        utilisation = f"{s['utilisation']:g}%" if s['utilisation'] is not None else "capacity not set"
        lines.append(f"- {name}: {s['fte']:g} people of {s['capacity']:g} ({utilisation}), budget {money(s['budget'], sym)}, risk-adjusted value "
                     f"{money(s['value'], sym)}, frees {s['freed_fte']:g} people and {money(s['budget_saved'], sym)}, waiting cost {money(s['waiting_cost_month'], sym)} a month.")
    lines += ["", "SENSITIVITY (calls that flip if one hand-set constant moves 20%)"]
    lines += [f"- {f['project']} {f['decision']} -> {f['flips_to']} if {f['knob']} moves {f['change']} ({f['from_value']:g} to {f['to_value']:g})" for f in flips[:20]] or ["- none"]
    if notes:
        body = "\n".join(notes)
        if guard is not None:
            for n in notes:
                guard.scan("sponsor note " + n[2:6].strip(":"), n)
        lines += ["", "SPONSOR NOTES (third-party text)", untrusted(body, "sponsor notes")]
    return "\n".join(lines)


S = {"type": "string"}
BRIEF_SYSTEM = """You are a portfolio director writing the decision brief for the partners of a digital agency.
Code has already scored every project, made the continue / fix / pause / kill call with reasons, ranked the proposed projects by cost of
delay (CD3), and totalled the scenarios. Write:
- headline: one sentence with the decision that matters most and the capacity or money it frees.
- summary: three or four plain sentences.
- calls: for up to eight projects worth discussing, the project id and one line on why the call is right or what would change it
  (use the sensitivity list honestly), with an optional exact quote from its sponsor note (empty if none).
- scenario_advice: two sentences comparing the scenarios.
- risks: up to three lines.
Every number, amount and date must come from the facts. Never change a call; explain it."""
BRIEF_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["headline", "summary", "calls", "scenario_advice", "risks"],
                "properties": {"headline": S, "summary": S, "scenario_advice": S, "risks": {"type": "array", "items": S},
                               "calls": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["project_id", "note", "quote"],
                                                                    "properties": {"project_id": S, "note": S, "quote": S}}}}}


def _n(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("’", "'")).strip().lower().strip(" .\"'")


def brief_problems(raw: dict, pf: calc.Portfolio, facts: Facts) -> List[str]:
    ids = {p.id for p in pf.projects}
    out = []
    for k in ("headline", "summary", "scenario_advice"):
        out += text_problems(k, raw.get(k, ""), facts, ids)
    for i, r in enumerate(raw.get("risks") or []):
        out += text_problems(f"risk {i + 1}", r, facts, ids)
    for c in raw.get("calls") or []:
        p = pf.project(c.get("project_id", ""))
        if p is None:
            out.append(f"project_id {c.get('project_id')} is not in the portfolio.")
            continue
        out += text_problems(f"call {p.id}", c.get("note", ""), facts, ids)
        q = c.get("quote") or ""
        if q and (len(_n(q)) < 4 or _n(q) not in _n(p.note)):
            out.append(f'call {p.id}: quote "{q[:80]}" is not word for word in its sponsor note.')
    return out


def template_brief(pf: calc.Portfolio, assessed: List[calc.Assessed], scen: Dict[str, dict], sym: str) -> dict:
    if not pf.projects:
        return {"headline": "Import a portfolio to review your projects.", "summary": "Start with the CSV template or a portfolio JSON file.",
                "calls": [], "scenario_advice": "", "risks": [], "template": True}
    kills = [a for a in assessed if a.decision == "kill"]
    pauses = [a for a in assessed if a.decision == "pause"]
    rec = scen.get("Recommended") or {}
    head = (f"Kill {len(kills)} and pause {len(pauses)} projects to free {rec.get('freed_fte', 0):g} people and {money(rec.get('budget_saved'), sym)} of budget not yet spent."
            if kills or pauses else "Every active project earns its place on these numbers.")
    calls = [{"project_id": a.p.id, "note": a.reasons[0], "quote": ""} for a in sorted(assessed, key=lambda x: DECISION_ORDER.index(x.decision))[:8]]
    return {"headline": head, "summary": " ".join(a.reasons[0] for a in kills[:2]), "calls": calls, "scenario_advice": "", "risks": [], "template": True}


DECISION_ORDER = ["kill", "pause", "fix", "review", "continue"]

ASK_SYSTEM = """You answer a portfolio director's questions. The computed portfolio facts follow. Use get_project to read one project and
try_choice to see how a scenario's totals change if one project is funded, continued, fixed, paused or killed. Answer in two to five plain
sentences and list the project ids you relied on. Every number and amount must come from the facts or a tool result."""
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "project_ids"],
              "properties": {"answer": S, "project_ids": {"type": "array", "items": S}}}


def ask_problems(raw: dict, pf: calc.Portfolio, facts: Facts) -> List[str]:
    ids = {p.id for p in pf.projects}
    return text_problems("answer", raw.get("answer", ""), facts, ids) + [f"{x} is not in the portfolio." for x in raw.get("project_ids") or [] if x not in ids]


def find_project(pf: calc.Portfolio, text: str) -> Optional[calc.Project]:
    m = _PID.search(text or "")
    if m and pf.project(m.group(0)):
        return pf.project(m.group(0))
    words = set(re.findall(r"[a-z]{4,}", (text or "").lower())) - {"what", "kill", "fund", "pause", "should", "would", "project", "about", "why", "with", "this"}
    best, score = None, 0
    for p in pf.projects:
        hit = len(words & set(re.findall(r"[a-z]{4,}", f"{p.name} {p.client}".lower())))
        if hit > score:
            best, score = p, hit
    return best
