"""Plain-English brief -> work breakdown structure (phases, tasks, three-point estimates, dependencies).

Two ways, same output shape:
- Claude (live): reads the brief and proposes the WBS as structured JSON. Code then checks it: unique ids, every
  dependency points at a real task, no loops, optimistic <= most likely <= pessimistic, milestones have no duration,
  every task's "basis" is copied word for word from the brief, and the target date is one the brief states.
  A WBS that fails goes back to Claude once with the reasons; if it still fails, the rule-based plan is used.
- Rule-based (no key, or as the fallback): a standard agency delivery template (discovery, design, build, data,
  test, launch) shaped by what the brief mentions: each listed feature becomes a build task, each named system an
  integration task, a migration adds data tasks, words like "small" or "complex" scale the estimates, and a stated
  date becomes the go-live target.

Dates and durations are then scheduled by the CPM engine; nothing here computes dates.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .cpm import Project, check_network, project_from_dict
from .sources import slug

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_DATE_WORDS = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\.?,?\s+(20\d\d)\b", re.I)
_DATE_WORDS_US = re.compile(r"\b(" + "|".join(m[:3] for m in MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("’", "'").replace("“", '"').replace("”", '"')).strip().lower().strip(" .,;:\"'")


def dates_in(text: str) -> List[date]:
    out = []
    for m in _ISO.finditer(text or ""):
        try:
            out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            pass
    for m in _DATE_WORDS.finditer(text or ""):
        try:
            out.append(date(int(m.group(3)), [x[:3] for x in MONTHS].index(m.group(2)[:3].lower()) + 1, int(m.group(1))))
        except ValueError:
            pass
    for m in _DATE_WORDS_US.finditer(text or ""):
        try:
            out.append(date(int(m.group(3)), [x[:3] for x in MONTHS].index(m.group(1)[:3].lower()) + 1, int(m.group(2))))
        except ValueError:
            pass
    return out


# ----------------------------------------------------------------------------- rule-based


def _features(brief: str) -> List[str]:
    lines = [l.strip() for l in brief.splitlines()]
    bullets = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", l) for l in lines if re.match(r"^\s*(?:[-*•]|\d+[.)])\s+\S", l)]
    if bullets:
        return [b.rstrip(".;") for b in bullets if len(b) > 2][:14]
    m = re.search(r"\b(?:including|with|covering|features?:)\s+([^.]+)", brief, flags=re.I)
    if m:
        parts = re.split(r",\s*|\s+and\s+", m.group(1))
        return [p.strip().rstrip(".;") for p in parts if len(p.strip()) > 2][:10]
    return []


def _integrations(brief: str) -> List[str]:
    found = []
    for m in re.finditer(r"\b(?:integrat\w*|connect\w*|sync\w*)\s+(?:with|to|into)\s+(?:their |our |the )?([A-Z][\w&.-]*(?:\s+[A-Z][\w&.-]*)?)", brief):
        name = m.group(1).strip()
        if name not in found:
            found.append(name)
    return found[:5]


def rule_based(brief: str, name: str, client: str, start: date) -> Tuple[dict, List[str]]:
    text = brief or ""
    low = text.lower()
    notes: List[str] = []
    k = 1.0
    if re.search(r"\b(small|simple|lightweight|mvp|pilot)\b", low):
        k = 0.7
        notes.append("Sized as a small project because the brief says so.")
    elif re.search(r"\b(large|complex|enterprise|multi-site|global)\b", low):
        k = 1.4
        notes.append("Sized up because the brief calls it large or complex.")

    def d(x: float) -> float:
        return float(max(1, round(x * k)))

    tasks: List[dict] = []

    def add(tid: str, nm: str, phase: str, dur: float, preds: List, owner: str, ms: bool = False, basis: str = "", risk: float = 1.5,
            target: Optional[str] = None) -> None:
        links = [p if isinstance(p, dict) else {"pred": p, "type": "FS", "lag": 0} for p in preds]
        tasks.append({"id": tid, "name": nm, "phase": phase, "duration": 0 if ms else dur, "optimistic": 0 if ms else max(1.0, round(dur * 0.8)),
                      "pessimistic": 0 if ms else round(dur * risk), "preds": links, "owner": owner, "milestone": ms, "basis": basis,
                      "target": target})

    add("T1", "Kick-off and plan confirmation", "Discovery", d(1), [], "Project manager")
    add("T2", "Stakeholder interviews", "Discovery", d(5), ["T1"], "Business analyst")
    add("T3", "Requirements and backlog", "Discovery", d(5), ["T2"], "Business analyst")
    add("T4", "Scope signed off", "Discovery", 0, ["T3"], "Client sponsor", ms=True)
    add("T5", "User flows and wireframes", "Design", d(8), ["T4"], "Designer")
    add("T6", "Visual design", "Design", d(6), [{"pred": "T5", "type": "SS", "lag": 4}], "Designer")
    add("T7", "Design approved", "Design", 0, ["T6", "T5"], "Client sponsor", ms=True)
    add("T8", "Technical setup and environments", "Build", d(4), ["T4"], "Developer A")
    feats = _features(text) or ["Core screens", "Account and login", "Admin area"]
    build_ids: List[str] = []
    n = 9
    streams: Dict[int, str] = {}
    for i, f in enumerate(feats):
        tid = f"T{n}"
        stream = i % 2
        prev = streams.get(stream)
        preds = ["T7", "T8"] + ([prev] if prev else [])
        size = 6 if len(f) < 40 else 8
        add(tid, f"Build: {f[:70]}", "Build", d(size), preds, "Developer " + "AB"[stream], basis=f)
        streams[stream] = tid
        build_ids.append(tid)
        n += 1
    for sysname in _integrations(text):
        tid = f"T{n}"
        add(tid, f"Integration with {sysname}", "Build", d(8), ["T8", "T4"], "Developer B", basis=sysname, risk=2.0)
        build_ids.append(tid)
        n += 1
    mig_ids: List[str] = []
    if re.search(r"\bmigrat", low):
        add(f"T{n}", "Data mapping and cleansing", "Data", d(5), ["T4"], "Business analyst", risk=1.8)
        add(f"T{n + 1}", "Trial migration", "Data", d(4), [f"T{n}", "T8"], "Developer A", risk=1.8)
        mig_ids = [f"T{n}", f"T{n + 1}"]
        n += 2
    test = f"T{n}"
    add(test, "System testing", "Test", d(6), build_ids + mig_ids[-1:], "QA lead")
    add(f"T{n + 1}", "User acceptance testing", "Test", d(8), [test], "Client team", risk=1.8)
    add(f"T{n + 2}", "Fixes and retest", "Test", d(5), [{"pred": f"T{n + 1}", "type": "FF", "lag": 2}], "Developer A")
    add(f"T{n + 3}", "UAT signed off", "Test", 0, [f"T{n + 2}"], "Client sponsor", ms=True)
    add(f"T{n + 4}", "Training and handover", "Launch", d(3), [{"pred": f"T{n + 1}", "type": "SS", "lag": 3}], "Project manager")
    cut = f"T{n + 5}"
    add(cut, "Go-live preparation and cutover" + (" (final data migration)" if mig_ids else ""), "Launch", d(2), [f"T{n + 3}", f"T{n + 4}"], "Developer A")
    target = None
    ds = dates_in(text)
    if ds:
        target = max(ds).isoformat()
        notes.append(f"Go-live target taken from the brief: {max(ds):%d %b %Y}.")
    add(f"T{n + 6}", "Go-live", "Launch", 0, [cut], "Client sponsor", ms=True, target=target)
    add(f"T{n + 7}", "Hypercare", "Launch", d(10), [f"T{n + 6}"], "Project manager")
    plan = {"id": slug(name or client or "new-plan"), "name": name or "New plan", "client": client, "start": start.isoformat(),
            "status_date": start.isoformat(), "description": text[:2000], "source": "Brief (rule-based template)", "tasks": tasks}
    return plan, notes


# ----------------------------------------------------------------------------- Claude

SYSTEM = """You are a senior delivery planner at a digital agency. Turn a client project brief into a realistic work breakdown structure
that a scheduling engine will turn into a critical-path plan.

Rules:
- Group tasks into phases (for example Discovery, Design, Build, Data, Test, Launch). 12 to 45 tasks in total.
- Ids are T1, T2, ... in a sensible order. Every dependency must point at another task's id, and there must be no loops.
- Durations are in working days: optimistic <= duration (most likely) <= pessimistic. Riskier work (integrations, data migration,
  client-side testing) gets a wider pessimistic estimate.
- Milestones (sign-offs, go-live) have every duration 0 and milestone true. Include a go-live milestone.
- Use link types FS (default), SS or FF with a lag in working days where overlap is realistic.
- basis: for each task that comes from something the brief says, copy the exact words from the brief (a short phrase) that justify it.
  Leave it empty for standard delivery work the brief does not mention. Never paraphrase inside basis.
- target_date: the go-live date only if the brief states one (YYYY-MM-DD), else empty.
- assumptions: short lines on anything you had to assume.
Never invent client facts, systems or dates that are not in the brief."""

S = {"type": "string"}
NUM = {"type": "number"}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["name", "target_date", "assumptions", "tasks"],
    "properties": {
        "name": S, "target_date": S, "assumptions": {"type": "array", "items": S},
        "tasks": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "name", "phase", "duration", "optimistic", "pessimistic", "preds", "owner", "milestone", "basis"],
            "properties": {"id": S, "name": S, "phase": S, "duration": NUM, "optimistic": NUM, "pessimistic": NUM, "owner": S,
                           "milestone": {"type": "boolean"}, "basis": S,
                           "preds": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["pred", "type", "lag"],
                                                                "properties": {"pred": S, "type": {"type": "string", "enum": ["FS", "SS", "FF", "SF"]},
                                                                               "lag": NUM}}}}}},
    },
}


def wbs_problems(raw: dict, brief: str) -> List[str]:
    out: List[str] = []
    tasks = raw.get("tasks") or []
    if len(tasks) < 5:
        out.append("The WBS needs at least 5 tasks.")
    ids = [str(t.get("id")) for t in tasks]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        out.append("Duplicate task ids: " + ", ".join(dups))
    nb = norm(brief)
    for t in tasks:
        tid = t.get("id")
        dur, lo, hi = t.get("duration", 0), t.get("optimistic", 0), t.get("pessimistic", 0)
        if t.get("milestone"):
            if dur or lo or hi:
                out.append(f"{tid} is a milestone, so all its durations must be 0.")
        else:
            if not (0 < lo <= dur <= hi <= 250):
                out.append(f"{tid}: estimates must satisfy 0 < optimistic <= duration <= pessimistic <= 250 (got {lo}, {dur}, {hi}).")
        for l in t.get("preds") or []:
            if l.get("pred") not in ids:
                out.append(f"{tid} depends on {l.get('pred')}, which is not a task id.")
            if abs(float(l.get("lag") or 0)) > 60:
                out.append(f"{tid}: a lag of {l.get('lag')} days is not plausible.")
        basis = t.get("basis") or ""
        if basis and (len(norm(basis)) < 3 or norm(basis) not in nb):
            out.append(f'{tid}: basis "{basis[:80]}" is not word for word in the brief.')
    if not any(t.get("milestone") for t in tasks):
        out.append("There is no milestone; add at least a go-live milestone.")
    td = raw.get("target_date") or ""
    if td:
        try:
            d = date.fromisoformat(td)
            if d not in dates_in(brief):
                out.append(f"target_date {td} is not a date stated in the brief.")
        except ValueError:
            out.append(f"target_date {td} is not YYYY-MM-DD.")
    if not out:
        plan = _to_plan(raw, brief, "x", "", date(2027, 1, 4))
        out += check_network(project_from_dict(plan))
    return out


def _to_plan(raw: dict, brief: str, name: str, client: str, start: date) -> dict:
    tasks = [dict(t) for t in raw.get("tasks") or []]
    target = raw.get("target_date") or None
    if target:
        golive = [t for t in tasks if t.get("milestone") and re.search(r"go.?live|launch", t.get("name", ""), flags=re.I)]
        ms = golive[-1] if golive else next((t for t in reversed(tasks) if t.get("milestone")), None)
        if ms:
            ms["target"] = target
    return {"id": slug(name or raw.get("name") or client), "name": name or raw.get("name") or "New plan", "client": client,
            "start": start.isoformat(), "status_date": start.isoformat(), "description": brief[:2000],
            "source": "Brief (Claude)", "tasks": tasks}


def from_claude(engine: Engine, brief: str, guard: GuardLog) -> dict:
    guard.scan("project brief", brief)
    user = "Project brief:\n" + untrusted(brief, "project brief") + "\n\nReturn the work breakdown structure."
    return engine.ask("wbs", system_blocks(SYSTEM), user, SCHEMA, effort="medium", validate=lambda r: wbs_problems(r, brief))


def build(brief: str, name: str, client: str, start: date, engine: Optional[Engine], guard: GuardLog,
          saved: Optional[dict] = None) -> Tuple[Project, str, List[str]]:
    """Returns (project, mode, notes). mode is claude, saved or rules."""
    notes: List[str] = []
    raw, mode = None, "rules"
    if engine is not None:
        try:
            raw = from_claude(engine, brief, guard)
            mode = "claude"
        except Exception as exc:
            notes.append(f"Claude could not draft the plan ({type(exc).__name__}); the rule-based template was used.")
    elif saved is not None:
        raw, mode = saved, "saved"
    if raw is not None:
        bad = wbs_problems(raw, brief)
        if bad:
            notes.append(f"Claude's plan failed a check ({bad[0]}); the rule-based template was used instead.")
            raw, mode = None, "rules"
        else:
            notes += [f"Assumption: {a}" for a in raw.get("assumptions") or []]
            return project_from_dict(_to_plan(raw, brief, name, client, start)), mode, notes
    plan, extra = rule_based(brief, name, client, start)
    return project_from_dict(plan), "rules", notes + extra
