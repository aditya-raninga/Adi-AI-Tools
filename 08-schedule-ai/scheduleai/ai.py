"""Claude explains the schedule, and answers questions about it. Code does every date and number.

- Schedule brief (agent loop): Claude reads the computed plan (critical path, float, Monte Carlo P50/P85, milestone odds,
  the recovery options code already priced) and may call read-only tools: get_task, and what_if, which re-runs this
  tool's own CPM + seeded Monte Carlo with one change. It then writes a headline, summary, the critical-path story,
  risks (with exact quotes from task notes) and which priced option to take.
- Ask: the same tools answer free questions ("what if design takes two more weeks?").

Checks on every answer, live or saved: task ids and option ids must exist; quotes must be word for word in that task's
notes; every number, percentage and date must appear in the facts given or in a tool result. A failing answer goes back
to Claude once with the reasons; if it still fails, the plain computed summary is shown instead.

Without a key, the same questions are answered by code (critical path, finish dates, float, "what if X takes N days").
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from . import cpm
from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATE_TEXT = re.compile(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_DATE_TEXT_DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(MONTHS) + r")[a-z]*\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_NUM = re.compile(r"(?<![A-Za-z\d.\-])\d[\d,]*(?:\.\d+)?")
_TASK_REF = re.compile(r"\b(?:T\d+|[A-Z][A-Z0-9]{1,9}-\d+)\b")


def fmt(d: Optional[date]) -> str:
    return f"{d:%a} {d:%b} {d.day}, {d.year}" if d else "-"


def pct(v: Optional[float]) -> str:
    return "-" if v is None else f"{v * 100:.0f}%"


# ----------------------------------------------------------------------------- facts


class Facts:
    """Every number and date Claude may state: the facts prompt plus every tool result."""

    def __init__(self, text: str, year: int):
        self.year = year
        self.numbers: Set[float] = set()
        self.dates: Set[Tuple[int, int]] = set()
        self.add(text)

    def add(self, text: str) -> None:
        for m in _NUM.finditer((text or "").replace("-", " ")):  # tool results carry signed numbers ("-6.5")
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


def text_problems(where: str, text: str, facts: Facts, task_ids: Set[str]) -> List[str]:
    out = []
    clean = text or ""
    for m in list(_DATE_TEXT.finditer(clean)) + list(_DATE_TEXT_DM.finditer(clean)):
        g = m.groups()
        mon, day = (g[0], g[1]) if not g[0].isdigit() else (g[1], g[0])
        key = (MONTHS.index(mon[:3].lower()) + 1, int(day))
        if key not in facts.dates:
            out.append(f'{where}: the date "{m.group(0)}" is not a date from the schedule or a tool result.')
    for m in _ISO.finditer(clean):
        if (int(m.group(2)), int(m.group(3))) not in facts.dates:
            out.append(f'{where}: the date {m.group(0)} is not a date from the schedule or a tool result.')
    stripped = _ISO.sub(" ", _DATE_TEXT.sub(" ", _DATE_TEXT_DM.sub(" ", clean)))
    for ref in _TASK_REF.findall(stripped):
        if ref not in task_ids:
            out.append(f"{where}: task {ref} is not in this plan.")
    stripped = _TASK_REF.sub(" ", stripped)
    for m in _NUM.finditer(stripped):
        v = float(m.group(0).replace(",", ""))
        if not any(abs(v - n) <= 0.051 for n in facts.numbers):
            out.append(f'{where}: the number "{m.group(0)}" is not in the schedule facts or a tool result.')
    return out


# ----------------------------------------------------------------------------- context given to Claude


def facts_prompt(p: cpm.Project, s: cpm.Schedule, fc: cpm.Forecast, sugg: List[dict], guard: Optional[GuardLog] = None) -> str:
    lines = [f"PLAN: {p.name}" + (f" for {p.client}" if p.client else ""),
             f"Start {fmt(p.start)}. Status date {fmt(p.status_date)}. Working days Monday to Friday.",
             f"Deterministic finish (critical path method): {fmt(s.finish_date)}, {s.finish:g} working days from the start.",
             f"Monte Carlo ({fc.n} runs, PERT three-point estimates): P50 {fmt(fc.finish_p50)}, P85 {fmt(fc.finish_p85)}, P95 {fmt(fc.finish_p95)}.",
             "", "MILESTONES"]
    for tid, m in fc.milestones.items():
        t = p.task(tid)
        r = s.rows[tid]
        lines.append(f"- {tid} {t.name}: planned {fmt(r.finish)}; P50 {fmt(m['p50'])}; P85 {fmt(m['p85'])}"
                     + (f"; target {fmt(t.target)}; odds of hitting it {pct(m['odds'])}" if t.target else "")
                     + (f"; baseline {fmt(t.baseline_finish)}" if t.baseline_finish else ""))
    lines += ["", "CRITICAL PATH (zero float, in order)"]
    for tid in s.critical_path:
        t = p.task(tid)
        r = s.rows[tid]
        lines.append(f"- {tid} {t.name} ({t.phase}): {t.duration:g} days (range {t.low:g} to {t.high:g}), {fmt(r.start)} to {fmt(r.finish)}, "
                     f"owner {t.owner or '-'}, critical in {pct(fc.criticality.get(tid))} of runs")
    near = sorted([t for t in p.tasks if not t.done and not s.rows[t.id].critical and s.rows[t.id].tf <= 5 and not t.milestone],
                  key=lambda t: s.rows[t.id].tf)[:8]
    if near:
        lines += ["", "NEAR-CRITICAL (5 days of float or less)"]
        for t in near:
            lines.append(f"- {t.id} {t.name}: {s.rows[t.id].tf:g} days of float, critical in {pct(fc.criticality.get(t.id))} of runs")
    risky = sorted([t for t in p.tasks if not t.done and fc.criticality.get(t.id, 0) >= 0.2 and t.high - t.duration >= 3],
                   key=lambda t: -(t.high - t.duration))[:6]
    if risky:
        lines += ["", "WIDEST ESTIMATES ON LIKELY-CRITICAL WORK"]
        for t in risky:
            lines.append(f"- {t.id} {t.name}: most likely {t.duration:g} days, pessimistic {t.high:g} days")
    noted = [t for t in p.tasks if t.notes and not t.done]
    if noted:
        body = "\n".join(f"* {t.id}: {t.notes}" for t in noted[:20])
        if guard is not None:
            for t in noted[:20]:
                guard.scan(f"{p.name}, task {t.id}", t.notes)
        lines += ["", "TASK NOTES (written by the team and the client)", untrusted(body, f"task notes for {p.name}")]
    if sugg:
        lines += ["", "RECOVERY OPTIONS ALREADY PRICED BY CODE"]
        for c in sugg:
            lines.append(f"- {c['id']}: {c['title']}. Saves {c['days_saved']:g} working days; new planned finish {fmt(cpm.parse_date(c['new_finish']))}; "
                         f"new P85 {fmt(cpm.parse_date(c['p85']))}.")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- tools


def tools_for(p: cpm.Project, n: int) -> List[Tool]:
    def get_task(task_id: str) -> dict:
        t = p.task(task_id)
        if t is None:
            raise ValueError(f"No task {task_id}. Ids look like {p.tasks[0].id if p.tasks else 'T1'}.")
        s = cpm.compute(p)
        r = s.rows[t.id]
        succ = [x.id for x in p.tasks if any(l.pred == t.id for l in x.preds)]
        return {"id": t.id, "name": t.name, "phase": t.phase, "owner": t.owner, "duration": t.duration, "optimistic": t.low,
                "pessimistic": t.high, "start": r.start.isoformat(), "finish": r.finish.isoformat(), "total_float": r.tf,
                "critical": r.critical, "predecessors": [l.to_dict() for l in t.preds], "successors": succ, "done_pct": t.done_pct,
                "notes": untrusted(t.notes, f"notes on {t.id}") if t.notes else ""}

    def what_if(task_id: str, new_duration_days: float, remove_predecessor: str) -> dict:
        edits = []
        if new_duration_days >= 0:
            edits.append({"op": "duration", "task": task_id, "value": new_duration_days})
        if remove_predecessor:
            edits.append({"op": "remove_link", "task": task_id, "pred": remove_predecessor})
        if not edits:
            raise ValueError("Give a new duration (0 or more) or a predecessor to remove.")
        return run_what_if(p, edits, n)

    return [
        Tool("get_task", "Look up one task: estimates, scheduled dates, float, links and notes.", {"task_id": {"type": "string"}}, get_task),
        Tool("what_if", "Re-run the critical path and the seeded Monte Carlo with one change: a new most-likely duration for a task "
             "(use -1 to keep it) and/or removing one of its predecessor links (empty string for none). Returns the new planned finish, "
             "P50 and P85 and the working days gained or lost.",
             {"task_id": {"type": "string"}, "new_duration_days": {"type": "number"}, "remove_predecessor": {"type": "string"}}, what_if),
    ]


def run_what_if(p: cpm.Project, edits: List[dict], n: int) -> dict:
    base = cpm.compute(p)
    q = cpm.apply_edits(p, edits)
    s2 = cpm.compute(q)
    f2 = cpm.monte_carlo(q, n)
    return {"change": "; ".join(cpm.describe_edit(p, e) for e in edits), "planned_finish": s2.finish_date.isoformat(),
            "planned_finish_before": base.finish_date.isoformat(), "working_days_gained": round(base.finish - s2.finish, 1),
            "p50": f2.finish_p50.isoformat(), "p85": f2.finish_p85.isoformat(), "critical_path": s2.critical_path}


# ----------------------------------------------------------------------------- the brief

BRIEF_SYSTEM = """You are a senior programme scheduler briefing a delivery director on one project plan.
You are given the computed schedule: critical path, float, Monte Carlo P50/P85 dates, milestone odds, and recovery options that
code has already priced. Write:
- headline: one sentence a director will remember. Lead with the honest date (P85) versus any target.
- summary: three or four plain sentences: when it will really finish, why, and what drives the risk.
- critical_path: two or three sentences walking the chain of work that sets the date, naming task ids.
- risks: up to four, each with the task id, why it matters, and an optional exact quote from that task's notes (empty if none).
- recommendations: one to three of the priced recovery option ids, best first, each with why.
- talking_points: two or three short lines for the next client call.
Every number and date you state must come from the facts or a tool result. Do not invent tasks, dates, people or quotes."""

S = {"type": "string"}
BRIEF_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "summary", "critical_path", "risks", "recommendations", "talking_points"],
    "properties": {
        "headline": S, "summary": S, "critical_path": S,
        "risks": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["task_id", "why", "quote"],
                                             "properties": {"task_id": S, "why": S, "quote": S}}},
        "recommendations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["option_id", "why"],
                                                       "properties": {"option_id": S, "why": S}}},
        "talking_points": {"type": "array", "items": S},
    },
}
AGENT_NOTE = "\n\nUse get_task and what_if to check anything you are unsure of before writing. Any number from a what_if result may be stated."


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("’", "'")).strip().lower().strip(" .\"'")


def brief_problems(raw: dict, p: cpm.Project, sugg: List[dict], facts: Facts) -> List[str]:
    ids = {t.id for t in p.tasks}
    out: List[str] = []
    for k in ("headline", "summary", "critical_path"):
        out += text_problems(k, raw.get(k, ""), facts, ids)
    for i, tp in enumerate(raw.get("talking_points") or []):
        out += text_problems(f"talking point {i + 1}", tp, facts, ids)
    for r in raw.get("risks") or []:
        t = p.task(r.get("task_id", ""))
        if t is None:
            out.append(f"risk task_id {r.get('task_id')} is not in this plan.")
            continue
        out += text_problems(f"risk {t.id}", r.get("why", ""), facts, ids)
        q = r.get("quote") or ""
        if q and (len(_norm(q)) < 4 or _norm(q) not in _norm(t.notes)):
            out.append(f'risk {t.id}: quote "{q[:80]}" is not word for word in that task\'s notes.')
    opts = {c["id"] for c in sugg}
    for r in raw.get("recommendations") or []:
        if r.get("option_id") not in opts:
            out.append(f"recommendation {r.get('option_id')} is not one of the priced options ({', '.join(sorted(opts)) or 'none'}).")
        out += text_problems(f"recommendation {r.get('option_id')}", r.get("why", ""), facts, ids)
    return out


def template_brief(p: cpm.Project, s: cpm.Schedule, fc: cpm.Forecast, sugg: List[dict]) -> dict:
    golive = next((t for t in reversed(p.tasks) if t.milestone and t.target), None)
    if golive:
        m = fc.milestones[golive.id]
        head = (f"{golive.name}: target {fmt(golive.target)}, P85 {fmt(m['p85'])} ({pct(m['odds'])} likely on time).")
    else:
        head = f"Planned finish {fmt(s.finish_date)}; P85 {fmt(fc.finish_p85)}."
    chain = ", ".join(s.critical_path[:8]) + (" ..." if len(s.critical_path) > 8 else "")
    summary = (f"The critical path method puts the finish at {fmt(s.finish_date)}. Across {fc.n} simulated futures the P50 is "
               f"{fmt(fc.finish_p50)} and the P85 is {fmt(fc.finish_p85)}. {len(s.critical_path)} tasks have zero float.")
    risks = [{"task_id": t, "why": f"Critical in {pct(fc.criticality.get(t))} of runs.", "quote": ""}
             for t in sorted(fc.criticality, key=lambda x: -fc.criticality[x]) if not p.task(t).milestone and not p.task(t).done][:3]
    return {"headline": head, "summary": summary, "critical_path": f"The chain that sets the date: {chain}.", "risks": risks,
            "recommendations": [{"option_id": c["id"], "why": f"Saves {c['days_saved']:g} working days."} for c in sugg[:2]],
            "talking_points": [], "template": True}


class Analyst:
    def __init__(self, engine: Engine, simulations: int):
        self.engine = engine
        self.n = simulations

    def brief(self, p: cpm.Project, prompt: str, sugg: List[dict]) -> Tuple[dict, List[dict], Facts]:
        system = system_blocks(BRIEF_SYSTEM + AGENT_NOTE)
        raw, trace = self.engine.agent("schedule brief", system, prompt, tools_for(p, max(400, self.n // 4)), BRIEF_SCHEMA, effort="high", max_turns=6)
        facts = Facts(prompt, p.start.year)
        facts.add_trace(trace)
        found = brief_problems(raw, p, sugg, facts)
        if found:
            calls = "\n".join(f"- {t['tool']}({json.dumps(t['input'])}) -> {t['result']}" for t in trace if not t.get("error"))
            repair = (prompt + ("\n\nTOOL RESULTS YOU OBTAINED\n" + calls if calls else "") + "\n\nYour earlier answer was:\n"
                      + json.dumps(raw, ensure_ascii=False) + "\n\nIt failed these automatic checks:\n" + "\n".join(f"- {x}" for x in found)
                      + "\n\nReturn the complete answer again, using only numbers and dates given above.")
            raw = self.engine.ask("schedule brief (repair)", system_blocks(BRIEF_SYSTEM), repair, BRIEF_SCHEMA, effort="high",
                                  validate=lambda x: brief_problems(x, p, sugg, facts))
        return raw, trace, facts

    def ask(self, p: cpm.Project, prompt: str, question: str) -> Tuple[dict, List[dict], Facts]:
        system = system_blocks(ASK_SYSTEM, shared=prompt)
        user = "Question from the project lead:\n" + untrusted(question, "question")
        raw, trace = self.engine.agent("ask", system, user, tools_for(p, max(400, self.n // 4)), ASK_SCHEMA, effort="medium", max_turns=6)
        facts = Facts(prompt, p.start.year)
        facts.add_trace(trace)
        return raw, trace, facts


# ----------------------------------------------------------------------------- ask

ASK_SYSTEM = """You answer a project lead's questions about one schedule. The computed schedule follows. Use the tools to look up tasks and to
test what-ifs (they re-run the critical path and Monte Carlo). Answer in two to five plain sentences. List the task ids you relied on.
Every number and date must come from the schedule or a tool result."""
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "task_ids"],
              "properties": {"answer": S, "task_ids": {"type": "array", "items": S}}}


def ask_problems(raw: dict, p: cpm.Project, facts: Facts) -> List[str]:
    ids = {t.id for t in p.tasks}
    out = text_problems("answer", raw.get("answer", ""), facts, ids)
    out += [f"task id {x} is not in this plan." for x in raw.get("task_ids") or [] if x not in ids]
    return out


_UNIT = {"day": 1, "days": 1, "week": 5, "weeks": 5, "wk": 5, "wks": 5}


def find_task(p: cpm.Project, text: str) -> Optional[cpm.Task]:
    m = _TASK_REF.search(text or "")
    if m and p.task(m.group(0)):
        return p.task(m.group(0))
    words = set(re.findall(r"[a-z]{3,}", (text or "").lower())) - {"what", "when", "will", "does", "slip", "takes", "take", "longer", "finish",
                                                                    "happens", "would", "weeks", "days", "more", "extra", "about", "with",
                                                                    "that", "this", "late", "early", "there", "much", "float", "slack",
                                                                    "the", "and", "for", "how", "has", "have", "our", "its", "are", "get"}
    best, score = None, -1e9
    for t in p.tasks:
        tw = set(re.findall(r"[a-z]{3,}", t.name.lower()))
        hit = len(words & tw)
        sc = hit - 0.1 * len(tw) - (0.5 if t.done else 0)
        if hit and sc > score:
            best, score = t, sc
    return best


def rule_answer(p: cpm.Project, s: cpm.Schedule, fc: cpm.Forecast, question: str, n: int) -> dict:
    """Answers the common questions in code, so Ask works without a key."""
    q = (question or "").lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(days?|weeks?|wks?)", q)
    t = find_task(p, question)
    if m and t and re.search(r"what if|slip|late|longer|extra|more|delay|takes?|shorter|faster|less|save", q):
        n_days = float(m.group(1)) * _UNIT.get(m.group(2), 1)
        shorter = bool(re.search(r"shorter|faster|less|save|cut|reduce|earlier", q))
        new = max(0.0, t.duration - n_days) if shorter else t.duration + n_days
        if t.milestone:
            return {"answer": f"{t.id} {t.name} is a milestone and has no duration; try one of the tasks before it.", "task_ids": [t.id], "mode": "rules"}
        r = run_what_if(p, [{"op": "duration", "task": t.id, "value": new}], max(400, n // 4))
        gained = r["working_days_gained"]
        effect = ("does not move the finish: the task has enough float" if abs(gained) < 0.05
                  else f"moves the planned finish {'in' if gained > 0 else 'out'} by {abs(gained):g} working days to {fmt(cpm.parse_date(r['planned_finish']))}")
        return {"answer": f"If {t.id} {t.name} takes {new:g} days instead of {t.duration:g}, it {effect}. "
                          f"The P85 becomes {fmt(cpm.parse_date(r['p85']))} (it is {fmt(fc.finish_p85)} today).",
                "task_ids": [t.id], "mode": "rules", "what_if": [{"op": "duration", "task": t.id, "value": new}]}
    if re.search(r"critical|driv|sets the date|bottleneck", q):
        chain = [f"{x} {p.task(x).name}" for x in s.critical_path]
        return {"answer": f"{len(chain)} tasks set the date (zero float): " + "; ".join(chain[:10]) + (" ..." if len(chain) > 10 else "") + ".",
                "task_ids": s.critical_path[:10], "mode": "rules"}
    if t and re.search(r"float|slack|buffer|room", q):
        r = s.rows[t.id]
        return {"answer": f"{t.id} {t.name} has {r.tf:g} working days of total float and {r.ff:g} of free float"
                          + (" (it is on the critical path)." if r.critical else "."), "task_ids": [t.id], "mode": "rules"}
    if t and re.search(r"when|finish|start|date|due", q):
        r = s.rows[t.id]
        extra = ""
        if t.id in fc.milestones:
            mm = fc.milestones[t.id]
            extra = f" Monte Carlo: P50 {fmt(mm['p50'])}, P85 {fmt(mm['p85'])}" + (f", {pct(mm['odds'])} likely by the target {fmt(t.target)}." if t.target else ".")
        return {"answer": f"{t.id} {t.name} is planned {fmt(r.start)} to {fmt(r.finish)}.{extra}", "task_ids": [t.id], "mode": "rules"}
    if re.search(r"risk|worr|watch|odds|chance|likely|on time|late", q):
        top = sorted([x for x in p.tasks if not x.done and not x.milestone], key=lambda x: -fc.criticality.get(x.id, 0))[:3]
        ms = [f"{x.id} {x.name}: {pct(fc.milestones[x.id]['odds'])} likely by {fmt(x.target)}" for x in p.tasks if x.id in fc.milestones and x.target]
        return {"answer": ("Milestone odds: " + "; ".join(ms) + ". " if ms else "") + "The tasks most often on the critical path: "
                          + "; ".join(f"{x.id} {x.name} ({pct(fc.criticality.get(x.id))})" for x in top) + ".",
                "task_ids": [x.id for x in top], "mode": "rules"}
    return {"answer": f"Planned finish {fmt(s.finish_date)}; P50 {fmt(fc.finish_p50)}, P85 {fmt(fc.finish_p85)}. Ask about a task by name or id, "
                      "the critical path, the risks, or a what-if such as \"what if visual design takes 2 weeks longer\".",
            "task_ids": [], "mode": "rules"}
