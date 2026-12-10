"""Claude's jobs, their checks, and the rule-based versions used without Claude.

1. Scope read (per project): which client requests in emails, Slack and call notes fall outside the signed SOW,
   with the exact request quote, the SOW clause it falls outside, the role and a size (XS..XL), and the time
   entries where the work was already logged. Code turns size or logged hours into hours, and hours into a price.
2. Leak explanation (per Leaking/Watch project): the likely cause, quoted time-entry notes as evidence, one action.
3. Change-order draft (per project with unpriced out-of-scope work): an agent loop. Claude must call the
   price_change tool for every item and use the price it returns. Every amount in the email is checked.
4. Ask: an agent loop over read-only look-ups of this run's numbers.

Every quote is checked word for word against its source, every ID must exist, and every number Claude writes
must appear in the facts it was given. Failures go back to Claude once (the repair loop); anything still wrong
is dropped or replaced by the rule-based version. Client text is wrapped with untrusted() and scanned.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .config import SIZE_HOURS
from .data import Dataset, Entry, Message

S = {"type": "string"}
NUM_RE = re.compile(r"(?<![A-Za-z\d.])\d[\d,]*(?:\.\d+)?")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
DATE_RE = re.compile(r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", re.I)


def nrm(text: str) -> str:
    text = (text or "").replace("’", "'").replace("“", '"').replace("”", '"').replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().lower().strip(" .\"'")


def numbers(text: str) -> List[str]:
    out = []
    for m in NUM_RE.finditer(text or ""):
        v = m.group(0).replace(",", "").rstrip(".")
        if "." in v:
            v = v.rstrip("0").rstrip(".")
        out.append(v)
    return out


def month_days(text: str) -> List[str]:
    out = []
    for m in DATE_RE.finditer(text or ""):
        if m.group(1):
            out.append(f"{m.group(2).lower()[:3]} {int(m.group(1))}")
        else:
            out.append(f"{m.group(3).lower()[:3]} {int(m.group(4))}")
    return out


def unsupported_numbers(text: str, allowed_text: str) -> List[str]:
    allowed = set(numbers(allowed_text)) | {str(i) for i in range(0, 13)}
    bad = [n for n in numbers(text) if n not in allowed]
    allowed_days = set(month_days(allowed_text))
    bad += [d for d in month_days(text) if d not in allowed_days]
    return sorted(set(bad))


# ----------------------------------------------------------------------------- 1. scope read

SCOPE_SYSTEM = """You are a delivery lead at an agency, reading a client's messages against the signed scope of work (SOW).
Find every request the client makes for work. For each one decide whether the SOW covers it.
Rules:
- quote: the client's request, copied word for word from the message (one sentence or clause).
- sow_quote: the SOW clause that decides it, copied word for word (for out-of-scope items, the exclusion or the closest clause that shows it is not covered).
- in_scope: true only when the SOW clearly includes the work.
- role: who would do the work, one of the roles given. size: XS (half a day), S (a day), M (two days), L (a week), XL (more).
- entry_ids: time entries (by their [T...] id) where this work has already been logged, if any. Only ids shown to you.
- what: a short plain-English name for the work, no numbers that are not in the message.
Do not price anything; the tool prices from the role and hours."""


def scope_schema(roles: List[str]) -> dict:
    item = {"type": "object", "additionalProperties": False,
            "required": ["message_id", "quote", "what", "in_scope", "sow_quote", "role", "size", "entry_ids"],
            "properties": {"message_id": S, "quote": S, "what": S, "in_scope": {"type": "boolean"}, "sow_quote": S,
                           "role": {"type": "string", "enum": roles or ["Team"]}, "size": {"type": "string", "enum": list(SIZE_HOURS)},
                           "entry_ids": {"type": "array", "items": S}}}
    return {"type": "object", "additionalProperties": False, "required": ["requests"],
            "properties": {"requests": {"type": "array", "items": item}}}


def scope_prompt(pid: str, ds: Dataset, guard: Optional[GuardLog]) -> str:
    p = ds.project(pid)
    msgs = [m for m in ds.messages if m.project == pid]
    entries = [e for e in ds.entries if e.project == pid and e.notes][-150:]
    for m in msgs:
        if guard is not None:
            guard.scan(f"{p.name}: message {m.id} from {m.sender}", m.text)
    lines = [f"PROJECT {p.id}: {p.name} for {p.client}"]
    lines.append("SIGNED SOW:\n" + untrusted(ds.sow.get(pid, "(no SOW on file)"), f"SOW {pid}"))
    lines.append("CLIENT MESSAGES:\n" + untrusted("\n\n".join(f"[{m.id}] {m.day} {m.channel} from {m.sender}:\n{m.text}" for m in msgs),
                                                f"messages {pid}"))
    lines.append("TIME ENTRIES WITH NOTES:\n" + untrusted("\n".join(f"[{e.id}] {e.day} {e.person} {e.hours:g}h {e.notes}" for e in entries),
                                                       f"time entries {pid}"))
    return "\n\n".join(lines)


def scope_problems(raw: dict, pid: str, ds: Dataset, roles: List[str]) -> List[str]:
    out = []
    msgs = {m.id: m for m in ds.messages if m.project == pid}
    ents = {e.id: e for e in ds.entries if e.project == pid}
    sow = nrm(ds.sow.get(pid, ""))
    for i, r in enumerate(raw.get("requests") or [], 1):
        tag = f"request {i}"
        m = msgs.get((r.get("message_id") or "").strip("[] "))
        if m is None:
            out.append(f"{tag}: message_id {r.get('message_id')} does not exist for this project.")
            continue
        q = nrm(r.get("quote", ""))
        if len(q) < 8 or q not in nrm(m.text):
            out.append(f'{tag}: quote "{(r.get("quote") or "")[:80]}" is not word for word in {m.id}.')
        sq = nrm(r.get("sow_quote", ""))
        if len(sq) < 8 or sq not in sow:
            out.append(f'{tag}: sow_quote "{(r.get("sow_quote") or "")[:80]}" is not word for word in the SOW.')
        if roles and r.get("role") not in roles:
            out.append(f"{tag}: role {r.get('role')} is not one of {', '.join(roles)}.")
        if r.get("size") not in SIZE_HOURS:
            out.append(f"{tag}: size must be one of {', '.join(SIZE_HOURS)}.")
        for eid in r.get("entry_ids") or []:
            if eid.strip("[] ") not in ents:
                out.append(f"{tag}: time entry {eid} does not exist on this project.")
        bad = unsupported_numbers(r.get("what", ""), m.text)
        if bad:
            out.append(f"{tag}: 'what' contains {', '.join(bad)}, which is not in the message.")
    return out


def clean_scope(raw: dict, pid: str, ds: Dataset, roles: List[str]) -> Tuple[List[dict], int]:
    """Keeps only requests that pass every check. Returns (items, dropped)."""
    keep, dropped = [], 0
    msgs = {m.id: m for m in ds.messages if m.project == pid}
    for r in raw.get("requests") or []:
        if scope_problems({"requests": [r]}, pid, ds, roles):
            dropped += 1
            continue
        m = msgs[r["message_id"].strip("[] ")]
        keep.append({"project": pid, "message_id": m.id, "quote": r["quote"].strip(), "what": r["what"].strip(), "in_scope": bool(r["in_scope"]),
                     "sow_quote": r["sow_quote"].strip(), "role": r["role"], "size": r["size"],
                     "entry_ids": [x.strip("[] ") for x in r.get("entry_ids") or []], "from": m.sender, "channel": m.channel,
                     "date": m.day.isoformat() if m.day else "", "by": "claude"})
    return keep, dropped


REQUEST_RE = re.compile(r"[^.?!\n]*\b(could you (also )?|can (you|we) (also )?(add|build|do|make|set up|include)|we('d| would) (also )?(like|love|need)|"
                        r"one more thing|also need|another (page|view|report|export|dashboard)|quick (favour|favor))[^.?!\n]*[.?!]?", re.I)


def scope_without_ai(pid: str, ds: Dataset, roles: List[str]) -> List[dict]:
    """Rule-based: request-like sentences, marked for review (the SOW is not read without Claude)."""
    team = [e.person for e in ds.entries if e.project == pid]
    role_counts: Dict[str, int] = {}
    for n in team:
        p = ds.person(n)
        if p:
            role_counts[p.role] = role_counts.get(p.role, 0) + 1
    role = max(role_counts, key=role_counts.get) if role_counts else (roles[0] if roles else "Team")
    out = []
    for m in ds.messages:
        if m.project != pid:
            continue
        hit = REQUEST_RE.search(m.text)
        if not hit:
            continue
        out.append({"project": pid, "message_id": m.id, "quote": hit.group(0).strip(), "what": hit.group(0).strip()[:70], "in_scope": False,
                    "sow_quote": "", "role": role, "size": "M", "entry_ids": [], "from": m.sender, "channel": m.channel,
                    "date": m.day.isoformat() if m.day else "", "by": "rules", "review": True})
    return out


# ----------------------------------------------------------------------------- 2. leak explanation

CAUSES = ["scope_creep", "rework", "underquoting", "write_offs", "over_servicing", "unclear"]
LEAK_SYSTEM = """You are a finance-minded delivery director. A project is losing margin. The tool has already computed every number.
Explain why, in plain English for a busy founder:
- cause: the main driver, one of the allowed values.
- headline: one sentence, at most 18 words.
- explanation: 2-3 sentences. Use only numbers that appear in the FACTS. Never compute new numbers.
- evidence: up to 4 time-entry notes quoted word for word, each with its [T...] id.
- action: one concrete thing to do this week (a change order, a scope conversation, a re-plan, invoicing), using only numbers from the FACTS."""
LEAK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["cause", "headline", "explanation", "evidence", "action"],
               "properties": {"cause": {"type": "string", "enum": CAUSES}, "headline": S, "explanation": S, "action": S,
                              "evidence": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                       "required": ["entry_id", "quote"],
                                                                       "properties": {"entry_id": S, "quote": S}}}}}


def facts_text(r: dict, cur: str) -> str:
    fc = r["forecast"]
    lines = [f"Project {r['id']} {r['name']} ({r['client']}), type {r['type']}.",
             f"Fee {cur}{r['fee']:,.0f}." if r["type"] != "tm" else f"Rate {cur}{r['rate']:,.0f}/h, budget {cur}{r['fee']:,.0f}.",
             f"Hours so far {r['hours']:.0f}, cost so far {cur}{r['cost']:,.0f}.",
             f"Margin forecast P10 {fc['p10'] * 100:.0f}%, P50 {fc['p50'] * 100:.0f}%, P90 {fc['p90'] * 100:.0f}%. Floor {r['floor'] * 100:.0f}%.",
             f"Projected total hours P50 {fc['hours_p50']:.0f} (P10 {fc['hours_p10']:.0f}, P90 {fc['hours_p90']:.0f}).",
             f"Money at risk against the floor {cur}{r['at_risk']:,.0f}. Status {r['status']}."]
    if r["quoted_hours"]:
        lines.append(f"Quoted hours {r['quoted_hours']:.0f}.")
    if r.get("pct_complete"):
        lines.append(f"Percent complete {r['pct_complete'] * 100:.0f}%.")
    if r["burn_label"]:
        lines.append(f"Burn: {r['burn_label']}.")
    for lk in r["leaks"]:
        lines.append(f"Leak {lk['label']}: {lk['hours']:g} h, {cur}{lk['amount']:,.0f}. {lk['detail']}")
    for co in r.get("co_items", []):
        lines.append(f"Change order {co['id']} {co['what']}: {co['hours']:g} h x {cur}{co['rate']:,.0f} = {cur}{co['price']:,.0f}"
                     f"{' (work already done)' if co['work_done'] else ''}.")
    return "\n".join(lines)


def leak_prompt(r: dict, ds: Dataset, cur: str, guard: Optional[GuardLog]) -> str:
    ents = [e for e in ds.entries if e.project == r["id"] and e.notes][-120:]
    if guard is not None:
        for e in ents:
            guard.scan(f"{r['name']}: time entry {e.id}", e.notes)
    return ("FACTS (computed by the tool):\n" + facts_text(r, cur) + "\n\nTIME ENTRIES:\n"
            + untrusted("\n".join(f"[{e.id}] {e.day} {e.person} {e.hours:g}h {e.task}: {e.notes}" for e in ents), f"time entries {r['id']}"))


def leak_problems(raw: dict, r: dict, ds: Dataset, cur: str) -> List[str]:
    out = []
    ents = {e.id: e for e in ds.entries if e.project == r["id"]}
    facts = facts_text(r, cur)
    if raw.get("cause") not in CAUSES:
        out.append(f"cause must be one of {', '.join(CAUSES)}.")
    quotes = ""
    for ev in raw.get("evidence") or []:
        e = ents.get((ev.get("entry_id") or "").strip("[] "))
        if e is None:
            out.append(f"evidence entry {ev.get('entry_id')} does not exist on this project.")
            continue
        q = nrm(ev.get("quote", ""))
        if len(q) < 5 or q not in nrm(e.notes):
            out.append(f'evidence "{(ev.get("quote") or "")[:80]}" is not word for word in {e.id}.')
        quotes += " " + e.notes
    for k in ("headline", "explanation", "action"):
        bad = unsupported_numbers(raw.get(k, ""), facts + quotes)
        if bad:
            out.append(f"{k} uses {', '.join(bad)}, which is not in the FACTS. Use only the tool's numbers.")
    return out


def leak_without_ai(r: dict, cur: str) -> dict:
    top = r["leaks"][0] if r["leaks"] else None
    cause = {"rework": "rework", "writeoff": "write_offs", "overservice": "over_servicing", "overrun": "underquoting",
             "unbilled_scope": "scope_creep"}.get(top["kind"], "unclear") if top else "unclear"
    fc = r["forecast"]
    head = f"{r['name']} is forecast at {fc['p50'] * 100:.0f}% margin against a {r['floor'] * 100:.0f}% floor."
    expl = (f"The largest leak is {top['label'].lower()}: {top['hours']:g} h worth {cur}{top['amount']:,.0f}. {top['detail']}" if top
            else "No single leak explains it; the pace of hours is above what the fee supports.")
    action = {"scope_creep": "Send the change-order draft for the out-of-scope work before doing more of it.",
              "rework": "Hold a short quality review and agree a sign-off step before the next round of changes.",
              "write_offs": "Review the non-billable hours with the team and bill what was billable.",
              "over_servicing": "Agree a top-up or a cap with the client before the next month starts.",
              "underquoting": "Re-plan the remaining work with the client and reset the quote for the next phase."}.get(cause, "Review the plan.")
    return {"cause": cause, "headline": head, "explanation": expl, "evidence": [], "action": action, "by": "rules"}


# ----------------------------------------------------------------------------- 3. change-order drafts

DRAFT_SYSTEM = """You draft a change-order email from an agency to its client. The agency reviews and sends it; you never send anything.
- Call price_change(request_id) for every request listed and use exactly the price it returns. Never work out a price yourself.
- One email covering all the listed requests: thank them, quote each request briefly, say in one sentence why it sits outside the agreed scope (you may quote the SOW clause), give hours and price per item, the total, and ask for approval before (more) work happens. If work was already done, say so honestly and ask to bill it.
- Write money with the currency symbol and thousands separators, for example $2,800. Friendly, short, no pressure.
- items: each request id with the price from the tool."""
DRAFT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["subject", "body", "items"],
                "properties": {"subject": S, "body": S, "items": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["request_id", "price"],
                    "properties": {"request_id": S, "price": {"type": "number"}}}}}}
SENT_RE = re.compile(r"\b(i have|we have|i've|we've|i|we) (already )?(sent|invoiced|charged|billed)\b", re.I)


def draft_prompt(pid: str, items: List[dict], ds: Dataset) -> str:
    p = ds.project(pid)
    lines = [f"PROJECT {p.id}: {p.name}, client {p.client}. Requests to include:"]
    for x in items:
        lines.append(f"- {x['id']}: {x['what']} (asked by {x['from']} on {x['date']}). Client's words: \"{x['quote']}\". "
                     f"SOW: \"{x['sow_quote']}\". Role {x['role']}. Work already done: {'yes' if x['work_done'] else 'no'}.")
    return "\n".join(lines)


def draft_problems(raw: dict, items: List[dict], cur: str) -> List[str]:
    out = []
    by_id = {x["id"]: x for x in items}
    got = {}
    for it in raw.get("items") or []:
        rid = (it.get("request_id") or "").strip()
        if rid not in by_id:
            out.append(f"items: {rid} is not one of the requests ({', '.join(by_id)}).")
            continue
        got[rid] = it.get("price")
        if round(float(it.get("price") or 0)) != by_id[rid]["price"]:
            out.append(f"items: {rid} price must be {cur}{by_id[rid]['price']:,} as returned by price_change.")
    for rid in by_id:
        if rid not in got:
            out.append(f"items: {rid} is missing.")
    allowed = {str(x["price"]) for x in items} | {str(sum(x["price"] for x in items))}
    allowed_text = " ".join(f"{x['hours']:g} {x['rate']:g} {x['quote']} {x['sow_quote']} {x['date']} {x['what']}" for x in items)
    body = (raw.get("subject") or "") + "\n" + (raw.get("body") or "")
    for m in re.finditer(re.escape(cur) + r"\s?(\d[\d,]*(?:\.\d\d)?)", body):
        v = m.group(1).replace(",", "")
        v = v[:-3] if v.endswith(".00") else v
        if v not in allowed and v not in numbers(allowed_text):
            out.append(f"body: the amount {cur}{m.group(1)} is not a price from price_change or the total.")
    for x in items:
        if f"{x['price']:,}" not in body and str(x["price"]) not in body:
            out.append(f"body: the price {cur}{x['price']:,} for {x['id']} is missing.")
    for q in re.findall(r"\"([^\"]{12,})\"", body):
        if not any(nrm(q) in nrm(s) for x in items for s in (x["quote"], x["sow_quote"])):
            out.append(f'body: the quoted text "{q[:60]}" is not the client\'s or the SOW\'s words.')
    if SENT_RE.search(body):
        out.append("body: do not claim anything was already sent, invoiced or charged.")
    return out


def draft_without_ai(pid: str, items: List[dict], ds: Dataset, s) -> dict:
    p = ds.project(pid)
    cur = s.currency
    first = (items[0]["from"].split()[0] if items and items[0]["from"] else "there")
    total = sum(x["price"] for x in items)
    lines = [f"Hi {first},", "", f"Thanks for the recent requests on {p.name}. A few of them sit outside the scope we agreed, so here is a short change order for your approval:", ""]
    for x in items:
        lines.append(f"- {x['what']}: {x['hours']:g} hours, {cur}{x['price']:,}" + (" (already delivered)" if x["work_done"] else ""))
    lines += ["", f"Total: {cur}{total:,}.", "", "If you are happy with this, reply to approve and we will add it to the next invoice. "
              "Happy to talk any of it through.", "", f"Best,\n{s.you}"]
    return {"subject": f"{p.name}: change order for additional requests", "body": "\n".join(lines),
            "items": [{"request_id": x["id"], "price": x["price"]} for x in items], "by": "rules"}


# ----------------------------------------------------------------------------- the analyst (live Claude)


class Analyst:
    def __init__(self, engine: Engine):
        self.engine = engine

    def scope(self, pid: str, ds: Dataset, roles: List[str], guard: GuardLog) -> dict:
        prompt = scope_prompt(pid, ds, guard)
        return self.engine.ask("scope read", system_blocks(SCOPE_SYSTEM), prompt, scope_schema(roles), effort="medium",
                               validate=lambda raw: scope_problems(raw, pid, ds, roles))

    def leak(self, r: dict, ds: Dataset, cur: str, guard: GuardLog) -> dict:
        return self.engine.ask("leak explanation", system_blocks(LEAK_SYSTEM), leak_prompt(r, ds, cur, guard), LEAK_SCHEMA, effort="high",
                               validate=lambda raw: leak_problems(raw, r, ds, cur))

    def draft(self, pid: str, items: List[dict], ds: Dataset, cur: str) -> Tuple[dict, List[dict]]:
        by_id = {x["id"]: x for x in items}

        def price_change(request_id: str) -> dict:
            x = by_id.get(request_id)
            if x is None:
                raise ValueError(f"unknown request {request_id}; use one of {', '.join(by_id)}")
            return {"request_id": request_id, "hours": x["hours"], "rate": x["rate"], "price": x["price"], "currency": cur,
                    "basis": "logged hours" if x["work_done"] else f"size {x['size']} estimate"}

        tools = [Tool("price_change", "The agency's price for one request: hours x the role's bill rate, computed by the tool.",
                      {"request_id": {"type": "string", "enum": list(by_id)}}, price_change)]
        raw, trace = self.engine.agent("change order", system_blocks(DRAFT_SYSTEM), draft_prompt(pid, items, ds), tools, DRAFT_SCHEMA,
                                       effort="medium", max_turns=6)
        priced = {t["input"].get("request_id") for t in trace if t["tool"] == "price_change" and not t["error"]}
        problems = draft_problems(raw, items, cur) + [f"call price_change for {rid} and use its price." for rid in by_id if rid not in priced]
        if problems:
            repair = (draft_prompt(pid, items, ds) + "\n\nPrices from price_change: " + json.dumps({k: v["price"] for k, v in by_id.items()})
                      + "\n\nYour draft was:\n" + json.dumps(raw, ensure_ascii=False) + "\n\nIt failed these checks:\n"
                      + "\n".join(f"- {p}" for p in problems) + "\n\nReturn the complete answer again.")
            raw = self.engine.ask("change order (repair)", system_blocks(DRAFT_SYSTEM), repair, DRAFT_SCHEMA, effort="medium",
                                  validate=lambda x: draft_problems(x, items, cur))
        return raw, trace


# ----------------------------------------------------------------------------- 4. ask

ASK_SYSTEM = """You answer questions about the agency's project profitability using the read-only tools. Use the tools before answering.
Use only numbers that a tool returned. Cite the project ids you used in project_ids. If the data cannot answer, say so.
Plain English, at most 120 words. Never suggest you can change, send or post anything."""
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "project_ids"],
              "properties": {"answer": S, "project_ids": {"type": "array", "items": S}}}


def ask_problems(raw: dict, valid_ids: List[str], allowed_text: str) -> List[str]:
    out = [f"project id {i} does not exist." for i in raw.get("project_ids") or [] if i not in valid_ids]
    bad = unsupported_numbers(raw.get("answer", ""), allowed_text)
    if bad:
        out.append(f"answer uses {', '.join(bad)}, which no tool returned.")
    return out
