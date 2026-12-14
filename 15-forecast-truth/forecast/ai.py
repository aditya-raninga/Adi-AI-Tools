"""What Claude does in Forecast Truth, and the checks every answer must pass.

Code computes every probability, forecast number and stall flag (truth.py). Claude:
  - per open deal in the period (and every stalled deal): a short deal read, the risks tied to logged buyer activity with
    word-for-word quotes, the next action, and for stalled deals a revive email to one of the deal's own buyer contacts;
  - once per run: forecast call notes, each point tied to a deal id.
  - Ask: an agent loop over read-only tools, answers citing deal ids.
Checks: activity ids must exist and belong to the deal, quotes must be word for word, the revive email must go to one of
the deal's contacts, deal ids must exist, and every number and month-day date must appear in the facts or the activity.
One repair round, then the rule-based version.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .models import Dataset
from .truth import View, deal_facts

S = {"type": "string"}


def _obj(props: Dict[str, dict]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


DEAL_SCHEMA = _obj({"read": S, "risks": {"type": "array", "items": _obj({"text": S, "activity_id": S, "quote": S})}, "next_action": S,
                    "revive": _obj({"to": S, "subject": S, "body": S})})
NOTES_SCHEMA = _obj({"headline": S, "points": {"type": "array", "items": _obj({"text": S, "deal_id": S})}})
ASK_SCHEMA = _obj({"answer": S, "deal_ids": {"type": "array", "items": S}})

DEAL_SYSTEM = """You are a sales-forecast analyst for a small agency's owner. For one open deal you get the facts the agency's own code computed (claimed versus evidence-based probability, the warning signs with their multipliers) and the logged activity with the buyer.

Write:
- read: two plain sentences: why the real probability differs from the claimed one, and what would change it.
- risks: up to three, most serious first; each with the activity_id of the logged activity that shows it and a quote copied word for word from it (at most 25 words). Use only ids given.
- next_action: one specific action for the deal owner this week.
- revive: only if the facts say the deal is stalled: a short, human email to one buyer contact (to = one of the buyer contact emails listed) that re-opens the conversation with something useful, no guilt-tripping, no discounts, no invented dates. Plain text, signed by the owner's first name. If the deal is not stalled, use "" for to, subject and body.

Use only numbers and dates that appear in the facts or the activity. Never change the probabilities: they are computed by code."""

NOTES_SYSTEM = """You prepare the forecast call notes for an agency owner from the computed forecast below. headline: one sentence comparing the rep call with the evidence-based forecast (and the target if set). points: three to five short points, each about one deal (deal_id from the list) that most changes the number, saying what to ask the owner in the call. Use only numbers in the facts."""

ASK_SYSTEM = """You answer questions about the agency's sales pipeline and forecast. Use the tools before answering. At most five plain sentences. List the id of every deal you rely on in deal_ids. Use only numbers from the tool results."""

NUM = re.compile(r"(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?%?")
MONTH_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})\b")


def _nums(text: str) -> List[str]:
    out = []
    for m in NUM.finditer(text or ""):
        try:
            out.append(f"{float(m.group(0).strip('$%').replace(',', '')):g}")
        except ValueError:
            pass
    return out


def _dates(text: str) -> List[str]:
    return [f"{m.group(1)[:3].lower()} {int(m.group(2))}" for m in MONTH_DAY.finditer(text or "")]


def _norm(t: str) -> str:
    t = (t or "").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip().lower()


def _check_text(where: str, text: str, corpus: str, problems: List[str]) -> None:
    allowed, dates = set(_nums(corpus)), set(_dates(corpus))
    bad = sorted({n for n in _nums(text) if n not in allowed})
    if bad:
        problems.append(f"{where}: the number(s) {', '.join(bad)} do not appear in the facts or activity")
    bad_d = sorted({x for x in _dates(text) if x not in dates})
    if bad_d:
        problems.append(f"{where}: the date(s) {', '.join(bad_d)} do not appear in the facts or activity")


def deal_corpus(v: View, ds: Dataset, facts: str) -> str:
    return facts + "\n" + "\n".join(f"{a.subject} {a.text} {a.when:%b %d, %Y}" for a in ds.activities_of(v.deal.id))


def deal_problems(raw: dict, v: View, ds: Dataset, facts: str) -> List[str]:
    if not isinstance(raw, dict):
        return ["the answer is not an object"]
    problems: List[str] = []
    corpus = deal_corpus(v, ds, facts)
    for i, r in enumerate(raw.get("risks") or []):
        a = ds.activity(r.get("activity_id", ""))
        if a is None:
            problems.append(f"risks[{i}]: activity_id '{r.get('activity_id')}' does not exist")
        elif a.deal != v.deal.id:
            problems.append(f"risks[{i}]: activity {a.id} belongs to another deal")
        elif not _norm(r.get("quote", "")).strip('"') or _norm(r.get("quote", "")).strip('"') not in _norm(a.text):
            problems.append(f"risks[{i}]: the quote \"{r.get('quote', '')[:80]}\" is not word for word in {a.id}")
    rv = raw.get("revive") or {}
    if rv.get("body"):
        if not v.stalled:
            problems.append("revive: the deal is not stalled, so leave the revive email empty")
        if (rv.get("to") or "").lower() not in v.deal.contacts:
            problems.append(f"revive.to '{rv.get('to')}' is not one of this deal's buyer contacts")
    texts = {"read": raw.get("read", ""), "next_action": raw.get("next_action", ""), "revive.subject": rv.get("subject", ""), "revive.body": rv.get("body", "")}
    texts.update({f"risks[{i}].text": r.get("text", "") for i, r in enumerate(raw.get("risks") or [])})
    for where, text in texts.items():
        _check_text(where, text, corpus, problems)
    if not (raw.get("read") or "").strip():
        problems.append("read is empty")
    return problems


def notes_problems(raw: dict, ds: Dataset, facts: str) -> List[str]:
    problems: List[str] = []
    ids = {d.id for d in ds.deals}
    for i, p in enumerate(raw.get("points") or []):
        if p.get("deal_id") not in ids:
            problems.append(f"points[{i}]: deal_id '{p.get('deal_id')}' does not exist")
        _check_text(f"points[{i}]", p.get("text", ""), facts, problems)
    _check_text("headline", raw.get("headline", ""), facts, problems)
    if not (raw.get("headline") or "").strip():
        problems.append("headline is empty")
    return problems


def ask_problems(raw: dict, ds: Dataset, corpus: str) -> List[str]:
    problems: List[str] = []
    ids = {d.id for d in ds.deals}
    for x in raw.get("deal_ids") or []:
        if x not in ids:
            problems.append(f"deal id '{x}' does not exist")
    _check_text("answer", raw.get("answer", ""), corpus, problems)
    if not (raw.get("answer") or "").strip():
        problems.append("answer is empty")
    return problems


def deal_prompt(v: View, ds: Dataset, facts: str, guard: GuardLog, owner: str) -> str:
    lines = []
    for a in ds.activities_of(v.deal.id)[-40:]:
        guard.scan(f"{v.deal.name} {a.id}", a.text)
        lines.append(f"[{a.id}] {a.when:%b %d, %Y} {a.kind} {'from the buyer' if a.side == 'buyer' else 'from us'} ({a.who}): "
                     f"{a.subject + ': ' if a.subject else ''}{a.text}")
    return (f"Deal owner's first name: {(v.deal.owner or owner or '').split(' ')[0] or 'unknown'}\n\nFACTS (computed by code):\n{facts}\n\n"
            "LOGGED ACTIVITY (oldest first):\n" + untrusted("\n".join(lines) or "(none)", f"{v.deal.name} activity"))


def run_deals(engine: Engine, jobs: List[Tuple[View, str]], ds: Dataset, guard: GuardLog, owner: str, batch: bool = False) -> Dict[str, object]:
    by_id = {v.deal.id: (v, f) for v, f in jobs}
    system = system_blocks(DEAL_SYSTEM)
    reqs = [(v.deal.id, system, deal_prompt(v, ds, f, guard, owner)) for v, f in jobs]
    return engine.ask_many("deal", reqs, DEAL_SCHEMA, effort="medium", batch=batch,
                           validate=lambda did, raw: deal_problems(raw, by_id[did][0], ds, by_id[did][1]))


def run_notes(engine: Engine, ds: Dataset, facts: str) -> dict:
    return engine.ask("call-notes", system_blocks(NOTES_SYSTEM), facts, NOTES_SCHEMA, effort="medium",
                      validate=lambda raw: notes_problems(raw, ds, facts))


def fallback_deal(v: View, ds: Dataset, owner: str) -> dict:
    d = v.deal
    worst = sorted(v.signals, key=lambda x: x.mult)
    read = (f"Claimed at {v.claimed:.0%}, but the evidence puts it at {v.real:.0%}." if v.real < v.claimed - 0.05
            else f"The evidence supports roughly the claimed {v.claimed:.0%} (real {v.real:.0%}).")
    if worst:
        read += " Biggest drag: " + worst[0].detail
    risks = []
    for x in worst:
        a = ds.activity(x.evidence[0]) if x.evidence else None
        if a and a.text:
            risks.append({"text": x.label, "activity_id": a.id, "quote": re.split(r"(?<=[.!?])\s+", a.text.strip())[0][:200]})
    action = {"silent": "Re-open the conversation with something useful, then ask for a dated next step.",
              "slipped": "Ask the buyer what has to be true to sign, and agree the real date.",
              "people": "Get a second buyer person involved, ideally the budget holder.",
              "next_step": "Agree one specific, dated next step with the buyer.",
              "stuck": "Find out what is blocking the stage move and remove it.",
              "past_close": "Reset the close date with the buyer, or move the deal out of this period."}.get(worst[0].key if worst else "", "Keep the next step on track.")
    rv = {"to": "", "subject": "", "body": ""}
    if v.stalled and d.contacts:
        last = next((a for a in reversed(ds.activities_of(d.id)) if a.side == "buyer"), None)
        first = (last.who.split(" ")[0] if last and last.who else "there")
        to = next((c for c in d.contacts if c.startswith(first.lower())), d.contacts[0])
        sign = (d.owner or owner or "").split(" ")[0]
        rv = {"to": to, "subject": f"{d.name}: a quick idea",
              "body": f"Hi {first},\n\nI was thinking about {d.name} and had one idea that could make the first phase smaller and quicker to start. "
                      f"Would a short call be useful, or has the timing changed on your side? Either answer is fine.\n\nBest,\n{sign}"}
    return {"read": read, "risks": risks[:3], "next_action": action, "revive": rv}


def fallback_notes(r: dict, views: List[View], target: float) -> dict:
    gap = r["commit_call"] - r["p50"]
    head = f"The commit call is ${r['commit_call']:,.0f}; the evidence says ${r['p50']:,.0f} (P50)" + (f" against a target of ${target:,.0f}." if target else ".")
    pts = []
    for v in sorted((v for v in views if v.status == "open" and v.category in ("commit", "best_case")), key=lambda v: -v.deal.amount * (v.claimed - v.real))[:4]:
        if v.signals:
            pts.append({"text": f"{v.deal.name}: {v.signals[0].detail}", "deal_id": v.deal.id})
    return {"headline": head if gap else head, "points": pts}


def search(ds: Dataset, query: str) -> List[dict]:
    words = [w for w in re.findall(r"[a-z0-9']+", (query or "").lower()) if len(w) > 2]
    hits = []
    for d in ds.deals:
        hay = f"{d.name} {d.company} {d.owner} {d.stage} {d.next_step}".lower()
        acts = " ".join(a.text.lower() for a in ds.activities_of(d.id))
        sc = sum(2 for w in words if w in hay) + sum(1 for w in words if w in acts)
        if sc:
            hits.append((sc, d))
    hits.sort(key=lambda x: (-x[0], -x[1].amount))
    return [{"id": d.id, "name": d.name, "company": d.company, "owner": d.owner, "stage": d.stage, "amount": d.amount, "status": d.status} for _, d in hits]


def ask_tools(ds: Dataset, views: Dict[str, View], facts_for, portfolio: str) -> List[Tool]:
    def forecast_summary() -> dict:
        return {"facts": portfolio}

    def get_deal(deal: str) -> dict:
        d = ds.deal(deal)
        if d is None or d.id not in views:
            raise ValueError(f"no deal matching '{deal}'")
        return {"facts": facts_for(views[d.id]), "activity": [a.api() for a in ds.activities_of(d.id)[-10:]]}

    def search_deals(query: str) -> list:
        return search(ds, query)[:8]

    return [Tool("forecast_summary", "The period forecast: won, rep calls, evidence-based P10/P50/P90 and every open deal.", {}, forecast_summary),
            Tool("get_deal", "One deal's computed facts and recent buyer activity.", {"deal": {"type": "string", "description": "Deal id or name"}}, get_deal),
            Tool("search_deals", "Search deals by words in their name, company, owner, stage, next step or activity.", {"query": {"type": "string"}}, search_deals)]


def run_ask(engine: Engine, ds: Dataset, views: Dict[str, View], facts_for, portfolio: str, question: str, guard: GuardLog):
    guard.scan("ask", question)
    answer, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), untrusted(question, "question"), ask_tools(ds, views, facts_for, portfolio),
                                 ASK_SCHEMA, effort="medium", max_turns=6)
    corpus = portfolio + "\n" + "\n".join(t["result"] for t in trace)
    return answer, trace, ask_problems(answer, ds, corpus)
