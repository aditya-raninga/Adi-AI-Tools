"""Claude's part: the overview and new-PM briefing prose, and answers to questions, always with verified citations.

Checks on every answer (failures go back to Claude once, then fall back to the plain version):
- every cited source id exists in this project,
- every quote is word for word in the source it cites,
- every number in the prose appears in the computed facts or in a cited source,
- every person Claude says to meet is in the people list,
- answers to questions carry at least one citation, and every [ID] in the text is cited.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Set

from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .sources import Source

NUM_RE = re.compile(r"(?<![A-Za-z\d.\-])\d+(?:[.,]\d+)?(?![\d])")
QUOTE_RE = re.compile(r"[“\"]([^”\"]{10,})[”\"]")
CITE_RE = re.compile(r"\[((?:SL|EM|JI|MN)-[0-9a-f]{6})\]")


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _norm(n: str) -> str:
    n = n.replace(",", "")
    try:
        f = float(n)
        return str(int(f)) if f == int(f) else f"{f:g}"
    except ValueError:
        return n


def numbers_in(obj) -> Set[str]:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    out = {_norm(x) for x in NUM_RE.findall(text)}
    for y, m, d in re.findall(r"(\d{4})-(\d{2})-(\d{2})", text):  # dates may be written as 27 November
        out |= {str(int(d)), str(int(m)), y}
    return out


BRIEF_INSTRUCTIONS = """You keep a project wiki up to date. From the computed facts and the source excerpts, write:
- overview_summary: 3-4 sentences on what the project is, where it stands and what matters most right now.
- tldr: one sentence a new project manager should read first.
- advice: 3-5 items of first-week advice for a project manager taking over, each citing the source ids it rests on.
- who_to_meet: up to 4 people from the people list, each with one line on why.
Rules: use only facts from the material. Cite sources by id in source_ids. Quote only word for word. Numbers must come
from the facts or the sources. Be direct and specific; no filler."""

BRIEF_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "overview_summary": {"type": "string"},
        "tldr": {"type": "string"},
        "advice": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                               "properties": {"text": {"type": "string"}, "source_ids": {"type": "array", "items": {"type": "string"}}},
                                               "required": ["text", "source_ids"]}},
        "who_to_meet": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                    "properties": {"name": {"type": "string"}, "why": {"type": "string"}}, "required": ["name", "why"]}},
    },
    "required": ["overview_summary", "tldr", "advice", "who_to_meet"],
}

ASK_INSTRUCTIONS = """You answer questions about one project using only the numbered source passages provided.
Answer in 2-5 sentences. After each claim put the source id in square brackets, like [MN-1a2b3c]. In `citations`,
list each source id you used with a short quote copied word for word from that passage. If the passages do not answer
the question, say so plainly and return no citations. Never guess."""

ASK_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"answer": {"type": "string"},
                   "citations": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                             "properties": {"source_id": {"type": "string"}, "quote": {"type": "string"}},
                                                             "required": ["source_id", "quote"]}}},
    "required": ["answer", "citations"],
}


def facts_for(wiki: dict) -> dict:
    return {"status": wiki["status"],
            "risks": [{k: r[k] for k in ("id", "text", "severity", "source_id", "when")} for r in wiki["risks"][:8]],
            "decisions": [{k: d[k] for k in ("id", "text", "source_id", "when")} for d in wiki["decisions"][:8]],
            "open_questions": [{k: q[k] for k in ("text", "source_id")} for q in wiki["questions"]],
            "actions": [{k: a[k] for k in ("text", "owner", "due", "overdue", "source_id")} for a in wiki["actions"][:10]],
            "milestones": wiki["milestones"],
            "people": [{k: p[k] for k in ("name", "side", "org", "role", "mentions", "last_seen")} for p in wiki["people"][:14]]}


def brief_problems(raw: dict, wiki: dict, by_id: Dict[str, Source]) -> List[str]:
    problems: List[str] = []
    facts = facts_for(wiki)
    allowed = numbers_in(facts)
    all_text = " ".join(s.text for s in by_id.values())

    def check(text: str, where: str, cited: List[str]) -> None:
        nums = set(allowed)
        for c in cited:
            if c in by_id:
                nums |= numbers_in(by_id[c].text)
        for n in NUM_RE.findall(text or ""):
            if _norm(n) not in nums:
                problems.append(f'{where}: the number "{n}" is not in the facts or the cited sources')
        for q in QUOTE_RE.findall(text or ""):
            if _ws(q).rstrip(".") not in _ws(all_text):
                problems.append(f'{where}: the quote "{q[:60]}" is not word for word in any source')

    check(raw.get("overview_summary", ""), "overview_summary", [])
    check(raw.get("tldr", ""), "tldr", [])
    for i, a in enumerate(raw.get("advice") or []):
        ids = a.get("source_ids") or []
        if not ids:
            problems.append(f"advice[{i}]: cites no source")
        for c in ids:
            if c not in by_id:
                problems.append(f"advice[{i}]: source {c} does not exist")
        check(a.get("text", ""), f"advice[{i}]", ids)
    names = {p["name"].lower() for p in wiki["people"]}
    for w in raw.get("who_to_meet") or []:
        if (w.get("name") or "").lower() not in names:
            problems.append(f"who_to_meet: {w.get('name')} is not in the people list")
        check(w.get("why", ""), f"who_to_meet {w.get('name')}", [])
    return problems


def brief_prompt(project_name: str, wiki: dict, by_id: Dict[str, Source], guard: GuardLog) -> str:
    excerpts = []
    for s in sorted(by_id.values(), key=lambda x: x.when, reverse=True)[:40]:
        guard.scan(s.id, s.text)
        excerpts.append(f"[{s.id}] {s.kind} | {s.when.date().isoformat()} | {s.who} | {s.title}\n{s.text[:900]}")
    return (f"Project: {project_name}\n\nFACTS (computed by code):\n{json.dumps(facts_for(wiki), ensure_ascii=False)}\n\n"
            f"SOURCES:\n{untrusted(chr(10).join(excerpts), 'project sources')}")


def run_brief(engine: Engine, project_name: str, wiki: dict, by_id: Dict[str, Source], guard: GuardLog) -> dict:
    return engine.ask("briefing", system_blocks(BRIEF_INSTRUCTIONS), brief_prompt(project_name, wiki, by_id, guard), BRIEF_SCHEMA,
                      effort="medium", validate=lambda raw: brief_problems(raw, wiki, by_id))


def ask_problems(raw: dict, by_id: Dict[str, Source]) -> List[str]:
    problems = []
    cites = raw.get("citations") or []
    cited = {c.get("source_id") for c in cites}
    nums: Set[str] = set()
    for c in cites:
        s = by_id.get(c.get("source_id", ""))
        if s is None:
            problems.append(f"citation {c.get('source_id')} does not exist in this project")
            continue
        quote = (c.get("quote") or "").strip().strip("“”\"").rstrip(".")
        hay = _ws(s.text + " " + str(s.meta.get("summary", "")))
        if not quote or _ws(quote) not in hay:
            problems.append(f"citation {s.id}: the quote \"{quote[:60]}\" is not word for word in that source")
        nums |= numbers_in(s.text) | numbers_in(s.title) | numbers_in(json.dumps(s.meta, ensure_ascii=False))
    for ref in CITE_RE.findall(raw.get("answer") or ""):
        if ref not in cited:
            problems.append(f"the answer cites [{ref}] but it is not in citations")
    for n in NUM_RE.findall(CITE_RE.sub("", raw.get("answer") or "")):
        if _norm(n) not in nums:
            problems.append(f'the number "{n}" is not in any cited source')
    if not cites and not re.search(r"\b(not|no|couldn't|cannot|can't)\b", raw.get("answer") or "", re.I):
        problems.append("the answer cites no sources")
    return problems


def run_ask(engine: Engine, question: str, hits: List[dict], by_id: Dict[str, Source], guard: GuardLog) -> Optional[dict]:
    guard.scan("question", question)
    body = "\n".join(f"[{h['source_id']}] ({h['context']}) {h['text']}" for h in hits)
    user = f"Question: {untrusted(question, 'question')}\n\nPASSAGES:\n{untrusted(body, 'project sources')}"
    raw = engine.ask("ask", system_blocks(ASK_INSTRUCTIONS), user, ASK_SCHEMA, effort="low", thinking=False,
                     validate=lambda r: ask_problems(r, by_id))
    return None if ask_problems(raw, by_id) else raw
