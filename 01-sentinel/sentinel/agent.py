"""Claude in Sentinel: the briefing agent, per-client sentiment reads and Ask Sentinel. All calls go through Engine.

1. Briefing agent (effort high). Claude calls Sentinel's own read-only look-ups (list_clients, client_overview,
   search, get_item, candidate_actions), then returns the top actions. It may reorder and reword the
   deterministic candidates, never invent one: every action must name a real candidate, cite evidence that
   exists for that client, quote it word for word, and use only numbers and dates found in the evidence or
   the candidate list. A failing answer is re-run once with the exact problems; if it still fails, the
   deterministic ranked list is used.
2. Sentiment reads (effort medium, one per client, Message Batches with --batch): tone -2..+2 and escalation
   quotes, each quote checked against the cited message; the engine's repair loop re-asks once.
3. Ask Sentinel (effort medium): the same tools, an answer with [evidence-id] citations that must all exist;
   repaired once, otherwise (or without a key) a keyword search over the evidence answers instead.

All third-party text reaches Claude wrapped by untrusted() and is scanned by GuardLog when it is read in.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .claude_engine import PROMPT_VERSION, CallRecord, Engine, Tool, system_blocks, untrusted
from .detect import CATEGORIES, Health
from .env import ensure_private_dir, write_private_bytes
from .models import Dataset, Evidence, iso, short_day
from .rank import Ranked

CITE_RE = re.compile(r"\[([A-Z]{2}-[0-9a-f]{8})\]")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|"
                      r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_NUM_RE = re.compile(r"(?<![\w-])\$?\d[\d,]*(?:\.\d+)?(?![\w-])")
DONE_CLAIM = re.compile(r"\b(already (been )?(done|replied|sent|resolved|fixed|handled|answered|closed|paid|sorted)|"
                        r"(has|have) been (resolved|handled|answered|paid|sorted)|no (action|reply|response) (is )?needed)\b", re.I)
UNSUPPORTED_COMPLETENESS_CLAIM = re.compile(
    r"\b(?:with|has|have|including)\s+(?:an?\s+)?(?:owner|date|deadline)\s+and\s+(?:an?\s+)?(?:owner|date|deadline)\s+for\s+(?:each|every|all)\s+(?:step|task|item)s?\b",
    re.I,
)

BRIEFING_SYSTEM = """You are Sentinel, a chief-of-staff for a consultant at an agency who juggles many clients. Your job is the opposite of more information: one short ranked list of next steps for today.

You get a deterministic list of candidate actions, each with an id, client, category, evidence ids, an effort estimate and a score. Use the tools to check the evidence behind the candidates that matter (get_item, client_overview, search), then return the top actions.

Rules:
- One action per job. Several candidates are often the same job: an unanswered email, a Slack chase about it and a "relationship is slipping" call with the same person are one job, and so are a sprint ending and the overdue tickets in it. Return one action for the job, cite the evidence of the candidates it covers, and leave the others out.
- Every action must be one of the candidates: give its candidate_id and the same client. You may reorder candidates (explain nothing about the reordering) and rewrite their title, why and draft. Never invent an action, a fact, a person, a number or a date.
- title: imperative, at most 12 words, concrete (who and what).
- why: one sentence on why it matters today, from the evidence.
- evidence_ids: the ids of the evidence the action rests on (at least one), all for that client.
- quote: the most telling sentence from one cited evidence item, copied word for word (at most 30 words), or "" if none helps.
- draft: a short, ready-to-send reply, message or agenda the person can copy. Plain, warm, specific. No placeholders for facts you do not have.
- Do not promise a complete plan, owner, date, deadline, approval or outcome unless you state the supporting specifics in the draft and they are in the evidence.
- Use only numbers and dates that appear in the evidence or the candidate list.
- Never say something is already done, replied to or resolved unless the evidence says so.
- summary: one sentence for the whole day, naming the most important client.
- Order by what the person should do first. Relationship risk with a valuable client usually beats admin."""

SENTIMENT_SYSTEM = """You read one client's recent messages to an agency and judge the relationship.

Messages are labelled CLIENT or TEAM, with an evidence id in square brackets. Judge mainly the client's own words. Short or busy writing is not negative on its own.

Return:
- tone: -2 (hostile or very unhappy) to +2 (warm), for the most recent week.
- tone_reason: one sentence.
- headline: one sentence on the state of the relationship.
- escalations: client sentences that raise the stakes (unhappy with quality or speed, involving senior people, questioning value, threatening to pause, end or not renew, comparing to other vendors). For each, the evidence_id and the sentence copied word for word (at most 30 words). An empty list is a good answer when nothing is wrong."""

ASK_SYSTEM = """You are Sentinel, answering a consultant's question about their clients from the data in their connected systems.

Use the tools to look things up (search, get_item, client_overview, candidate_actions, list_clients). Answer in two to five plain sentences. Cite the evidence behind every fact with its id in square brackets, for example [SL-1a2b3c4d], and list the same ids in citations. Only cite ids the tools returned. If the data does not answer the question, say so plainly."""

ACTION_ITEM = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "candidate_id": {"type": "string"}, "title": {"type": "string"}, "client": {"type": "string"},
        "category": {"type": "string", "enum": list(CATEGORIES)}, "why": {"type": "string"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}}, "quote": {"type": "string"},
        "est_minutes": {"type": "integer"}, "draft": {"type": "string"},
    },
    "required": ["candidate_id", "title", "client", "category", "why", "evidence_ids", "quote", "est_minutes", "draft"],
}
BRIEFING_SCHEMA = {"type": "object", "additionalProperties": False,
                   "properties": {"summary": {"type": "string"}, "actions": {"type": "array", "items": ACTION_ITEM}},
                   "required": ["summary", "actions"]}
SENTIMENT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "tone": {"type": "integer", "enum": [-2, -1, 0, 1, 2]}, "tone_reason": {"type": "string"}, "headline": {"type": "string"},
        "escalations": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                   "properties": {"evidence_id": {"type": "string"}, "quote": {"type": "string"}},
                                                   "required": ["evidence_id", "quote"]}},
    },
    "required": ["tone", "tone_reason", "headline", "escalations"],
}
ASK_SCHEMA = {"type": "object", "additionalProperties": False,
              "properties": {"answer": {"type": "string"}, "citations": {"type": "array", "items": {"type": "string"}}},
              "required": ["answer", "citations"]}


@dataclass
class Context:
    """What the tools and validators see for one refresh."""

    ds: Dataset
    health: Dict[str, Health]
    ranked: List[Ranked]
    now: datetime
    user_name: str = ""
    seen: List[str] = field(default_factory=list)  # evidence ids the tools returned (for Ask)

    def candidate(self, cid: str) -> Optional[Ranked]:
        return next((r for r in self.ranked if r.cand.id == cid), None)


def norm(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("…", "...")
    return re.sub(r"\s+", " ", text).strip().lower().strip(" .\"'")


# ----------------------------------------------------------------------------- tools (read-only)


def _ev_brief(ev: Evidence) -> dict:
    return {"id": ev.id, "source": ev.source, "client": ev.client, "when": iso(ev.when), "who": ev.who,
            "excerpt": untrusted(ev.excerpt, ev.id)}


def make_tools(ctx: Context) -> List[Tool]:
    ds = ctx.ds

    def note(ids: List[str]) -> None:
        ctx.seen.extend(i for i in ids if i not in ctx.seen)

    def list_clients() -> List[dict]:
        out = []
        for c in ds.clients:
            h = ctx.health.get(c.name)
            out.append({"client": c.name, "prospect": c.prospect, "monthly_value": c.monthly_value, "lead": c.lead,
                        "health": h.health if h else None, "status": h.status if h else None, "change": h.change if h else None,
                        "open_actions": sum(1 for r in ctx.ranked if r.cand.client == c.name)})
        return out

    def client_overview(client: str) -> dict:
        c = ds.client(client)
        if c is None:
            raise ValueError(f"unknown client {client!r}; call list_clients")
        h = ctx.health.get(c.name)
        msgs = sorted((m for m in ds.messages if m.client == c.name), key=lambda m: m.when, reverse=True)[:12]
        ids = [ds.by_ref[m.id] for m in msgs if m.id in ds.by_ref]
        tasks = [ds.by_ref[t.id] for t in ds.tasks if t.client == c.name and not t.done and t.id in ds.by_ref][:15]
        deals = [ds.by_ref[d.id] for d in ds.deals if d.client == c.name and d.id in ds.by_ref]
        note(ids + tasks + deals)
        return {"client": c.name, "monthly_value": c.monthly_value, "lead": c.lead, "renewal_date": iso(c.renewal_date),
                "health": h.health if h else None, "status": h.status if h else None, "trend_oldest_first": h.trend if h else [],
                "health_reasons": h.reasons if h else [], "recent_messages": [_ev_brief(ds.evidence[i]) for i in ids],
                "open_work": [_ev_brief(ds.evidence[i]) for i in tasks], "deals": [_ev_brief(ds.evidence[i]) for i in deals],
                "candidate_ids": [r.cand.id for r in ctx.ranked if r.cand.client == c.name]}

    def search(query: str, source: str) -> List[dict]:
        hits = keyword_search(ds, query, source=source, limit=8)
        note([e.id for e in hits])
        return [_ev_brief(e) for e in hits]

    def get_item(id: str) -> dict:  # noqa: A002 - the tool's argument name
        ev = ds.evidence.get(id.strip("[] "))
        if ev is None:
            raise ValueError(f"no evidence with id {id!r}")
        note([ev.id])
        return {"id": ev.id, "source": ev.source, "client": ev.client, "when": iso(ev.when), "who": ev.who, "url": ev.url,
                "text": untrusted(ev.full, ev.id)}

    def candidate_actions(client: str) -> List[dict]:
        rows = [r for r in ctx.ranked if not client or r.cand.client.lower() == client.strip().lower()]
        return [candidate_row(r, i) for i, r in enumerate(ctx.ranked, 1) if r in rows]

    sources = ["", "Slack", "Email", "Jira", "Salesforce", "HubSpot", "File drop", "Plugin"]
    return [
        Tool("list_clients", "Every client with health 0-100, status, change and how many candidate actions it has.", {}, list_clients),
        Tool("client_overview", "One client's health, reasons, recent messages, open work, deals and candidate action ids.",
             {"client": {"type": "string", "description": "Client name"}}, client_overview),
        Tool("search", "Keyword search over all evidence (messages, tickets, deals). source may be '' for all.",
             {"query": {"type": "string"}, "source": {"type": "string", "enum": sources}}, search),
        Tool("get_item", "The full text of one evidence item by id, for example SL-1a2b3c4d.", {"id": {"type": "string"}}, get_item),
        Tool("candidate_actions", "The deterministic ranked candidate actions, for one client or all ('' for all).",
             {"client": {"type": "string"}}, candidate_actions),
    ]


def candidate_row(r: Ranked, rank: int) -> dict:
    c = r.cand
    return {"rank": rank, "candidate_id": c.id, "client": c.client, "category": c.category, "title": c.title, "why": c.why,
            "evidence_ids": c.evidence_ids, "est_minutes": c.est_minutes, "score": r.score}


def keyword_search(ds: Dataset, query: str, source: str = "", limit: int = 5, client: str = "") -> List[Evidence]:
    words = [w for w in re.findall(r"[a-z0-9&']+", (query or "").lower()) if len(w) > 2 and w not in _STOP]
    if not words:
        return []
    scored = []
    for ev in ds.evidence.values():
        if source and ev.source != source:
            continue
        if client and ev.client != client:
            continue
        hay = f"{ev.client} {ev.who} {ev.full}".lower()
        n = sum(hay.count(w) for w in words) + sum(3 for w in words if w in ev.client.lower())
        if n:
            scored.append((n, ev.when.isoformat() if ev.when else "", ev))
    scored.sort(key=lambda x: x[1], reverse=True)  # newest first among equal matches
    scored.sort(key=lambda x: -x[0])
    return [ev for _, _, ev in scored[:limit]]


_STOP = set("the and for with what who whom how why when are is was were did does has have had our your their about from that this "
            "any all can could should would there here into out over need needs today week me my we you they them it its of to in on "
            "at by an or not be been being do".split())


# ----------------------------------------------------------------------------- validators


def _nums(text: str) -> List[str]:
    out = []
    for m in _NUM_RE.finditer(text or ""):
        v = m.group(0).lstrip("$").replace(",", "")
        if v.endswith(".0"):
            v = v[:-2]
        out.append(v)
    return out


def _dates(text: str) -> List[Tuple[int, int]]:
    out = []
    for m in _DATE_RE.finditer(text or ""):
        if m.group(1):
            out.append((int(m.group(2)), int(m.group(3))))
        elif m.group(4):
            out.append((MONTHS.index(m.group(5).lower()[:3]) + 1, int(m.group(4))))
        else:
            out.append((MONTHS.index(m.group(6).lower()[:3]) + 1, int(m.group(7))))
    return out


def _strip_dates(text: str) -> str:
    return _DATE_RE.sub(" ", text or "")


def allowed_facts(ctx: Context) -> Tuple[set, set]:
    """Numbers and (month, day) dates Claude may use: those in the evidence and the candidate list."""
    corpus = [ev.full for ev in ctx.ds.evidence.values()]
    for r in ctx.ranked:
        c = r.cand
        corpus += [c.title, c.why, c.draft, c.urgency_reason, str(c.est_minutes), f"{r.score:g}"]
    for name, h in ctx.health.items():
        corpus += [str(h.health), f"{h.change:g}", " ".join(str(x) for x in h.trend)]
    for c in ctx.ds.clients:
        corpus += [c.name, f"{c.monthly_value:,.0f}" if c.monthly_value else ""]
    for d in ctx.ds.deals:
        corpus += [f"{d.amount:,.0f}" if d.amount else ""]
    corpus.append(ctx.now.date().isoformat())
    text = "\n".join(corpus)
    dates = set(_dates(text))
    for ev in ctx.ds.evidence.values():
        if ev.when:
            dates.add((ev.when.month, ev.when.day))
    for k in range(0, 15):  # weekday-relative wording in drafts ("by Friday 14 Nov") stays within two weeks of today
        d = ctx.now.date() + timedelta(days=k)
        dates.add((d.month, d.day))
    nums = set(_nums(_strip_dates(text))) | set(_nums(text))
    nums |= {"1", "2", "15", "30"}  # "one", "two", "a 15-minute call", "30 minutes": harmless scheduling numbers
    return nums, dates


def briefing_problems(raw: dict, ctx: Context) -> List[str]:
    out: List[str] = []
    nums, dates = allowed_facts(ctx)
    actions = raw.get("actions") or []
    if not actions and ctx.ranked:
        out.append("actions is empty, but there are candidate actions; return the most important ones.")
    seen = set()

    def facts(where: str, text: str) -> None:
        for n in _nums(_strip_dates(text)):
            if n not in nums:
                out.append(f'{where}: the number "{n}" is not in the evidence or the candidate list.')
        for m, d in _dates(text):
            if (m, d) not in dates:
                out.append(f"{where}: the date {MONTHS[m - 1].title()} {d} is not in the evidence or the candidate list.")

    facts("summary", raw.get("summary", ""))
    for i, a in enumerate(actions, 1):
        where = f"action {i} ({a.get('candidate_id', '?')})"
        r = ctx.candidate(a.get("candidate_id", ""))
        if r is None:
            out.append(f"{where}: candidate_id is not one of the candidate actions. Actions must come from the candidate list.")
            continue
        if r.cand.id in seen:
            out.append(f"{where}: this candidate appears twice.")
        seen.add(r.cand.id)
        if ctx.ds.client(a.get("client", "")) is None or a.get("client", "").strip().lower() != r.cand.client.lower():
            out.append(f'{where}: client "{a.get("client", "")}" must be "{r.cand.client}".')
        ids = [str(x).strip("[] ") for x in a.get("evidence_ids") or []]
        if not ids:
            out.append(f"{where}: no evidence_ids. Every action needs at least one.")
        for eid in ids:
            ev = ctx.ds.evidence.get(eid)
            if ev is None:
                out.append(f"{where}: evidence id {eid} does not exist.")
            elif ev.client != r.cand.client:
                out.append(f"{where}: evidence {eid} belongs to {ev.client}, not {r.cand.client}.")
        quote = a.get("quote", "")
        if quote and len(norm(quote)) >= 4:
            if not any(norm(quote) in norm(ctx.ds.evidence[e].full) for e in ids if e in ctx.ds.evidence):
                out.append(f'{where}: the quote "{quote[:80]}" is not word for word in the cited evidence.')
        if len((a.get("title") or "").split()) > 12:
            out.append(f"{where}: the title has more than 12 words.")
        cited = " ".join(ctx.ds.evidence[e].full for e in ids if e in ctx.ds.evidence)
        for part in ("title", "why", "draft"):
            text = a.get(part, "") or ""
            facts(f"{where} {part}", text)
            claim = DONE_CLAIM.search(text)
            if claim and claim.group(0).lower() not in cited.lower():
                out.append(f'{where} {part}: says "{claim.group(0)}", but no evidence shows that. Do not claim work is done.')
            completeness = UNSUPPORTED_COMPLETENESS_CLAIM.search(text)
            if completeness:
                out.append(f'{where} {part}: promises "{completeness.group(0)}" without stating the supporting specifics. Do not make blanket plan, owner or date commitments.')
    return out


def ask_problems(raw: dict, ctx: Context) -> List[str]:
    out = []
    answer = raw.get("answer", "")
    ids = set(CITE_RE.findall(answer)) | {str(x).strip("[] ") for x in raw.get("citations") or []}
    for eid in sorted(ids):
        if eid not in ctx.ds.evidence:
            out.append(f"citation [{eid}] does not exist. Cite only ids returned by the tools.")
    if not ids and ctx.ds.evidence and not re.search(r"\b(no|not|nothing|couldn't|could not|can't)\b", answer, re.I):
        out.append("the answer cites no evidence. Cite the evidence ids behind each fact.")
    return out


def sentiment_problems(raw: dict, ids: Dict[str, Evidence]) -> List[str]:
    out = []
    for e in raw.get("escalations") or []:
        ev = ids.get(str(e.get("evidence_id", "")).strip("[] "))
        if ev is None:
            out.append(f"escalation evidence_id {e.get('evidence_id')} is not one of this client's messages.")
        elif norm(e.get("quote", "")) not in norm(ev.full) or len(norm(e.get("quote", ""))) < 4:
            out.append(f'the escalation quote "{e.get("quote", "")[:80]}" is not word for word in {ev.id}.')
    return out


# ----------------------------------------------------------------------------- the passes


def _shared_context(ctx: Context) -> str:
    lines = [f"Today is {ctx.now:%A} {ctx.now.date().isoformat()}. The person is {ctx.user_name or 'the account lead'}.", "", "CLIENTS"]
    for c in ctx.ds.clients:
        h = ctx.health.get(c.name)
        lines.append(f"- {c.name}{' (prospect)' if c.prospect else ''}: health {h.health if h else '?'} ({h.status if h else '?'}), "
                     f"change {h.change:+g}" if h else f"- {c.name}")
    lines += ["", "CANDIDATE ACTIONS (ranked by the deterministic score)"]
    for i, r in enumerate(ctx.ranked, 1):
        row = candidate_row(r, i)
        lines.append(json.dumps(row, ensure_ascii=False))
    return untrusted("\n".join(lines), "candidate actions and client list")


def run_briefing(engine: Engine, ctx: Context, top_n: int, cache_dir=None) -> Tuple[dict, List[dict], List[str], bool]:
    """Returns (answer, tool trace, problems still left, repaired)."""
    system = system_blocks(BRIEFING_SYSTEM, shared=_shared_context(ctx))
    user = (f"Brief {ctx.user_name or 'me'} for today. Check the evidence behind the leading candidates with the tools, then return "
            f"at most {min(top_n, len(ctx.ranked))} actions for today, one per job, in the order to do them.")
    key = hashlib.sha256(json.dumps([PROMPT_VERSION, engine.model, system, user], sort_keys=True).encode()).hexdigest()
    path = cache_dir / f"briefing-{key}.json" if cache_dir else None
    if path is not None and path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if not briefing_problems(saved["answer"], ctx):
                engine.telemetry.add(CallRecord("briefing", engine.model, from_cache=True))
                return saved["answer"], saved.get("trace", []), [], False
        except (OSError, ValueError, KeyError):
            pass
    tools = make_tools(ctx)
    raw, trace = engine.agent("briefing", system, user, tools, BRIEFING_SCHEMA, effort="high", max_turns=8)
    problems = briefing_problems(raw, ctx)
    repaired = False
    if problems:
        again = (user + "\n\nYour previous answer was:\n" + json.dumps(raw, ensure_ascii=False) + "\n\nIt failed these automatic checks:\n"
                 + "\n".join(f"- {p}" for p in problems[:40]) + "\n\nLook the evidence up again with the tools if you need to, then return "
                 "the complete answer. Use only candidates from the list, and only facts in the evidence.")
        raw, trace2 = engine.agent("briefing", system, again, tools, BRIEFING_SCHEMA, effort="high", max_turns=8)
        engine.telemetry.calls[-1].repaired = True
        trace += trace2
        repaired = True
        problems = briefing_problems(raw, ctx)
    if not problems and path is not None:
        ensure_private_dir(path.parent)
        write_private_bytes(path, json.dumps({"answer": raw, "trace": trace}, ensure_ascii=False).encode("utf-8"))
    return raw, trace, problems, repaired


def sentiment_jobs(ctx: Context, days: int = 28) -> Dict[str, Tuple[str, Dict[str, Evidence]]]:
    """{client: (prompt, {evidence id: evidence})} for clients with messages in the last `days`."""
    out = {}
    since = ctx.now - timedelta(days=days)
    for c in ctx.ds.clients:
        msgs = sorted((m for m in ctx.ds.messages if m.client == c.name and m.when >= since), key=lambda m: m.when)
        if not any(m.side == "client" for m in msgs):
            continue
        ids: Dict[str, Evidence] = {}
        lines = [f"Client: {c.name}. Today is {ctx.now.date().isoformat()}.", ""]
        for m in msgs:
            eid = ctx.ds.by_ref.get(m.id)
            if not eid:
                continue
            ids[eid] = ctx.ds.evidence[eid]
            lines.append(f"[{eid}] {m.when:%Y-%m-%d} | {m.source.upper()} | {m.side.upper()} | {m.sender}\n{ctx.ds.evidence[eid].full}\n")
        out[c.name] = (untrusted("\n".join(lines), f"messages for {c.name}"), ids)
    return out


def run_sentiment(engine: Engine, jobs: Dict[str, Tuple[str, Dict[str, Evidence]]], batch: bool) -> Dict[str, object]:
    system = system_blocks(SENTIMENT_SYSTEM)
    work = [(name, system, text) for name, (text, _) in jobs.items()]
    check = lambda name, raw: sentiment_problems(raw, jobs[name][1])
    return engine.ask_many("sentiment", work, SENTIMENT_SCHEMA, effort="medium", batch=batch, validate=check)


def verified_escalations(raw: dict, ids: Dict[str, Evidence]) -> List[Tuple[str, str]]:
    return [(str(e.get("evidence_id")).strip("[] "), e.get("quote", "")) for e in raw.get("escalations") or []
            if not sentiment_problems({"escalations": [e]}, ids)]


def run_ask(engine: Engine, ctx: Context, question: str) -> Tuple[dict, List[dict], List[str]]:
    system = system_blocks(ASK_SYSTEM, shared=f"Today is {ctx.now:%A} {ctx.now.date().isoformat()}.")
    user = "Question: " + untrusted(question, "question from the user")
    tools = make_tools(ctx)
    raw, trace = engine.agent("ask", system, user, tools, ASK_SCHEMA, effort="medium", max_turns=6)
    problems = ask_problems(raw, ctx)
    if problems:
        again = (user + "\n\nYour previous answer was:\n" + json.dumps(raw, ensure_ascii=False) + "\n\nIt failed these automatic checks:\n"
                 + "\n".join(f"- {p}" for p in problems) + "\n\nReturn the complete answer again, citing only ids the tools returned.")
        raw, more = engine.agent("ask", system, again, tools, ASK_SCHEMA, effort="medium", max_turns=6)
        engine.telemetry.calls[-1].repaired = True
        trace += more
        problems = ask_problems(raw, ctx)
    return raw, trace, problems


def search_answer(ds: Dataset, question: str, lead: str) -> dict:
    hits = keyword_search(ds, question, limit=5)
    if not hits:
        return {"answer": lead + " Nothing in your connected systems matches those words.", "citations": []}
    lines = [lead]
    for ev in hits:
        lines.append(f"[{ev.id}] {ev.client}, {ev.who}, {short_day(ev.when) if ev.when else 'undated'}: {ev.excerpt}")
    return {"answer": "\n".join(lines), "citations": [e.id for e in hits]}
