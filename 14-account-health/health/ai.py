"""What Claude does in Account Health, and the checks every answer must pass.

Code computes every score, alert and play candidate (scoring.py). Claude, per account:
  - writes a short health summary,
  - picks the risks that matter, each tied to one message by id with a word-for-word quote,
  - chooses one save play from the code's candidates and says why,
  - drafts an outreach email to one of the account's own contacts (never sent; it is a draft for you).
And for the Ask box, an agent loop with read-only tools answers questions with cited message ids.

Checks (validators): every event id must exist and belong to the account, every quote must appear word for word in
that message, the play must be one of the candidates, the draft must go to one of the account's contacts, and every
number and month-day date must appear in the facts or the messages. Failures go back to Claude once (the repair
loop); anything still failing is replaced by the rule-based version.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .models import Dataset
from .scoring import AccountResult, PLAYS, facts_text

S = {"type": "string"}


def _obj(props: Dict[str, dict]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


ACCOUNT_SCHEMA = _obj({
    "summary": S,
    "risks": {"type": "array", "items": _obj({"text": S, "event_id": S, "quote": S})},
    "play_id": S,
    "play_reason": S,
    "draft": _obj({"contact_id": S, "subject": S, "body": S}),
})

ASK_SCHEMA = _obj({"answer": S, "citations": {"type": "array", "items": S}})

ACCOUNT_SYSTEM = """You are the customer-success analyst for a small agency. For one client account you get the facts the agency's own code computed (health score, the account's own baseline, parts of the score, people, alerts and candidate save plays) and the recent messages with the client.

Write, for the account owner:
- summary: two or three plain sentences: how healthy the account is against its own normal, and the one thing that matters most this week.
- risks: up to three risks that matter, most serious first. Each has a short text, the event_id of the message that shows it, and a quote copied word for word from that message (at most 25 words). Use only ids from the messages given.
- play_id: the id of one candidate save play that fits best, or "" if no play is listed. play_reason: one sentence why.
- draft: a short, warm, specific email to one of the account's people (contact_id from the people list) that starts the chosen play. Plain text, no placeholders, signed by the account owner's first name if given. Never promise discounts or dates that are not in the facts.

Use only numbers and dates that appear in the facts or the messages. Do not invent people, events or figures. Never change the scores: they are computed by code."""

ASK_SYSTEM = """You answer questions about the agency's client accounts for the account owner. Use the tools to look up accounts and search the messages before answering. Answer in at most five plain sentences. Cite the id of every message you rely on in citations (ids look like E-0042 or S-...). Use only numbers that appear in the tool results. If the data does not answer the question, say so."""


# ----------------------------------------------------------------------------- checks

NUM = re.compile(r"(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?%?")
MONTH_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})\b")


def _nums(text: str) -> List[str]:
    out = []
    for m in NUM.finditer(text or ""):
        v = m.group(0).strip("$%").replace(",", "")
        try:
            f = float(v)
        except ValueError:
            continue
        out.append(f"{f:g}")
    return out


def _dates(text: str) -> List[str]:
    return [f"{m.group(1)[:3].lower()} {int(m.group(2))}" for m in MONTH_DAY.finditer(text or "")]


def _norm(text: str) -> str:
    t = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-")
    return re.sub(r"\s+", " ", t).strip().lower()


def source_corpus(r: AccountResult, ds: Dataset, now_text: str) -> str:
    texts = [facts_text(r), now_text] + [f"{e.subject} {e.text} {e.when:%b %d, %Y}" for e in ds.events_of(r.account.id)]
    return "\n".join(texts)


def account_problems(raw: dict, r: AccountResult, ds: Dataset, now_text: str) -> List[str]:
    problems: List[str] = []
    if not isinstance(raw, dict):
        return ["the answer is not an object"]
    aid = r.account.id
    corpus = source_corpus(r, ds, now_text)
    allowed_nums = set(_nums(corpus))
    allowed_dates = set(_dates(corpus))
    for i, risk in enumerate(raw.get("risks") or []):
        e = ds.event(risk.get("event_id", ""))
        if e is None:
            problems.append(f"risks[{i}]: event_id '{risk.get('event_id')}' does not exist")
            continue
        if e.account != aid:
            problems.append(f"risks[{i}]: event {e.id} belongs to another account")
            continue
        q = _norm(risk.get("quote", "")).strip('"')
        if not q or q not in _norm(e.text):
            problems.append(f"risks[{i}]: the quote \"{risk.get('quote', '')[:80]}\" is not word for word in {e.id}")
    pid = raw.get("play_id", "")
    candidates = [p["id"] for p in r.plays]
    if pid and pid not in candidates:
        problems.append(f"play_id '{pid}' is not one of the candidate plays ({', '.join(candidates) or 'none'})")
    if not pid and candidates:
        problems.append("play_id is empty but candidate plays were listed; choose one")
    d = raw.get("draft") or {}
    contacts = {c.id for c in ds.contacts_of(aid)}
    if d.get("body") and d.get("contact_id") not in contacts:
        problems.append(f"draft.contact_id '{d.get('contact_id')}' is not one of this account's people")
    texts = {"summary": raw.get("summary", ""), "play_reason": raw.get("play_reason", ""), "draft.subject": d.get("subject", ""),
             "draft.body": d.get("body", "")}
    texts.update({f"risks[{i}].text": x.get("text", "") for i, x in enumerate(raw.get("risks") or [])})
    for where, text in texts.items():
        bad = [n for n in _nums(text) if n not in allowed_nums]
        if bad:
            problems.append(f"{where}: the number(s) {', '.join(sorted(set(bad)))} do not appear in the facts or messages")
        bad_d = [x for x in _dates(text) if x not in allowed_dates]
        if bad_d:
            problems.append(f"{where}: the date(s) {', '.join(sorted(set(bad_d)))} do not appear in the facts or messages")
    if not (raw.get("summary") or "").strip():
        problems.append("summary is empty")
    return problems


def ask_problems(raw: dict, ds: Dataset, corpus: str) -> List[str]:
    problems = []
    cites = raw.get("citations") or []
    for c in cites:
        if ds.event(c) is None:
            problems.append(f"citation '{c}' is not a message id")
    allowed = set(_nums(corpus + "\n" + "\n".join(ds.event(c).text for c in cites if ds.event(c))))
    bad = [n for n in _nums(raw.get("answer", "")) if n not in allowed]
    if bad:
        problems.append(f"answer: the number(s) {', '.join(sorted(set(bad)))} do not appear in the data")
    if not (raw.get("answer") or "").strip():
        problems.append("answer is empty")
    return problems


# ----------------------------------------------------------------------------- prompts


def account_prompt(r: AccountResult, ds: Dataset, now_text: str, guard: GuardLog, owner: str) -> str:
    lines = []
    for e in ds.events_of(r.account.id)[-60:]:
        guard.scan(f"{r.account.name} {e.id}", e.text)
        lines.append(f"[{e.id}] {e.when:%b %d, %Y} {e.kind} from {e.who} ({e.side}"
                     + (f", contact {e.contact}" if e.contact else "") + f"): {e.subject + ': ' if e.subject else ''}{e.text}")
    return (f"{now_text}\nAccount owner's first name: {owner or 'unknown'}\n\nFACTS (computed by code):\n{facts_text(r)}\n\n"
            "MESSAGES (newest last):\n" + untrusted("\n".join(lines), f"{r.account.name} messages"))


def run_accounts(engine: Engine, results: List[AccountResult], ds: Dataset, now_text: str, guard: GuardLog, owner: str,
                 batch: bool = False) -> Dict[str, object]:
    by_id = {r.account.id: r for r in results}
    system = system_blocks(ACCOUNT_SYSTEM)
    jobs = [(r.account.id, system, account_prompt(r, ds, now_text, guard, owner)) for r in results]
    return engine.ask_many("account", jobs, ACCOUNT_SCHEMA, effort="medium", thinking=True, batch=batch,
                           validate=lambda aid, raw: account_problems(raw, by_id[aid], ds, now_text))


def fallback_account(r: AccountResult, ds: Dataset, owner: str) -> dict:
    """The rule-based version: used with no AI, or when Claude's answer fails the checks twice."""
    a = r.account
    if r.score is None:
        summary = f"{a.name} does not have enough recent data for a health score yet."
    else:
        rel = "" if r.change is None else f" ({r.change:+.0f} against its own baseline of {r.baseline:.0f})"
        summary = f"{a.name} is {r.status.lower()} at {r.score:.0f}/100{rel}."
        if r.alerts:
            summary += " Top issue: " + r.alerts[0].title + "."
    risks = []
    for al in r.alerts[:3]:
        e = next((ds.event(x) for x in al.evidence if ds.event(x)), None)
        if e is None:
            continue
        quote = re.split(r"(?<=[.!?])\s+", e.text.strip())[0][:200]
        risks.append({"text": al.title, "event_id": e.id, "quote": quote})
    play = r.plays[0] if r.plays else None
    people = sorted(r.people, key=lambda p: (not p.senior if play and play["id"] in ("exec-reconnect", "renewal-prep") else 0, -p.touches_30))
    to = next((p for p in people if not p.leaving), people[0] if people else None)
    first = to.name.split(" ")[0] if to else "there"
    body = ""
    subject = ""
    if play and to:
        subject = {"exec-reconnect": f"A quick review of our work with {a.name}", "multi-thread": "Widening the circle on our project",
                   "champion-handover": "Making sure the handover is smooth", "recovery-plan": "Our plan to put things right",
                   "billing-cleanup": "Quick check on open invoices", "renewal-prep": "Looking ahead to next term",
                   "re-engage": "Checking in"}.get(play["id"], "Checking in")
        body = (f"Hi {first},\n\n" + {
            "exec-reconnect": "It has been a while since we last caught up. Could we book 30 minutes to review what we have delivered and agree what matters most next quarter?",
            "multi-thread": "Who else on your side would benefit from seeing our progress? I would love to invite them to the next review.",
            "champion-handover": "Thank you for everything. Before you go, could we set up a short handover call with whoever will own the work next?",
            "recovery-plan": "You are right to be unhappy, and I am sorry. I will send a recovery plan with dates and owners, and I would like to walk you through it this week.",
            "billing-cleanup": "Could you check whether anything is holding up the open invoices? Happy to resend anything or fix any detail that is wrong.",
            "renewal-prep": "Your renewal is coming up, so I would like to share a short summary of results this term and hear what you want next.",
            "re-engage": "We have not heard from you in a little while. Is everything all right on your side, and is there anything we can make easier?",
        }.get(play["id"], "Checking in.") + f"\n\nBest,\n{owner or 'The team'}")
    return {"summary": summary, "risks": risks, "play_id": play["id"] if play else "",
            "play_reason": ("Triggered by: " + "; ".join(play["triggered_by"]) + ".") if play else "No save play needed right now.",
            "draft": {"contact_id": to.id if (to and body) else "", "subject": subject, "body": body}}


# ----------------------------------------------------------------------------- Ask


def ask_tools(ds: Dataset, results: List[AccountResult]) -> List[Tool]:
    by_id = {r.account.id: r for r in results}

    def list_accounts() -> list:
        return [{"id": r.account.id, "name": r.account.name, "score": r.score, "baseline": r.baseline, "status": r.status,
                 "arr": r.account.arr, "days_to_renewal": r.days_to_renewal, "alerts": [a.title for a in r.alerts]} for r in results]

    def get_account(name: str) -> dict:
        a = ds.account(name)
        if a is None:
            raise ValueError(f"no account matching '{name}'")
        return {"facts": facts_text(by_id[a.id])}

    def search_messages(query: str, account: str) -> list:
        return search(ds, query, account)[:8]

    return [
        Tool("list_accounts", "Every account with its health score, own baseline, status, ARR, days to renewal and alert titles.", {}, list_accounts),
        Tool("get_account", "All computed facts for one account: score parts, people, alerts, candidate plays.",
             {"name": {"type": "string", "description": "Account name or id"}}, get_account),
        Tool("search_messages", "Search client messages by keywords. account may be '' for all accounts.",
             {"query": {"type": "string"}, "account": {"type": "string"}}, search_messages),
    ]


def search(ds: Dataset, query: str, account: str = "") -> List[dict]:
    words = [w for w in re.findall(r"[a-z0-9']+", (query or "").lower()) if len(w) > 2 and w not in STOP]
    acc = ds.account(account) if account else None
    names = {a.id: a.name for a in ds.accounts}
    for a in ds.accounts:  # a question naming an account searches only that account
        if acc is None and (a.name.lower().split(" ")[0] in (query or "").lower()):
            acc = a
    hits = []
    for e in ds.events:
        if acc and e.account != acc.id:
            continue
        hay = f"{e.subject} {e.text} {e.who}".lower()
        score = sum(1 for w in words if w in hay)
        if score:
            hits.append((score, e.when, e))
    hits.sort(key=lambda x: (-x[0], -x[1].timestamp()))
    return [{"id": e.id, "account": names.get(e.account, e.account), "when": e.when.strftime("%b %d, %Y"), "who": e.who, "text": e.text[:400]}
            for _, _, e in hits]


STOP = {"the", "and", "for", "with", "what", "who", "why", "how", "are", "our", "now", "that", "this", "is", "was", "which", "should", "about",
        "from", "they", "their", "have", "has", "does", "did", "any", "all", "account", "accounts", "client", "clients", "we", "talk"}


def run_ask(engine: Engine, ds: Dataset, results: List[AccountResult], question: str, guard: GuardLog) -> Tuple[dict, List[dict], List[str]]:
    guard.scan("ask", question)
    corpus = "\n".join(facts_text(r) for r in results)
    answer, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), untrusted(question, "question"), ask_tools(ds, results), ASK_SCHEMA,
                                 effort="medium", max_turns=6)
    corpus += "\n" + "\n".join(t["result"] for t in trace)
    return answer, trace, ask_problems(answer, ds, corpus)


def json_dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
