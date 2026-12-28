"""Claude's part: warmer 1:1 talking points, a support note per person, recognition drafts, and Ask.

Code computes every signal; Claude only rewords and orders. Every answer is checked before it is shown:
- people and agenda items must exist,
- every number, Jira key, date and quote must come from the facts or the recognition texts,
- no performance language: this tool supports people, it never rates them.
Failures go back to Claude once (the engine's repair loop); whatever still fails falls back to the plain version.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Set

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted

NUM_RE = re.compile(r"(?<![A-Za-z\d.\-])\d+(?:\.\d+)?(?![\d])")
KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")
QUOTE_RE = re.compile(r"[“\"]([^”\"]{12,})[”\"]")
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
DATE_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTHS})[a-z]*\b|\b({MONTHS})[a-z]*\s+(\d{{1,2}})\b", re.I)
BANNED = re.compile(r"\b(underperform\w*|low performer|performance (rating|score|review)|productivity score|lazy|slacking|"
                    r"monitor(ed|ing)? (him|her|them)|keystroke\w*|surveil\w*|disciplin\w*|PIP)\b", re.I)

INSTRUCTIONS = """You help a team lead prepare supportive 1:1s. You receive, per person, signals computed by code (workload,
after-hours share, blocked days, meeting load, days since a break, recognition, growth goals) and a draft agenda.

Write, for each person listed:
- support_note: two sentences on what is landing on this person and how the lead can help. Supportive, specific, never judgemental.
- agenda_opener: one warm opening line for the 1:1.
- talking_points: rewrite the draft agenda items you are given (keep each item_id), most important first. Plain, kind, specific.
- recognition_draft: a short thank-you message the lead could post, citing real delivered work or quoting real praise.
And a one-sentence headline for the whole team.

Rules:
- Use ONLY numbers, ticket keys, dates and quotes that appear in the facts. Quote praise word for word or not at all.
- These signals describe load, not performance. Never rate, rank or judge anyone's performance or productivity,
  never suggest monitoring, discipline or performance plans.
- Keep each talking point under 40 words."""

TEAM_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "headline": {"type": "string"},
        "people": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "person_id": {"type": "string"},
                "support_note": {"type": "string"},
                "agenda_opener": {"type": "string"},
                "talking_points": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"item_id": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["item_id", "text"]}},
                "recognition_draft": {"type": "string"},
            },
            "required": ["person_id", "support_note", "agenda_opener", "talking_points", "recognition_draft"]}},
    },
    "required": ["headline", "people"],
}

ASK_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"answer": {"type": "string"}, "citations": {"type": "array", "items": {"type": "string"}}},
    "required": ["answer", "citations"],
}


def _norm(n: str) -> str:
    try:
        f = float(n)
    except ValueError:
        return n
    return str(int(f)) if f == int(f) else f"{f:g}"


def _numbers_in(obj) -> Set[str]:
    out: Set[str] = set()
    if isinstance(obj, dict):
        for v in obj.values():
            out |= _numbers_in(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _numbers_in(v)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        out.add(_norm(str(obj)))
        if isinstance(obj, float) and 0 < obj < 1:
            out.add(str(int(round(obj * 100))))  # shares appear as percentages
    elif isinstance(obj, str):
        out |= {_norm(x) for x in NUM_RE.findall(obj)}
    return out


def _dates_in(obj) -> Set[str]:
    """Month-day pairs ('nov 2') from ISO dates and prose in the facts."""
    out: Set[str] = set()
    text = json.dumps(obj, ensure_ascii=False)
    names = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    for y, mth, d in re.findall(r"(\d{4})-(\d{2})-(\d{2})", text):
        out.add(f"{names[int(mth) - 1]} {int(d)}")
    for m in DATE_RE.finditer(text):
        day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        out.add(f"{mon[:3].lower()} {int(day)}")
    return out


def person_facts(person: dict, flags: List[dict], agenda: List[dict], goals: List[dict], recognition: List[dict]) -> dict:
    cur = person["current"]
    return {
        "person_id": person["id"], "name": person["name"], "role": person["role"],
        "load_index": person["load_index"], "band": person["band"], "trend_vs_4_weeks": person["trend"],
        "last_week": {k: cur[k] for k in ("open_points", "capacity", "done_points", "done_keys", "blocked_days", "blocked_keys",
                                          "projects", "after_hours_share", "weekend_days", "meeting_hours", "recognition", "energy")},
        "days_since_break": person["days_since_break"],
        "open_issues": person["open_issues"],
        "flags": [{"id": f["id"], "headline": f["headline"], "detail": f["detail"]} for f in flags if f["person"] == person["id"]],
        "agenda": [{"item_id": a["id"], "section": a["section"], "text": a["text"]} for a in agenda],
        "goals": [{"id": g["id"], "title": g["title"], "progress": g["progress"], "evidence": [e["ref"] for e in g["evidence"]]}
                  for g in goals if g["person"] == person["id"]],
        "recognition": [{"id": r["id"], "from": r["from"], "when": r["when"], "text": r["text"]} for r in recognition if person["id"] in r["to"]][:5],
    }


def check_text(text: str, where: str, numbers: Set[str], keys: Set[str], quotes_source: str, dates: Set[str]) -> List[str]:
    problems = []
    for n in NUM_RE.findall(text or ""):
        if _norm(n) not in numbers:
            problems.append(f'{where}: the number "{n}" is not in the facts')
    for k in KEY_RE.findall(text or ""):
        if k not in keys:
            problems.append(f"{where}: ticket {k} does not exist")
    for q in QUOTE_RE.findall(text or ""):
        if q.strip().rstrip(".").rstrip("…") not in quotes_source:
            problems.append(f'{where}: the quote "{q[:60]}" is not word for word in any recognition')
    for m in DATE_RE.finditer(text or ""):
        day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        if f"{mon[:3].lower()} {int(day)}" not in dates:
            problems.append(f"{where}: the date {m.group(0)} is not in the facts")
    if BANNED.search(text or ""):
        problems.append(f"{where}: uses performance or monitoring language (\"{BANNED.search(text).group(0)}\"); this tool supports, it never rates")
    return problems


def team_problems(raw: dict, facts: Dict[str, dict], all_keys: Set[str]) -> List[str]:
    problems: List[str] = []
    if BANNED.search(raw.get("headline") or ""):
        problems.append("headline: uses performance or monitoring language")
    seen = set()
    for i, p in enumerate(raw.get("people") or []):
        pid = p.get("person_id", "")
        f = facts.get(pid)
        if f is None:
            problems.append(f"people[{i}]: person_id {pid} is not on the team")
            continue
        if pid in seen:
            problems.append(f"people[{i}]: {pid} appears twice")
        seen.add(pid)
        nums = _numbers_in(f)
        quotes = " ".join(r["text"] for r in f["recognition"])
        dates = _dates_in(f)
        item_ids = {a["item_id"] for a in f["agenda"]}
        for field_name in ("support_note", "agenda_opener", "recognition_draft"):
            problems += check_text(p.get(field_name, ""), f"{pid}.{field_name}", nums, all_keys, quotes, dates)
        for tp in p.get("talking_points") or []:
            if tp.get("item_id") not in item_ids:
                problems.append(f"{pid}: talking point item_id {tp.get('item_id')} is not one of their agenda items")
                continue
            problems += check_text(tp.get("text", ""), f"{pid}.{tp.get('item_id')}", nums, all_keys, quotes, dates)
    return problems


def clean_team(raw: dict, facts: Dict[str, dict], all_keys: Set[str]) -> Dict[str, dict]:
    """Keeps, per person, only the fields that pass every check."""
    out: Dict[str, dict] = {}
    for p in raw.get("people") or []:
        pid = p.get("person_id", "")
        f = facts.get(pid)
        if f is None or pid in out:
            continue
        nums, quotes, dates = _numbers_in(f), " ".join(r["text"] for r in f["recognition"]), _dates_in(f)
        item_ids = {a["item_id"] for a in f["agenda"]}
        keep: dict = {"talking_points": {}}
        for k in ("support_note", "agenda_opener", "recognition_draft"):
            if p.get(k) and not check_text(p[k], k, nums, all_keys, quotes, dates):
                keep[k] = p[k]
        for tp in p.get("talking_points") or []:
            if tp.get("item_id") in item_ids and not check_text(tp.get("text", ""), "tp", nums, all_keys, quotes, dates):
                keep["talking_points"][tp["item_id"]] = tp["text"]
        keep["order"] = [tp.get("item_id") for tp in p.get("talking_points") or [] if tp.get("item_id") in keep["talking_points"]]
        out[pid] = keep
    return out


def team_prompt(facts: Dict[str, dict], guard: GuardLog) -> str:
    blocks = []
    for pid, f in facts.items():
        recs = f.get("recognition") or []
        for r in recs:
            guard.scan(f"recognition {r['id']}", r["text"])
        plain = {k: v for k, v in f.items() if k != "recognition"}
        rec_txt = "\n".join(f"[{r['id']}] {r['from']} ({r['when']}): {r['text']}" for r in recs)
        blocks.append(f"## {pid}\nFACTS (computed by code):\n{json.dumps(plain, ensure_ascii=False)}\n"
                      f"RECOGNITION (third-party text):\n{untrusted(rec_txt, 'recognition') if rec_txt else '(none)'}")
    return "Prepare the 1:1 support pack for these people.\n\n" + "\n\n".join(blocks)


def run_team_pass(engine: Engine, facts: Dict[str, dict], all_keys: Set[str], guard: GuardLog) -> dict:
    system = system_blocks(INSTRUCTIONS)
    user = team_prompt(facts, guard)
    return engine.ask("team", system, user, TEAM_SCHEMA, effort="medium",
                      validate=lambda raw: team_problems(raw, facts, all_keys))


ASK_INSTRUCTIONS = """You answer a team lead's questions about their team's load and wellbeing signals.
Use the tools to look things up. Cite the flag ids (like F03) or person ids you used in `citations`, and mention them
in the answer in square brackets. Use only numbers from tool results. Signals describe load, not performance: never
rate or judge anyone, never suggest monitoring. Be brief and kind."""


def ask_problems(raw: dict, analysis: dict) -> List[str]:
    known = {f["id"] for f in analysis["flags"]} | {p["id"] for p in analysis["people"]} | {r["id"] for r in analysis["recognition"]}
    problems = [f"citation {c} does not exist" for c in raw.get("citations") or [] if c not in known]
    problems += [f"answer cites [{c}], which does not exist" for c in re.findall(r"\[([A-Za-z0-9-]+)\]", raw.get("answer") or "") if c not in known]
    nums = _numbers_in(analysis["people"]) | _numbers_in(analysis["flags"]) | _numbers_in(analysis["team"])
    problems += [f'the number "{n}" is not in the data' for n in NUM_RE.findall(raw.get("answer") or "") if _norm(n) not in nums]
    if BANNED.search(raw.get("answer") or ""):
        problems.append("answer uses performance or monitoring language")
    return problems


def ask_tools(analysis: dict) -> List[Tool]:
    def get_person(name: str) -> dict:
        k = name.lower().strip()
        p = next((p for p in analysis["people"] if p["id"] == k or k in p["name"].lower()), None)
        if p is None:
            raise ValueError(f"No team member matching {name}")
        return {k2: v for k2, v in p.items() if k2 != "series"} | {"flags": [f for f in analysis["flags"] if f["person"] == p["id"]]}

    def list_flags() -> list:
        return [{k: f[k] for k in ("id", "person", "name", "kind", "severity", "headline")} for f in analysis["flags"]]

    def team_trends() -> dict:
        return analysis["team"]

    return [Tool("get_person", "One team member's current signals, open issues and flags.", {"name": {"type": "string"}}, get_person),
            Tool("list_flags", "All support flags this week (who, what, severity).", {}, list_flags),
            Tool("team_trends", "Team-level weekly trends: average load, after-hours share, blocked days, recognition, shared check-ins.", {}, team_trends)]


def run_ask(engine: Engine, question: str, analysis: dict, guard: GuardLog) -> Optional[dict]:
    guard.scan("question", question)
    raw, trace = engine.agent("ask", system_blocks(ASK_INSTRUCTIONS), untrusted(question, "question"), ask_tools(analysis), ASK_SCHEMA, max_turns=5)
    if ask_problems(raw, analysis):
        return None
    return raw
