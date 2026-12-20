"""Grounding checks for Claude's text: every number, date and record ID must come from the computed facts.

Code computes the metrics; Claude only explains them. These helpers collect every number the code produced
(walking the facts JSON), then check each number Claude writes against that set, allowing only honest rounding
(a fact of 4.23 may be written as 4.2 or 4; never as 5). The check also returns, per number, which fact it
matched, so the page can show a "verified" mark with its source.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
# (?<![A-Za-z\d.]) so IDs like KES-12 or P12 never leak digits into the number check.
NUM_RE = re.compile(r"(?<![A-Za-z\d.\-_/#])[-−]?\$?\d+(?:,\d{3})*(?:\.\d+)?(?![\d])")
DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|"
                     r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})(?:st|nd|rd|th)?\b", re.I)
# Small counting words are fine ("two loops", "1 in 4"): these integers are always allowed.
FREE_INTS = {0, 1, 2, 3, 4, 5, 10, 100}


def to_float(token: str) -> Optional[float]:
    t = token.replace(",", "").replace("$", "").replace("−", "-").strip()
    try:
        return float(t)
    except ValueError:
        return None


class Facts:
    """Every number (and date) in a facts structure, with the path where it was found."""

    def __init__(self, *sources: Any):
        self.values: Dict[float, str] = {}
        self.dates: Set[Tuple[int, int]] = set()
        for src in sources:
            self._walk(src, "")

    def add(self, value: float, path: str) -> None:
        if isinstance(value, bool):
            return
        v = float(value)
        self.values.setdefault(round(v, 6), path)
        if 0 < abs(v) <= 1 and path and not path.endswith("_count"):
            self.values.setdefault(round(v * 100, 6), path + " (as %)")  # rates stored as 0.23 may be written 23%

    def _walk(self, obj: Any, path: str) -> None:
        if isinstance(obj, bool) or obj is None:
            return
        if isinstance(obj, (int, float)):
            self.add(obj, path)
        elif isinstance(obj, str):
            for m in NUM_RE.finditer(obj):
                f = to_float(m.group(0))
                if f is not None:
                    self.add(f, path)
            for d in dates_in(obj):
                self.dates.add(d)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                self._walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(obj, (list, tuple)):
            for i, v in enumerate(obj):
                self._walk(v, f"{path}[{i}]")

    def match(self, token: str) -> Optional[str]:
        x = to_float(token)
        if x is None:
            return None
        decimals = len(token.split(".", 1)[1]) if "." in token else 0
        if abs(x) in FREE_INTS and decimals == 0:
            exact = self.values.get(round(x, 6)) or self.values.get(round(-x, 6))
            return exact or "plain count"
        for cand in (x, -x):
            hit = self.values.get(round(cand, 6))
            if hit:
                return hit
        tol = 0.5 * 10 ** (-decimals) + 1e-9
        best = None
        for v, path in self.values.items():
            if abs(abs(v) - abs(x)) <= tol and (decimals > 0 or abs(v) >= 1):
                best = path
                break
        return best


def dates_in(text: str) -> List[Tuple[int, int]]:
    out = []
    for m in DATE_RE.finditer(text or ""):
        if m.group(1):
            out.append((int(m.group(2)), int(m.group(3))))
        elif m.group(4):
            out.append((MONTHS.index(m.group(5).lower()[:3]) + 1, int(m.group(4))))
        else:
            out.append((MONTHS.index(m.group(6).lower()[:3]) + 1, int(m.group(7))))
    return out


def strip_dates(text: str) -> str:
    return DATE_RE.sub(" ", text or "")


def check_text(where: str, text: str, facts: Facts, id_re: Optional[re.Pattern] = None,
               known_ids: Iterable[str] = ()) -> List[str]:
    """Problems with one piece of Claude text: numbers, dates and IDs that are not in the facts."""
    problems: List[str] = []
    known = set(known_ids)
    for mo, day in dates_in(text):
        if (mo, day) not in facts.dates:
            problems.append(f'{where}: the date "{MONTHS[mo - 1].title()} {day}" is not in the data')
    body = strip_dates(text)
    if id_re is not None:
        for m in id_re.finditer(body):
            if m.group(0) not in known:
                problems.append(f"{where}: {m.group(0)} is not a record in the data")
        body = id_re.sub(" ", body)
    for m in NUM_RE.finditer(body):
        if facts.match(m.group(0)) is None:
            problems.append(f'{where}: the number "{m.group(0).replace(",", "")}" does not match any computed figure')
    return problems


def annotate(text: str, facts: Facts, id_re: Optional[re.Pattern] = None) -> List[dict]:
    """Splits text into spans for the page: plain text, and numbers marked with the fact they were checked against."""
    spans: List[dict] = []
    masked = text
    if id_re is not None:
        masked = id_re.sub(lambda m: "#" * len(m.group(0)), text)
    masked = DATE_RE.sub(lambda m: "#" * len(m.group(0)), masked)
    pos = 0
    for m in NUM_RE.finditer(masked):
        src = facts.match(m.group(0))
        if m.start() > pos:
            spans.append({"t": text[pos:m.start()]})
        spans.append({"t": text[m.start():m.end()], "num": True, "fact": src or "", "ok": src is not None})
        pos = m.end()
    if pos < len(text):
        spans.append({"t": text[pos:]})
    return spans
