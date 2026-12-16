"""Redlines: a word-level diff of each proposed change, written into Word documents as real tracked changes (w:del / w:ins with an
author, date and id), so the other side or your lawyer can accept or reject each one in Word's Review tab.

- write_markup: the contract itself, with every accepted redline marked up in place.
- write_docx: the review (verdict, risk table, negotiation list with the same redlines, draft email)."""
from __future__ import annotations

import difflib
import html
import re
from datetime import date
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from . import clauses as C
from .docx import Docx, Run
from .models import PRIORITY, Finding, Result

NOTICE = ("Not legal advice. This is an automated first read to help you spot risks and prepare to negotiate. It can miss things or get "
          "them wrong, and it doesn't know the law where you are. Before you sign anything important, have a qualified lawyer review it.")
RATING_WORD = {"high": "High", "medium": "Medium", "low": "Low", "ok": "Fine"}


def _e(text) -> str:
    return html.escape(str(text if text is not None else ""))


def _strip_num(text: str) -> str:
    return re.sub(r"^\s*\d+(?:\.\d+)+\s+", "", text or "")


def diff(original: str, replacement: str) -> List[Tuple[str, str]]:
    """Word-level redline: a list of (text, kind) where kind is '', 'del' or 'ins'."""
    a, b = _strip_num(original).split(), _strip_num(replacement).split()
    if not a:
        return [(" ".join(b), "ins")]
    if not b:
        return [(" ".join(a), "del")]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if sm.ratio() < 0.35:  # mostly rewritten: show the old and the new in full
        return [(" ".join(a), "del"), (" ".join(b), "ins")]
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append((" ".join(a[i1:i2]), ""))
        if op in ("delete", "replace"):
            out.append((" ".join(a[i1:i2]), "del"))
        if op in ("insert", "replace"):
            out.append((" ".join(b[j1:j2]), "ins"))
    return out


def diff_html(original: str, replacement: str) -> str:
    lead = "<b>Add:</b> " if not original else "<b>Delete:</b> " if not replacement else ""
    return lead + " ".join(f"<{k}>{_e(t)}</{k}>" if k else _e(t) for t, k in diff(original, replacement))


def tracked(pieces: List[Tuple[str, str]]) -> List[Run]:
    """Word runs for a word-level diff: deleted words as tracked deletions, proposed words as tracked insertions. Each piece carries
    its own trailing space, so accepting or rejecting every change leaves clean single spaces."""
    accepted = [k != "del" for _, k in pieces]
    rejected = [k != "ins" for _, k in pieces]
    runs: List[Run] = []
    for i, (t, k) in enumerate(pieces):
        runs.append((t, {"del": "D", "ins": "I"}.get(k, "")))
        # The space after a piece belongs to whichever view (all accepted, all rejected) shows both it and something after it.
        a = accepted[i] and any(accepted[i + 1:])
        r = rejected[i] and any(rejected[i + 1:])
        if a or r:
            runs.append((" ", "" if a and r else "I" if a else "D"))
    return runs


def diff_runs(original: str, replacement: str) -> Sequence[Run]:
    lead: List[Run] = [("Add: ", "b")] if not original else [("Delete: ", "b")] if not replacement else []
    return lead + tracked(diff(original, replacement))


def _span(line: str, original: str) -> Optional[Tuple[int, int]]:
    """Where `original` sits in one line of the contract, allowing for different quote marks and spacing."""
    words = [re.escape(w) for w in original.split()]
    if not words:
        return None
    rx = r"\s+".join(words)
    rx = re.sub(r"(\\?['’‘])", "['’‘]", rx)
    rx = re.sub(r'(\\?["“”])', '["“”]', rx)
    m = re.search(rx, line)
    return (m.start(), m.end()) if m else None


def write_markup(r: Result, s, path: Path, as_of: date) -> Tuple[int, int]:
    """The contract itself, with every redline as a Word tracked change in place: the other side can accept or reject each one.
    Returns (changes placed, redlines that could not be placed in a single line, which stay in the review document)."""
    d = Docx(date=f"{as_of.isoformat()}T00:00:00Z")
    if s.demo:
        d.para(("DEMO: made-up companies, people and numbers. Not real data.", "b"), small=True)
    pending = [(rl, f) for f in r.findings if f.rating != "ok" for rl in f.redlines if rl.original]
    additions = [(rl, f) for f in r.findings if f.rating != "ok" for rl in f.redlines if not rl.original and rl.replacement]
    placed, used = 0, set()
    current = ""

    def flush_additions(clause: str) -> None:
        nonlocal placed
        for rl, f in additions:
            if id(rl) not in used and (f.clause or "").split(".")[0] == clause:
                d.para(*tracked([(rl.replacement, "ins")]))
                used.add(id(rl))
                placed += 1

    for line in r.doc.text.splitlines():
        if not line.strip():
            continue
        h = C._heading(line)
        if h:
            flush_additions(current)
            current = h[0]
            d.heading(line.strip().lstrip("#").strip(), 2)
            continue
        spans = []
        for rl, f in pending:
            if id(rl) in used:
                continue
            orig = re.sub(r"^\s*\d+(?:\.\d+)+\s+", "", rl.original)  # a sub-clause number at the start stays as it is
            sp = _span(line, orig)
            if sp and not any(a < sp[1] and sp[0] < b for a, b, _ in spans):
                spans.append((sp[0], sp[1], rl))
        runs: List[Run] = []
        pos = 0
        for a, b, rl in sorted(spans, key=lambda x: x[0]):
            runs.append(line[pos:a])
            runs += tracked([(t, k) for t, k in diff(line[a:b], re.sub(r"^\s*\d+(?:\.\d+)+\s+", "", rl.replacement))])
            pos = b
            used.add(id(rl))
            placed += 1
        runs.append(line[pos:])
        d.para(*[x for x in runs if x])
    flush_additions(current)
    for rl, f in additions:  # a new clause with no clause number to sit under goes at the end
        if id(rl) not in used:
            d.para(*tracked([(rl.replacement, "ins")]))
            used.add(id(rl))
            placed += 1
    d.save(path)
    return placed, sum(1 for rl, _ in pending if id(rl) not in used)


def _clause(f: Finding) -> str:
    return f"clause {f.clause}" if f.clause else ("not in the contract" if not f.quote else "")



def stem_for(r: Result, s, as_of: date) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", Path(r.doc.source or r.name).stem.lower()).strip("-")[:60] or "contract"
    return f"{slug}-review-{as_of:%Y-%m-%d}" + ("-demo" if s.demo else "")


def write_docx(r: Result, s, path: Path, as_of: date) -> None:
    d = Docx(date=f"{as_of.isoformat()}T00:00:00Z")
    if s.demo:
        d.para(("DEMO: made-up companies, people and numbers. Not real data.", "b"), small=True)
    d.title(f"Contract review: {r.name}")
    d.para(" · ".join(x for x in (r.doc.source, f"You: the {r.parties.us}" + (f" ({r.parties.us_name})" if r.parties.us_name else ""),
                                  f"value {s.symbol}{r.value:,.0f} a year" if r.value else "") if x), small=True)
    d.para((NOTICE, "b"))
    d.heading(r.verdict, 1)
    d.para(r.headline)
    if r.summary:
        d.para(r.summary)
    d.heading("Risk summary", 1)
    d.table([["Subject", "Rating", "Issue", "Clause"]] + [[C.label(f.area), RATING_WORD[f.rating], f.title, f.clause or "–"] for f in r.findings],
            widths=[1900, 1000, 5300, 1400])
    d.heading("Negotiation list", 1)
    d.para("Each redline is a Word tracked change: the contract's wording to remove is a tracked deletion, the wording to propose a tracked "
           "insertion. The marked-up contract (the -marked-up.docx file) has the same changes in place in the contract itself.", small=True)
    for rating in ("high", "medium", "low"):
        xs = [f for f in r.findings if f.rating == rating]
        if not xs:
            continue
        d.heading(PRIORITY[rating], 2)
        for f in xs:
            d.para((f.title, "b"), f"  ({C.label(f.area)}" + (f", {_clause(f)})" if _clause(f) else ")"))
            if f.why:
                d.para(f.why)
            for rl in f.redlines:
                d.para(*diff_runs(rl.original, rl.replacement))
            if f.ask:
                d.para(("Ask for: ", "b"), f.ask, (" Could settle for: ", "b") if f.fallback else "", f.fallback or "")
    ok = [f for f in r.findings if f.rating == "ok"]
    if ok:
        d.heading("Fine as written", 2)
        for f in ok:
            d.bullet((C.label(f.area) + ": ", "b"), f.title)
    if r.email.get("body"):
        d.heading("Draft email to the other side", 1)
        d.para(("Subject: ", "b"), r.email.get("subject", ""))
        d.para(r.email["body"])
    d.para(NOTICE, small=True)
    d.save(path)

