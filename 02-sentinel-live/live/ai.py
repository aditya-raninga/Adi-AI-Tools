"""Claude's three jobs in Sentinel Live, and the checks every answer must pass.

1. Next line (during the call): rewrite the suggested next line for what the client just said, using only the
   cards the matcher found. Low effort, no extended thinking, so it comes back in a second or two.
2. Wrap-up (after the call): summary, decisions, action items with owners and dates, risks, scope requests and a
   follow-up email draft. Every quote must be word for word in the transcript.
3. Ask (any time): an agent loop with read-only tools over the account pack and the transcript.

Grounding: every record id must exist, every number and every month-day date must appear in the account pack or
the transcript, every quote must be in the transcript, every owner must be someone on the call or in the pack.
Failures go back to Claude once (the engine's repair loop); if the answer still fails, the deterministic version is
used instead, so a bad answer never reaches the screen. Transcript text is third-party: it is wrapped with
untrusted() and scanned with GuardLog.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .context import Account, fmt_day, words

S = {"type": "string"}


def _obj(props: Dict[str, dict]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


SUGGEST_SCHEMA = _obj({"next_line": S, "why": S, "card_refs": {"type": "array", "items": S}})
WRAP_SCHEMA = _obj({
    "summary": S,
    "decisions": {"type": "array", "items": _obj({"text": S, "quote": S})},
    "actions": {"type": "array", "items": _obj({"owner": S, "side": {"type": "string", "enum": ["us", "them"]}, "what": S,
                                                 "due": S, "quote": S})},
    "risks": {"type": "array", "items": _obj({"text": S, "quote": S, "ref": S})},
    "scope_requests": {"type": "array", "items": _obj({"text": S, "quote": S})},
    "follow_up_email": _obj({"to": S, "subject": S, "body": S}),
})
ASK_SCHEMA = _obj({"answer": S, "citations": {"type": "array", "items": S}})

SUGGEST_SYSTEM = """You are a live call co-pilot for an agency account lead who is on a client call right now. Everyone on the call has been told AI notes are on.
The client just said something. Write the ONE next line the lead could say out loud, in the lead's voice: short (under 35 words), honest, specific, calm.
Use only facts from the account pack and the transcript. Name ticket ids, dates and amounts exactly as they appear there. Never promise a date nobody has given. If the facts are not there, suggest asking or committing to confirm.
card_refs: the ids of the records you used (from the account pack). why: one short phrase on why this line helps."""

WRAP_SYSTEM = """You write the wrap-up of a client call for an agency account lead. Everyone on the call was told AI notes were on.
From the transcript and the account pack, give:
- summary: 3-5 plain sentences on what happened and where the relationship stands.
- decisions: agreed choices, each with the exact quote from the transcript.
- actions: every promise made on the call, by either side. owner = the person who promised; side = "us" (the agency) or "them" (the client); what starts with a verb; due = YYYY-MM-DD worked out from the call date, or "" if no date was said; quote = the exact sentence.
- risks: concerns or threats raised, with the exact quote and the related record id from the pack if there is one (else "").
- scope_requests: new work the client asked for that is not in the statement of work, with the exact quote.
- follow_up_email: a draft from the lead to the client attendees, recapping decisions and actions with owners and dates. It is a draft: the lead reviews and sends it. Sign off with the lead's first name.
Quotes are copied word for word from the transcript, at most 30 words. Use only numbers, dates and ids that appear in the sources."""

ASK_SYSTEM = """You answer an account lead's question about a client during or after a call, using the tools to look things up in the account pack and the call transcript.
Answer in 1-3 sentences. Cite every record or transcript line you used: record ids (like KES-149 or P-1) or line refs (like L8). Use only facts the tools returned."""

# ----------------------------------------------------------------------------- grounding helpers

REF_RE = re.compile(r"\b[A-Z]{1,6}-\d+(?:-\d+)*\b")
_NUM = re.compile(r"(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?")
_MON = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
_MD = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(%s)[a-z]*\b|\b(%s)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b" % (_MON, _MON), re.I)
_ISO = re.compile(r"\b20\d\d-(\d\d)-(\d\d)\b")


def _n(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower().strip(" .\"'")


def quote_in(quote: str, text: str) -> bool:
    q = _n(quote)
    return len(q) >= 4 and q in _n(text)


def numbers(text: str) -> set:
    out = set()
    for m in _NUM.finditer(text or ""):
        raw = m.group(0).lstrip("$").replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        out.add(v)
    return out


def month_days(text: str) -> set:
    out = set()
    for m in _MD.finditer(text or ""):
        if m.group(1):
            out.add((m.group(2)[:3].lower(), int(m.group(1))))
        else:
            out.add((m.group(3)[:3].lower(), int(m.group(4))))
    for m in _ISO.finditer(text or ""):
        mon, day = int(m.group(1)), int(m.group(2))
        if 1 <= mon <= 12:
            out.add((_MON.split("|")[mon - 1], day))
    return out


def ungrounded(text: str, source: str, where: str) -> List[str]:
    """Numbers (13 and up, or any money amount) and month-day dates in `text` that do not appear in `source`."""
    problems = []
    src_nums = numbers(source)
    for m in _NUM.finditer(text or ""):
        raw = m.group(0)
        try:
            v = float(raw.lstrip("$").replace(",", ""))
        except ValueError:
            continue
        if (v >= 13 or raw.startswith("$")) and v not in src_nums and not (1990 <= v <= 2100):
            problems.append(f'{where}: the number "{raw.lstrip("$").replace(",", "")}" is not in the account pack or the transcript')
    src_days = month_days(source)
    for md in month_days(text):
        if md not in src_days:
            problems.append(f"{where}: the date {md[0].title()} {md[1]} is not in the account pack or the transcript")
    return problems


def transcript_text(lines: Sequence[dict]) -> str:
    return "\n".join(f"L{l['n']} {l['speaker']}: {l['text']}" for l in lines)


def context_block(acc: Account, on: date) -> str:
    m = acc.metrics(on)
    out = [f"ACCOUNT PACK: {acc.name} (call date {on.isoformat()}, {on:%A})", f"Summary: {acc.summary}"]
    out.append("People: " + "; ".join(f"{p.get('name')} ({p.get('role', '')}, {p.get('side', '')})" for p in acc.people))
    out.append("Budget: " + ", ".join(f"{k}={v}" for k, v in m.items() if v not in (None, "")))
    if acc.sow_in:
        out.append("In scope: " + "; ".join(acc.sow_in))
    if acc.sow_out:
        out.append("Out of scope: " + "; ".join(acc.sow_out))
    out.append("Records:")
    for i in acc.items:
        out.append(f"[{i.id}] {i.kind} | {i.title} | status: {i.status or '-'} | owner: {i.owner or '-'} | due: "
                   f"{i.due.isoformat() if i.due else '-'}" + (f" | amount: {i.amount:.0f}" if i.amount is not None else "") +
                   (f" | {i.detail}" if i.detail else "") + (f' | quote: "{i.quote}" ({i.source})' if i.quote else ""))
    return untrusted("\n".join(out), "account pack")


# ----------------------------------------------------------------------------- validators


def suggestion_problems(raw: dict, acc: Account, lines: Sequence[dict]) -> List[str]:
    p: List[str] = []
    line = str(raw.get("next_line", "")).strip()
    if not line:
        p.append("next_line is empty")
    if len(line.split()) > 45:
        p.append("next_line is too long to say out loud (keep it under 35 words)")
    for ref in raw.get("card_refs") or []:
        if acc.item(ref) is None:
            p.append(f"card_refs: {ref} does not exist in the account pack")
    for ref in REF_RE.findall(line):
        if acc.item(ref) is None:
            p.append(f"next_line mentions {ref}, which does not exist in the account pack")
    p += ungrounded(line, acc.text_corpus() + "\n" + transcript_text(lines), "next_line")
    return p


def wrap_problems(raw: dict, acc: Account, lines: Sequence[dict], attendees: Sequence[str], lead: str) -> List[str]:
    p: List[str] = []
    text = transcript_text(lines)
    plain = "\n".join(l["text"] for l in lines)
    source = acc.text_corpus() + "\n" + text
    known = {_n(x) for x in list(attendees) + acc.person_names() + [lead]}
    known |= {k.split()[0] for k in list(known) if k}
    for kind in ("decisions", "actions", "risks", "scope_requests"):
        for n, item in enumerate(raw.get(kind) or [], 1):
            q = item.get("quote", "")
            if not quote_in(q, plain):
                p.append(f'{kind} #{n}: the quote "{q[:80]}" is not word for word in the transcript')
    for n, a in enumerate(raw.get("actions") or [], 1):
        owner = _n(a.get("owner", ""))
        if owner not in known and owner.split(" ")[0] not in known:
            p.append(f'actions #{n}: owner "{a.get("owner")}" was not on the call and is not in the account pack')
        due = a.get("due", "")
        if due and not re.fullmatch(r"20\d\d-\d\d-\d\d", due):
            p.append(f"actions #{n}: due must be YYYY-MM-DD or empty")
    for n, r in enumerate(raw.get("risks") or [], 1):
        if r.get("ref") and acc.item(r["ref"]) is None:
            p.append(f"risks #{n}: {r['ref']} does not exist in the account pack")
    email = raw.get("follow_up_email") or {}
    for where, value in (("summary", raw.get("summary", "")), ("follow_up_email", f"{email.get('subject', '')}\n{email.get('body', '')}")):
        p += ungrounded(value, source, where)
        for ref in REF_RE.findall(value):
            if acc.item(ref) is None:
                p.append(f"{where} mentions {ref}, which does not exist in the account pack")
    for kind in ("actions", "decisions"):
        for n, item in enumerate(raw.get(kind) or [], 1):
            p += ungrounded(item.get("what", "") or item.get("text", ""), source, f"{kind} #{n}")
    return p


def ask_problems(raw: dict, acc: Account, lines: Sequence[dict]) -> List[str]:
    p: List[str] = []
    refs = {i.id.upper() for i in acc.items} | {f"L{l['n']}" for l in lines}
    cites = [str(c).strip().strip("[]").upper() for c in raw.get("citations") or []]
    if not cites:
        p.append("the answer cites nothing")
    for c in cites:
        if c not in refs:
            p.append(f"citation {c} is not a record id or a transcript line")
    p += ungrounded(raw.get("answer", ""), acc.text_corpus() + "\n" + transcript_text(lines), "answer")
    return p


# ----------------------------------------------------------------------------- live calls


def suggest_live(engine: Engine, acc: Account, on: date, lines: Sequence[dict], cards: Sequence[dict], guard: GuardLog) -> Optional[dict]:
    last = lines[-1]
    guard.scan(f"call line L{last['n']} ({last['speaker']})", last["text"])
    recent = lines[-12:]
    user = ("Transcript so far (most recent last):\n" + untrusted(transcript_text(recent), "call transcript") +
            f"\n\nThe client just said L{last['n']}. Records the matcher found for it: " +
            (", ".join(c.get("ref") or c.get("kind") for c in cards) or "none") + ".\nWrite the next line.")
    system = system_blocks(SUGGEST_SYSTEM, shared=context_block(acc, on))
    raw = engine.ask("next line", system, user, SUGGEST_SCHEMA, effort="low", thinking=False,
                     validate=lambda r: suggestion_problems(r, acc, lines))
    return raw if not suggestion_problems(raw, acc, lines) else None


def wrap_live(engine: Engine, acc: Account, on: date, lines: Sequence[dict], attendees: Sequence[str], lead: str,
              guard: GuardLog) -> Optional[dict]:
    for l in lines:
        guard.scan(f"call line L{l['n']} ({l['speaker']})", l["text"])
    user = (f"Call with {acc.name} on {on:%A %Y-%m-%d}. Attendees: {', '.join(attendees)}. The lead is {lead}.\n\nTranscript:\n" +
            untrusted(transcript_text(lines), "call transcript"))
    system = system_blocks(WRAP_SYSTEM, shared=context_block(acc, on))
    raw = engine.ask("wrap-up", system, user, WRAP_SCHEMA, effort="medium", thinking=True,
                     validate=lambda r: wrap_problems(r, acc, lines, attendees, lead))
    return raw if not wrap_problems(raw, acc, lines, attendees, lead) else None


def ask_tools(acc: Account, on: date, lines: Sequence[dict]) -> List[Tool]:
    def search(query: str) -> list:
        return search_records(acc, lines, query)[:6]

    def get_record(id: str) -> dict:  # noqa: A002
        it = acc.item(id)
        if it is None:
            raise ValueError(f"no record {id}")
        return it.to_dict()

    def budget() -> dict:
        return acc.metrics(on)

    return [Tool("search", "Keyword search over the account's records and the call transcript. Returns ids/line refs and text.",
                 {"query": S}, search),
            Tool("get_record", "Read one record (ticket, promise, risk, decision, invoice) by id.", {"id": S}, get_record),
            Tool("budget", "The account's computed budget figures: contract, billed, hours left, renewal.", {}, budget)]


def ask_live(engine: Engine, acc: Account, on: date, lines: Sequence[dict], question: str, guard: GuardLog) -> Optional[dict]:
    guard.scan("question", question)
    system = system_blocks(ASK_SYSTEM)
    user = f"Account: {acc.name}. Call date: {on.isoformat()}. Question: {question}"
    raw, trace = engine.agent("ask", system, user, ask_tools(acc, on, lines), ASK_SCHEMA, effort="medium", max_turns=5)
    problems = ask_problems(raw, acc, lines)
    if problems:
        return None
    raw["trace"] = [t["tool"] for t in trace]
    return raw


# ----------------------------------------------------------------------------- deterministic versions


def search_records(acc: Account, lines: Sequence[dict], query: str) -> List[dict]:
    q = set(words(query))
    hits = []
    for i in acc.items:
        body = f"{i.id} {i.title} {i.status} {i.owner} {i.detail} {' '.join(i.keywords)}"
        s = len(q & set(words(body))) + (3 if i.id.lower() in query.lower() else 0)
        if s:
            hits.append((s, {"ref": i.id, "kind": i.kind, "text": f"{i.title} ({i.status or 'open'}" +
                                                               (f", {i.owner}" if i.owner else "") + (f", due {fmt_day(i.due)}" if i.due else "") +
                                                               ")" + (f". {i.detail}" if i.detail else "")}))
    for l in lines:
        s = len(q & set(words(l["text"])))
        if s >= 2:
            hits.append((s - 0.5, {"ref": f"L{l['n']}", "kind": "line", "text": f"{l['speaker']}: {l['text']}"}))
    hits.sort(key=lambda x: -x[0])
    return [h for _, h in hits]


def ask_offline(acc: Account, lines: Sequence[dict], question: str) -> dict:
    hits = search_records(acc, lines, question)[:4]
    if not hits:
        return {"answer": "Nothing in the account pack or the call matches that. Try a ticket id, a person or a topic.",
                "citations": [], "mode": "search"}
    return {"answer": " ".join(f"[{h['ref']}] {h['text']}" for h in hits[:3]), "citations": [h["ref"] for h in hits[:3]],
            "mode": "search", "matches": hits}


def wrap_offline(acc: Account, on: date, lines: Sequence[dict], signals: Sequence[dict], cards: Sequence[dict],
                 attendees: Sequence[str], lead: str, team_side: Callable[[str], str]) -> dict:
    actions, decisions, risks, scope = [], [], [], []
    for s in signals:
        if s["type"] == "promise":
            actions.append({"owner": s["speaker"], "side": s.get("side") or team_side(s["speaker"]), "what": s["text"],
                            "due": s.get("due", ""), "quote": s["text"]})
        elif s["type"] == "decision":
            decisions.append({"text": s["text"], "quote": s["text"]})
        elif s["type"] == "escalation":
            ref = next((c.get("ref") for c in cards if c.get("line") == s["line"] and c.get("kind") == "risk"), "")
            risks.append({"text": s["text"], "quote": s["text"], "ref": ref or ""})
        elif s["type"] == "scope":
            scope.append({"text": s["text"], "quote": s["text"]})
    client_side = [a for a in attendees if team_side(a) == "them"]
    shown = sorted({c["ref"] for c in cards if c.get("ref")})
    mins = max(1, round((lines[-1].get("t", 0) - lines[0].get("t", 0)) / 60)) if lines else 0
    summary = (f"{len(lines)} lines over about {mins} minute(s) with {', '.join(client_side) or acc.name}. "
               f"{len(actions)} promise(s), {len(decisions)} decision(s), {len(risks)} escalation(s) and {len(scope)} scope request(s) were captured. "
               + (f"Records that came up: {', '.join(shown[:8])}." if shown else ""))
    first = (lead or "").split(" ")[0]
    body = [f"Hi {', '.join(n.split(' ')[0] for n in client_side) or 'all'},", "", "Thanks for the time today. Here is what we agreed."]
    if decisions:
        body += ["", "Decisions:"] + [f"- {d['text']}" for d in decisions]
    if actions:
        body += ["", "Actions:"] + [f"- {a['owner']}: {a['what']}" for a in actions]  # their own words, deadline included
    if scope:
        body += ["", "New requests (we'll send a change request for these):"] + [f"- {s['text']}" for s in scope]
    body += ["", "Thanks,", first or "Me"]
    return {"summary": summary.strip(), "decisions": decisions, "actions": actions, "risks": risks, "scope_requests": scope,
            "follow_up_email": {"to": ", ".join(client_side), "subject": f"{acc.name}: notes and next steps from today's call",
                                "body": "\n".join(body)}}
