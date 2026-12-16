"""Ask the repository: questions in plain English about every contract ("which contracts renew in the next 90 days?",
"where are we exposed on liability?").

Without Claude, a few common questions get a computed answer and everything else gets a ranked clause search.
With Claude, an agent answers using read-only tools over the repository (list contracts, search clauses, read a clause,
key dates). Every citation must point to a real contract and clause, and every number in the answer must appear in what
the tools returned; otherwise Claude gets one chance to fix it, and then the search answer is shown instead."""
from __future__ import annotations

import json
import re
from typing import List

from . import clauses as C
from .claude_engine import Tool, system_blocks, untrusted

STOP = set("a an and are as at be by can do does for from has have how i in is it its me my of on or our the their them they this to "
           "under us we what when where which who will with any all contract contracts agreement agreements".split())
S = {"type": "string"}
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "citations"], "properties": {
    "answer": S,
    "citations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["contract_id", "clause"],
                                             "properties": {"contract_id": S, "clause": S}}}}}
ASK_SYSTEM = """You answer questions about a small agency's contract repository, for the owner. Use the tools to look things up; never guess.
Answer in two to five plain-English sentences, most important first. Cite every contract and clause you rely on in citations (contract_id
and the clause number as shown by the tools). Use only numbers and dates that the tools returned. If the repository does not answer the
question, say so. You are not a lawyer and do not give legal advice."""
_NUM = r"(?<![A-Za-z\d.])\d+(?:\.\d+)?"


def words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1]


def search(app, query: str, limit: int = 6) -> List[dict]:
    q = words(query)
    hits = []
    for v in app.views.values():
        for c in v.r.clauses:
            body = (c.heading + " " + c.text).lower()
            score = sum(body.count(w) * (3 if w in c.heading.lower() else 1) for w in q)
            score += sum(4 for a in c.areas if any(w in C.label(a).lower() for w in q))
            if score:
                hits.append({"contract_id": v.id, "contract": v.r.name, "client": v.meta.get("client", ""), "status": v.meta["status"],
                             "clause": c.num or c.heading, "heading": c.heading, "excerpt": c.text.strip()[:400], "score": score})
    hits.sort(key=lambda h: (-h["score"], h["contract"]))
    return hits[:limit]


def computed(app, q: str):
    """Answers for the questions people ask most, worked out in code."""
    ql = q.lower()
    cal = app.calendar()
    if re.search(r"\brenew", ql):
        rows = [d for d in cal["dates"] if d["kind"] == "renewal_notice" and d["days"] >= 0]
        if not rows:
            return "No signed contract renews automatically with a notice date still ahead.", []
        text = " ".join(f"{d['contract']} ({d['client']}): {d['label'].lower()} is {d['date']}, in {d['days']} days." for d in rows)
        return "Contracts that renew automatically unless you give notice: " + text, [{"contract_id": d["contract_id"], "clause": d["clause"]} for d in rows]
    if re.search(r"\b(expir|ends?|ending)\b", ql):
        rows = [d for d in cal["dates"] if d["kind"] == "end" and 0 <= d["days"] <= 365]
        if rows:
            return "Terms ending in the next year: " + " ".join(f"{d['contract']} ({d['client']}) on {d['date']}." for d in rows), \
                   [{"contract_id": d["contract_id"], "clause": d["clause"]} for d in rows]
    if re.search(r"\b(risk|riskiest|worst|exposed|dangerous)\b", ql) and not re.search(r"liabilit|indemn|payment|ip\b|terminat", ql):
        open_vs = sorted((v for v in app.views.values() if v.meta["status"] in ("Draft", "In review", "Negotiation")), key=lambda v: -v.risk)
        if open_vs:
            parts = [f"{v.r.name} ({v.meta.get('client', '')}, {v.meta['status'].lower()}) scores {v.risk}/100 with "
                     f"{sum(1 for f in v.r.findings if f.rating == 'high')} high risks" for v in open_vs[:3]]
            cites = [{"contract_id": v.id, "clause": f.clause} for v in open_vs[:3] for f in v.r.findings if f.rating == "high" and f.clause][:6]
            return "Contracts not yet signed, riskiest first: " + "; ".join(parts) + ".", cites
    if re.search(r"\b(obligation|owe|due|deadline)", ql):
        mine = [o for o in cal["obligations"] if o["owner"] in ("us", "both") and not o["done"]]
        if mine:
            return (f"You have {len(mine)} open obligations across signed contracts, for example: "
                    + " ".join(f"{o['contract']} clause {o['clause']}: {o['text']}" for o in mine[:3])), \
                   [{"contract_id": o["contract_id"], "clause": o["clause"]} for o in mine[:3]]
    return None


def cite(app, items: List[dict]) -> List[dict]:
    out = []
    for c in items:
        v = app.views.get(c.get("contract_id", ""))
        if not v:
            continue
        clause = str(c.get("clause") or "")
        cl = next((x for x in v.r.clauses if x.num and (clause == x.num or clause.split(".")[0] == x.num)), None)
        out.append({"contract_id": v.id, "contract": v.r.name, "client": v.meta.get("client", ""), "clause": clause,
                    "heading": cl.heading if cl else "", "excerpt": cl.text.strip()[:300] if cl else ""})
    return out


def fallback(app, q: str) -> dict:
    got = computed(app, q)
    if got:
        text, cites = got
        return {"mode": "computed", "answer": text, "citations": cite(app, cites)}
    hits = search(app, q)
    if not hits:
        return {"mode": "search", "answer": "Nothing in the repository matches that. Try a subject like liability, payment, renewal or IP.", "citations": []}
    return {"mode": "search", "answer": f"The {len(hits)} clauses that best match your question are below, most relevant first.",
            "citations": [{k: h[k] for k in ("contract_id", "contract", "client", "clause", "heading", "excerpt")} for h in hits]}


def tools(app, seen: List[str]) -> List[Tool]:
    def note(x):
        seen.append(json.dumps(x, ensure_ascii=False, default=str))
        return x

    def list_contracts() -> dict:
        return note({"contracts": [{k: s[k] for k in ("id", "name", "client", "type", "status", "value", "risk", "start", "end", "auto_renew")}
                                   for s in (app.summary(app.views[k]) for k in app.order)]})

    def search_clauses(query: str) -> dict:
        return note({"hits": [dict(h, excerpt=untrusted(h["excerpt"], f"{h['contract']} clause {h['clause']}")) for h in search(app, query)]})

    def get_clause(contract_id: str, clause: str) -> dict:
        v = app.views.get(contract_id)
        if not v:
            raise ValueError(f"no contract {contract_id}; call list_contracts")
        cl = next((x for x in v.r.clauses if x.num == clause.split(".")[0]), None)
        if not cl:
            raise ValueError(f"{contract_id} has no clause {clause}")
        return note({"contract_id": v.id, "clause": cl.num, "heading": cl.heading, "text": untrusted(cl.text, f"{v.r.name} clause {cl.num}"),
                     "findings": [{"rating": f.rating, "title": f.title} for f in v.r.findings if f.clause.split(".")[0] == cl.num]})

    def key_dates(days: int) -> dict:
        cal = app.calendar()
        return note({"today": cal["today"], "dates": [d for d in cal["dates"] if 0 <= d["days"] <= max(1, min(int(days), 730))]})

    return [
        Tool("list_contracts", "Every contract in the repository: id, name, client, type, status, value, risk score (0-100), dates.", {}, list_contracts),
        Tool("search_clauses", "Search every contract's clauses by keywords. Returns the best matching clauses.", {"query": S}, search_clauses),
        Tool("get_clause", "Read one clause of one contract, with the review's findings on it.", {"contract_id": S, "clause": S}, get_clause),
        Tool("key_dates", "Key dates (term ends, renewal notice deadlines, confidentiality ends) in the next N days.", {"days": {"type": "integer"}}, key_dates),
    ]


def problems(raw: dict, app, seen: List[str]) -> List[str]:
    out = []
    known = " ".join(seen) + " " + app.today().isoformat()
    for c in raw.get("citations") or []:
        v = app.views.get(c.get("contract_id", ""))
        if not v:
            out.append(f"citation contract_id {c.get('contract_id')} does not exist")
        elif c.get("clause") and not any(x.num == str(c["clause"]).split(".")[0] for x in v.r.clauses):
            out.append(f"{v.id} has no clause {c.get('clause')}")
    flat = known.replace(",", "")
    nums = set(re.findall(_NUM, flat)) | {n.split(".")[0] for n in re.findall(_NUM, flat)}
    for n in re.findall(_NUM, (raw.get("answer") or "").replace(",", "")):
        if n not in nums:
            out.append(f"the number {n} in the answer is not in anything the tools returned")
    if not (raw.get("answer") or "").strip():
        out.append("the answer is empty")
    return out


def answer(app, q: str) -> dict:
    if app.ai_mode() != "live":
        return fallback(app, q)
    app.guard.scan("ask box", q)
    seen: List[str] = []
    w = app._writer()
    try:
        raw, trace = w.engine.agent("ask", system_blocks(ASK_SYSTEM), "Question: " + q, tools(app, seen), ASK_SCHEMA, effort="medium", max_turns=6)
        bad = problems(raw, app, seen)
        if bad:
            fixed = w.engine.ask("ask repair", system_blocks(ASK_SYSTEM, shared="WHAT THE TOOLS RETURNED\n" + "\n".join(seen)[:60000]),
                                 "Question: " + q + "\n\nYour previous answer:\n" + json.dumps(raw, ensure_ascii=False)
                                 + "\n\nIt failed these checks:\n" + "\n".join(f"- {b}" for b in bad), ASK_SCHEMA, effort="medium", use_cache=False)
            if problems(fixed, app, seen):
                out = fallback(app, q)
                out["note"] = "Claude's answer cited things that are not in the repository, so the search answer is shown."
                return out
            raw = fixed
        return {"mode": "claude", "answer": raw["answer"].strip(), "citations": cite(app, raw.get("citations") or []), "tool_calls": len(trace)}
    except Exception as exc:
        out = fallback(app, q)
        out["note"] = f"Claude could not answer ({type(exc).__name__}); showing the search answer."
        return out
