"""Claude reviews the contract from your side, against your standards, clause by clause.

1. Clause reviews. The contract is split into chunks of a few whole clauses (token-aware: a chunk never holds more than about
   3,000 tokens of contract text, and a very long clause is split across chunks of its own). Each chunk is one request. Every request
   shares the same system prompt: the instructions, then your playbook (your side, the contract value, your standards, the rule
   check's findings) and the contract's outline, with a cache breakpoint, so only the first request pays full price for it. The
   chunk's own clauses go in the user turn. Rating risk is the judgement-heavy part, so these run at high effort. With --batch the
   chunks go as one Message Batch at half price.
2. Wrap-up. From the checked findings (not the contract text), Claude writes the summary and a draft email to the other side, and
   adds risks that come from what the contract leaves out.

Every quote and every word to change must be in the clauses that request was given, and every number in the contract, your
standards or the figures the tool worked out. When something fails, Claude is told exactly what and gets one chance to fix it;
whatever still fails is dropped, and the plain rule checks stay as a safety net: a high risk they find is never hidden.
The checked review is saved, so the same contract is only paid for once.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from . import clauses as C
from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .config import MODEL_PRICES
from .models import RATINGS, Finding, Redline, Result

S = {"type": "string"}


def _obj(props) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


CLAUSE_SYSTEM = """You review a contract for a small business owner, from their side, before they sign. You are not their lawyer and don't give legal advice; you help them see the risks and prepare to negotiate.

The shared material below is their playbook (which party they are, the contract's value, their standards and the findings of a simple rule check) and the contract's outline. Each request gives you a few of the contract's clauses. Review only those clauses.
For every term in them that matters, especially liability, intellectual property, termination, payment terms, auto-renewal and indemnity, plus anything else unusual, give:
  area (one of the listed keys), rating ("high": don't sign without changing it; "medium": should change; "low": nice to change; "ok": fine as written),
  title (the risk in a few plain words, from their side), quote (the words that show it, copied exactly from the clauses given),
  why (one or two sentences on what it means for them in practice), original (the exact words to change, copied from the clauses given),
  replacement (the wording to propose instead, in the contract's style and defined terms; "" to delete), ask (what to ask for, in a few words, neutral enough to send to the other side),
  fallback (what they could settle for).
Confirm, correct or add to the rule check: it can miss things and can be wrong. Use only numbers from the contract, their standards and the figures given. Plain English, no legal jargon. Return an empty list if nothing in these clauses matters."""

WRAPUP_SYSTEM = """You finish a contract review for a small business owner, from their side. You are not their lawyer and don't give legal advice.
You get their playbook, the contract's outline, and the checked findings of a clause-by-clause review. Write:
- summary: two or three sentences: what the contract is, the overall balance, and the biggest issue.
- missing: risks that come from what the contract does NOT say (for example no cap on liability at all, no payment for work in progress on termination), in the same shape as the findings, with quote and original both "" and replacement the clause to add. Only if the outline shows no clause covers it. Empty if none.
- email_subject and email_body: a short, friendly, firm email to the other side listing the changes that matter most (by clause number), saying the rest is acceptable, and suggesting a call. Plain text, no sign-off name.
Use only numbers from the findings, the playbook and the outline. Plain English, no legal jargon."""


def _finding_schema() -> dict:
    return _obj({"area": {"type": "string", "enum": list(C.AREAS) + ["other"]}, "rating": {"type": "string", "enum": RATINGS}, "title": S, "quote": S,
                 "why": S, "original": S, "replacement": S, "ask": S, "fallback": S})


def clause_schema() -> dict:
    return _obj({"findings": {"type": "array", "items": _finding_schema()}})


def wrapup_schema() -> dict:
    return _obj({"summary": S, "missing": {"type": "array", "items": _finding_schema()}, "email_subject": S, "email_body": S})


DOWN_ERRORS = ("APIConnectionError", "AuthenticationError", "PermissionDeniedError")


class Writer:
    """All Claude calls go through one Engine: cached shared playbook, effort per pass, the repair loop, batching and telemetry."""

    def __init__(self, api_key: str, model: str, client=None, cache_dir: Optional[Path] = None):
        self.engine = Engine(api_key, model, MODEL_PRICES, cache_dir=cache_dir, client=client)
        self.model = model
        self.down = ""  # set when Claude can't be reached or the key is refused, so the rest of the run doesn't keep trying

    @property
    def cost(self) -> float:
        return self.engine.cost

    def note_failure(self, exc: Exception) -> bool:
        if type(exc).__name__ in DOWN_ERRORS:
            self.down = self.down or f"{type(exc).__name__}: {exc}"
            return True
        return False


def _n(text: str) -> str:
    t = re.sub(r"[‘’]", "'", text or "").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", t).strip().lower()


def quote_in(q: str, src: str) -> bool:
    q = _n(q).strip(" .,;:\"")
    return len(q) >= 8 and q in _n(src)


_NUM = r"(?<![A-Za-z\d.])\d+(?:\.\d+)?"


def bad_numbers(text: str, src: str) -> List[str]:
    known = set(re.findall(_NUM, src.replace(",", "")))
    known |= {k.split(".")[0] for k in known}
    return [n for n in re.findall(_NUM, (text or "").replace(",", "")) if n not in known]


def numbers_ok(text: str, src: str) -> bool:
    return not bad_numbers(text, src)


def facts(r: Result, s) -> str:
    p = r.parties
    lines = [f"They are the {p.us}" + (f" ({p.us_name})" if p.us_name else "") + f" and the other side is the {p.them}" + (f" ({p.them_name})" if p.them_name else "")
             + f": they {'provide the services' if p.side == 'supplier' else 'buy the services'}.",
             f"Contract value, a year: {s.symbol}{r.value:,.0f}" if r.value else "Contract value: not known.",
             f"Their standards: liability capped at {s.liability_cap_months} months of fees; payment within {s.payment_days} days; at most "
             f"{s.renewal_notice_days} days' notice to stop an auto-renewal; at least {s.termination_notice_days} days' notice for the other side to end for "
             f"convenience; non-solicitation at most {s.non_solicit_months} months; warranty at most {s.warranty_days} days."]
    if p.side == "supplier" and r.payment_days and r.value:
        lines.append(f"At {r.payment_days} days' payment, unpaid work at any time is about {s.symbol}{round(r.value * r.payment_days / 365, -3):,.0f}.")
    lines.append("Area keys: " + ", ".join(f"{k} ({C.label(k)})" for k in C.AREAS) + ", other.")
    return "\n".join(lines)


def playbook(r: Result, s, plain: List[Finding]) -> str:
    """The shared, cached block: facts, standards, the rule check and the outline. Identical for every chunk of one contract."""
    rule = "\n".join(f"- [{f.rating}] {C.label(f.area)}" + (f", clause {f.clause}" if f.clause else "") + f": {f.title}" for f in plain)
    return (f"PLAYBOOK\n{facts(r, s)}\n\nRULE CHECK FINDINGS (for the whole contract)\n{rule or 'none'}\n\n"
            f"CONTRACT OUTLINE: {r.name}\n" + untrusted(C.outline(r.clauses), f"outline of {r.doc.source or r.name}"))


def chunk_prompt(r: Result, label: str, text: str) -> str:
    return f"Review {label} of the contract.\n\n" + untrusted(text, f"{label} of {r.doc.source or r.name}")


def scan_contract(r: Result, guard: GuardLog) -> None:
    for c in r.clauses:
        guard.scan(f"{r.doc.source or r.name}, clause {c.num or c.heading}", c.text)


# --------------------------------------------------------------------------- checks

def finding_problems(x: dict, where: str, src: str, known: str, silent: bool = False) -> List[str]:
    out = []
    if x.get("area") not in list(C.AREAS) + ["other"] or x.get("rating") not in RATINGS:
        out.append(f"{where}: area and rating must be from the listed keys.")
    if not x.get("title"):
        out.append(f"{where}: title is missing.")
    for field in ("quote", "original"):
        v = x.get(field) or ""
        if silent and v:
            out.append(f'{where}: a risk from what the contract leaves out must have {field} "", not "{v[:60]}". Quoted risks belong in the clause reviews.')
        elif v and not quote_in(v, src):
            out.append(f'{where}: the {field} "{v[:90]}" is not word for word in the clauses given.')
    for k in ("title", "why", "ask", "fallback", "replacement"):
        for n in bad_numbers(x.get(k, ""), known):
            out.append(f"{where}: the number {n} in {k} is not in the contract, the standards or the figures given.")
    return out


def chunk_problems(raw: dict, text: str, known: str) -> List[str]:
    return [p for i, x in enumerate(raw.get("findings") or []) for p in finding_problems(x, f"findings[{i}]", text, known)]


def wrapup_problems(raw: dict, known: str) -> List[str]:
    out = [p for i, x in enumerate(raw.get("missing") or []) for p in finding_problems(x, f"missing[{i}]", "", known, silent=True)]
    for k in ("summary", "email_subject", "email_body"):
        for n in bad_numbers(raw.get(k, ""), known):
            out.append(f"{k}: the number {n} is not in the findings, the contract or the standards.")
    return out


def to_finding(x: dict, r: Result) -> Finding:
    red = [Redline((x.get("original") or "").strip(), (x.get("replacement") or "").strip())] if (x.get("original") or x.get("replacement")) else []
    q = (x.get("quote") or x.get("original") or "").strip()
    return Finding(x["area"], x["rating"], x["title"].strip(), q, (x.get("why") or "").strip(), red, (x.get("ask") or "").strip(),
                   (x.get("fallback") or "").strip(), "claude", C.clause_of(r.clauses, q))


def check(raw: dict, r: Result, s, errors: List[str]) -> Optional[List[Finding]]:
    """Claude's checked findings from every chunk and the wrap-up, or None if too many failed to rely on."""
    known = facts(r, s) + "\n" + r.doc.text
    texts = dict(C.chunks(r.clauses))
    good, bad = [], 0
    for label, ans in (raw.get("chunks") or {}).items():
        src = texts.get(label, "")
        for x in (ans or {}).get("findings") or []:
            if finding_problems(x, "", src, known):
                bad += 1
            else:
                good.append(to_finding(x, r))
    for x in (raw.get("wrapup") or {}).get("missing") or []:
        if finding_problems(x, "", "", known, silent=True):
            bad += 1
        else:
            good.append(to_finding(x, r))
    if not good or bad > len(good):
        errors.append("Claude's review quoted words that aren't in the contract, or used numbers that aren't in it or your standards, too often to rely on, "
                      "so the review shown is the plain rule check.")
        return None
    if bad:
        errors.append(f"{bad} of Claude's findings still quoted words that aren't in the clauses it was given, or used a number that isn't in the contract "
                      "or your standards, after one repair attempt, so they were left out. The rule check still covers those subjects.")
    return good


def merge(claude: List[Finding], plain: List[Finding]) -> List[Finding]:
    """Claude's findings, plus the rule check's safety net: a high risk it found is kept unless Claude also rates that same clause high,
    and a medium one is kept if Claude found nothing as serious on that subject."""
    out = list(claude)
    for f in plain:
        same = [g for g in claude if g.area == f.area and ((f.clause and g.clause == f.clause) or (f.quote and _n(g.quote)[:40] == _n(f.quote)[:40])
                                                          or (not f.quote and not g.quote))]
        if f.rating == "high" and not any(g.rating == "high" for g in same):
            out.append(f)
        elif f.rating == "medium" and not same and not any(g.area == f.area and RATINGS.index(g.rating) <= 1 for g in claude):
            out.append(f)
    return sorted(out, key=lambda f: (RATINGS.index(f.rating), list(C.AREAS).index(f.area) if f.area in C.AREAS else 99))


def cache_key(r: Result, s) -> str:
    return hashlib.sha1((facts(r, s) + r.doc.text + s.model + f"{C.CHUNK_TOKENS}/{C.CHUNK_CLAUSES}").encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------- the review

def ask_claude(r: Result, s, writer: Writer, batch: bool) -> dict:
    """Runs the clause reviews (in parallel, or as one batch) and then the wrap-up. Returns {"chunks": {...}, "wrapup": {...}}."""
    known = facts(r, s) + "\n" + r.doc.text
    parts = C.chunks(r.clauses)
    texts = dict(parts)
    system = system_blocks(CLAUSE_SYSTEM, shared=playbook(r, s, r.findings))
    jobs = [(label, system, chunk_prompt(r, label, text)) for label, text in parts]
    answers = writer.engine.ask_many("clause review", jobs, clause_schema(), effort="high", batch=batch,
                                     validate=lambda label, raw: chunk_problems(raw, texts[label], known))
    chunks: Dict[str, dict] = {}
    failed: List[str] = []
    for label, ans in answers.items():
        if isinstance(ans, Exception):
            if writer.note_failure(ans):
                raise ans
            failed.append(label)  # one chunk failing doesn't stop the review: the rule check still covers those clauses
            ans = {"findings": []}
        chunks[label] = ans
    if len(failed) == len(parts):
        raise RuntimeError("every clause review failed")
    checked = []
    for label, _ in parts:
        for x in chunks[label].get("findings") or []:
            if not finding_problems(x, "", texts[label], known):
                checked.append(f"- [{x['rating']}] {C.label(x['area'])}, {label}: {x['title']}" + (f" (\"{x.get('original') or x.get('quote')}\")" if x.get("quote") else ""))
    user = ("CHECKED FINDINGS FROM THE CLAUSE REVIEWS\n" + ("\n".join(checked) or "none") + f"\n\nPLAYBOOK\n{facts(r, s)}\n\nCONTRACT OUTLINE\n"
            + untrusted(C.outline(r.clauses), "outline"))
    known_wrap = known + "\n" + user
    wrap = writer.engine.ask("wrap-up", system_blocks(WRAPUP_SYSTEM), user, wrapup_schema(), effort="medium", validate=lambda raw: wrapup_problems(raw, known_wrap))
    return {"chunks": chunks, "wrapup": wrap, "failed": failed}


def review(r: Result, s, writer: Optional[Writer], saved: Optional[dict], cache: Optional[Path], errors: List[str], batch: bool = False) -> int:
    """Replaces the plain findings with Claude's checked review where it passes. Returns how many requests went to Claude this run."""
    raw, sent = None, 0
    cpath = cache / f"{cache_key(r, s)}.json" if cache else None
    if saved is not None:
        raw = (saved.get("contracts") or {}).get(r.doc.source)
    elif cpath and cpath.is_file():
        try:
            raw = json.loads(cpath.read_text(encoding="utf-8"))
        except ValueError:
            raw = None
    if raw is None and writer and not writer.down:
        before = len(writer.engine.telemetry.calls)
        try:
            raw = ask_claude(r, s, writer, batch)
        except Exception as exc:
            if writer.note_failure(exc):
                errors.append(f"Couldn't use Claude ({writer.down}), so this is the plain rule check. Check your internet connection and the key in .env.")
            else:
                errors.append(f"Claude could not review {r.doc.source} ({type(exc).__name__}: {exc}); this is the plain rule check.")
        sent = len(writer.engine.telemetry.calls) - before
    if not raw:
        return sent
    if raw.get("failed"):
        errors.append(f"Claude couldn't review {', '.join(raw['failed'])}; the rule check still covers those clauses.")
    good = check(raw, r, s, errors)
    if good is None:
        return sent
    r.findings = merge(good, r.findings)
    wrap = raw.get("wrapup") or {}
    known = facts(r, s) + "\n" + r.doc.text + "\n" + "\n".join(f.title for f in good)
    if wrap.get("summary") and numbers_ok(wrap["summary"], known):
        r.summary = wrap["summary"].strip()
    body = (wrap.get("email_body") or "").strip()
    if body and numbers_ok(body + " " + wrap.get("email_subject", ""), known):
        r.email = {"subject": wrap.get("email_subject", "").strip() or r.email.get("subject", ""), "body": body + ("\n\nThanks,\n" + s.your_name if s.your_name else ""),
                   "to_name": r.email.get("to_name", "")}
    elif body:
        errors.append("Claude's draft email used a number that isn't in the contract or your standards, so the plain draft is shown.")
    if cpath and sent and writer:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_bytes(json.dumps(raw, indent=1, ensure_ascii=False).encode("utf-8"))
    return sent


def estimate_cost(rs: List[Result], s, batch: bool = False) -> float:
    p_in, p_out = MODEL_PRICES.get(s.model, MODEL_PRICES["claude-opus-5-5"])
    total = 0.0
    for r in rs:
        n = len(C.chunks(r.clauses))
        shared = C.tokens(CLAUSE_SYSTEM + facts(r, s) + C.outline(r.clauses)) + 600
        reviews = (shared * 1.25 + shared * 0.1 * (n - 1) + C.tokens(r.doc.text)) * p_in + 1500 * n * p_out
        total += reviews * (0.5 if batch and n > 1 else 1.0) + (C.tokens(WRAPUP_SYSTEM) + 2500) * p_in + 1500 * p_out
    return total / 1e6
