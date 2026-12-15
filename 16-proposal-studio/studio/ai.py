"""What Claude does in Proposal Studio, and the checks every answer must pass.

From the client's brief (call transcript, notes, emails), Claude:
  - picks deliverables from YOUR library (by id) with the tier the client implied and the words that show it,
  - lists the client's goals with word-for-word quotes,
  - reads the budget and deadline only if the client stated them (with the quote),
  - writes the summary and approach sections.
Code then estimates (past-project medians), prices and schedules everything; Claude never sets a number on the price.
Checks: every quote must be word for word in the brief, every deliverable id must be in the library, the budget figures
and the deadline's month-day must appear in the brief, and the prose may only use numbers and dates from the brief.
One repair round, then the keyword-based draft.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional

from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .models import Library

S = {"type": "string"}


def _obj(props: Dict[str, dict]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


DRAFT_SCHEMA = _obj({
    "summary": S,
    "approach": S,
    "goals": {"type": "array", "items": _obj({"text": S, "quote": S})},
    "deliverables": {"type": "array", "items": _obj({"id": S, "tier": {"type": "integer", "enum": [1, 2, 3]}, "quote": S})},
    "budget": _obj({"low": {"type": "number"}, "high": {"type": "number"}, "quote": S}),
    "deadline": _obj({"date": S, "quote": S}),
    "assumptions": {"type": "array", "items": S},
})

SYSTEM = """You turn a client's brief into the first draft of an agency proposal. The agency's deliverable library is listed below; the agency's own code will estimate, price and schedule whatever you choose, so you never write prices, day counts or dates of your own.

Return:
- deliverables: the library items the client needs, by id. tier 1 = essential (they need it), 2 = valuable add-on (they asked for it but it is not essential), 3 = later or nice to have (they said later, eventually, maybe, nice to have). Each with a quote copied word for word from the brief that shows the need (at most 25 words).
- goals: two to five business goals in plain words, each with a word-for-word quote from the brief.
- budget: the figures the client stated, in full currency units (for "60 to 80 thousand" use 60000 and 80000), with the quote; use 0, 0 and "" if none was stated.
- deadline: the date the client must be live by as YYYY-MM-DD (use the year the brief implies; if unclear, the next occurrence after the brief), with the quote; "" and "" if none.
- summary: three or four sentences for the client: their situation, what we will do, the outcome.
- approach: three or four sentences on how we will run the project (phases, how the client is involved).
- assumptions: three to six short assumptions the price depends on.
Use only numbers and dates that appear in the brief. Never mention prices."""


def library_text(lib: Library) -> str:
    return "Deliverable library (id: name | phase | usual tier | what it covers):\n" + "\n".join(
        f"- {d.id}: {d.name} | {d.phase} | tier {d.tier} | {d.description}" for d in lib.deliverables)


NUM = re.compile(r"(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?%?")
MONTH_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})\b")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _nums(t: str) -> List[str]:
    out = []
    for m in NUM.finditer(t or ""):
        try:
            out.append(f"{float(m.group(0).strip('$%').replace(',', '')):g}")
        except ValueError:
            pass
    return out


def _dates(t: str) -> List[str]:
    return [f"{m.group(1)[:3].lower()} {int(m.group(2))}" for m in MONTH_DAY.finditer(t or "")]


def _norm(t: str) -> str:
    t = (t or "").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip().lower()


def draft_problems(raw: dict, brief: str, lib: Library) -> List[str]:
    if not isinstance(raw, dict):
        return ["the answer is not an object"]
    problems: List[str] = []
    nb = _norm(brief)
    ids = {d.id for d in lib.deliverables}

    def quoted(where: str, q: str) -> None:
        qn = _norm(q).strip('"')
        if not qn or qn not in nb:
            problems.append(f"{where}: the quote \"{(q or '')[:80]}\" is not word for word in the brief")

    seen = set()
    for i, d in enumerate(raw.get("deliverables") or []):
        if d.get("id") not in ids:
            problems.append(f"deliverables[{i}]: '{d.get('id')}' is not in the library")
        elif d["id"] in seen:
            problems.append(f"deliverables[{i}]: '{d['id']}' is listed twice")
        seen.add(d.get("id"))
        quoted(f"deliverables[{i}]", d.get("quote", ""))
    if not raw.get("deliverables"):
        problems.append("no deliverables were chosen")
    for i, g in enumerate(raw.get("goals") or []):
        quoted(f"goals[{i}]", g.get("quote", ""))
    allowed = set(_nums(brief))
    b = raw.get("budget") or {}
    if b.get("high"):
        for k in ("low", "high"):
            v = float(b.get(k) or 0)
            if v and f"{v:g}" not in allowed and f"{v / 1000:g}" not in allowed:
                problems.append(f"budget.{k} {v:g} does not appear in the brief")
        quoted("budget", b.get("quote", ""))
    dl = raw.get("deadline") or {}
    if dl.get("date"):
        try:
            d = date.fromisoformat(dl["date"])
            if f"{d:%b}".lower() + f" {d.day}" not in set(_dates(brief)):
                problems.append(f"deadline {dl['date']} is not a date the brief mentions")
        except ValueError:
            problems.append(f"deadline '{dl['date']}' is not YYYY-MM-DD")
        quoted("deadline", dl.get("quote", ""))
    dates = set(_dates(brief))
    texts = {"summary": raw.get("summary", ""), "approach": raw.get("approach", "")}
    texts.update({f"goals[{i}].text": g.get("text", "") for i, g in enumerate(raw.get("goals") or [])})
    texts.update({f"assumptions[{i}]": a for i, a in enumerate(raw.get("assumptions") or [])})
    for where, t in texts.items():
        bad = sorted({n for n in _nums(t) if n not in allowed})
        if bad:
            problems.append(f"{where}: the number(s) {', '.join(bad)} do not appear in the brief")
        bad_d = sorted({x for x in _dates(t) if x not in dates})
        if bad_d:
            problems.append(f"{where}: the date(s) {', '.join(bad_d)} do not appear in the brief")
    if not (raw.get("summary") or "").strip():
        problems.append("summary is empty")
    return problems


def run_draft(engine: Engine, brief: str, client: str, lib: Library, guard: GuardLog) -> dict:
    guard.scan(f"brief {client}", brief)
    return engine.ask("draft", system_blocks(SYSTEM, shared=library_text(lib)), f"Client: {client}\n\nBRIEF:\n" + untrusted(brief, f"{client} brief"),
                      DRAFT_SCHEMA, effort="high", validate=lambda raw: draft_problems(raw, brief, lib))


# ----------------------------------------------------------------------------- the keyword-based draft (no AI)

LATER = re.compile(r"\b(later|eventually|nice to have|maybe|future|phase two|down the line|one day)\b", re.I)
NEED = re.compile(r"\b(we need|we want|have to|must|needs to|need it to|would help|biggest problem|would be great|asked for)\b", re.I)


def sentences(text: str) -> List[str]:
    lines = []
    for raw in (text or "").splitlines():
        raw = re.sub(r"^\s*(-|\*|\d{2}:\d{2}:\d{2}\.\d{3} --> .*|WEBVTT)\s*", "", raw).strip()
        raw = re.sub(r"^<v [^>]+>|</v>$", "", raw).strip()
        raw = re.sub(r"^[A-Z][a-z]+ [A-Z][a-z]+:\s*", "", raw)
        if raw:
            lines += [x.strip() for x in re.split(r"(?<=[.!?])\s+", raw) if x.strip()]
    return lines


def fallback_draft(brief: str, client: str, lib: Library) -> dict:
    sents = sentences(brief)
    chosen: Dict[str, dict] = {}
    for sn in sents:
        low = sn.lower()
        for d in lib.deliverables:
            if d.id in chosen:
                continue
            if any(re.search(rf"(?<![a-z]){re.escape(k)}", low) for k in d.keywords):
                tier = 3 if LATER.search(sn) else (2 if d.tier >= 2 else 1)
                chosen[d.id] = {"id": d.id, "tier": tier, "quote": sn}
    if chosen and "launch" not in chosen and lib.get("launch"):
        chosen["launch"] = {"id": "launch", "tier": 1, "quote": ""}
    goals = [{"text": sn, "quote": sn} for sn in sents if NEED.search(sn)][:5]
    budget = {"low": 0, "high": 0, "quote": ""}
    for sn in sents:
        m = re.search(r"(\d[\d,]*)\s*(?:k|thousand)?\s*(?:to|-|–)\s*\$?(\d[\d,]*)\s*(k|thousand)", sn, re.I) or \
            re.search(r"\$(\d[\d,]*)\s*(?:to|-|–)\s*\$?(\d[\d,]*)()", sn)
        if m and re.search(r"budget|thinking|around|spend", sn, re.I):
            mult = 1000 if m.group(3) else 1
            budget = {"low": float(m.group(1).replace(",", "")) * mult, "high": float(m.group(2).replace(",", "")) * mult, "quote": sn}
            break
    deadline = {"date": "", "quote": ""}
    for sn in sents:
        m = MONTH_DAY.search(sn)
        if m and re.search(r"\b(live|launch|ready|by|deadline)\b", sn, re.I):
            deadline = {"date": "", "quote": sn, "month": MONTHS[m.group(1)[:3].lower()], "day": int(m.group(2))}
            break
    return {"summary": f"{client} asked us for help with the work described in the brief. We propose a phased project that delivers the essentials first, "
                       "with clearly priced options for the rest.",
            "approach": "We start with a short discovery and design phase, build in small increments you can try every week, and finish with testing, "
                        "launch and training. You will have one named lead throughout.",
            "goals": goals, "deliverables": [x for x in chosen.values()], "budget": budget, "deadline": deadline,
            "assumptions": ["You give us one decision-maker who can sign off each phase.", "Content and data come from you in the agreed format.",
                            "Third-party fees (hosting, app stores, payment provider) are billed to you directly."]}


def resolve_deadline(dl: dict, today: date) -> str:
    """A fallback deadline has only month and day: take the next occurrence after today."""
    if dl.get("date"):
        return dl["date"]
    if dl.get("month"):
        for year in range(today.year, today.year + 9):
            try:
                d = date(year, dl["month"], dl["day"])
            except ValueError:
                continue
            if d >= today:
                return d.isoformat()
    return ""
