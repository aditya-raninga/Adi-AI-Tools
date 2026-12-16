"""After signature: the promises each side made (obligations) and the dates that matter (term end, renewal notice deadline,
how long confidentiality and non-solicitation last). Plain pattern matching and date arithmetic: no AI here.

Every obligation keeps the contract's own sentence as evidence and the clause it came from."""
from __future__ import annotations

import calendar
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional

from . import clauses as C
from .models import Clause, Parties

CATEGORIES = {
    "payment": "Payment",
    "invoicing": "Invoicing",
    "reporting": "Reporting",
    "renewal": "Renewal notice",
    "term": "Term",
    "confidentiality": "Confidentiality",
    "non_solicit": "Non-solicitation",
    "warranty": "Warranty",
    "insurance": "Insurance",
    "data": "Data protection",
    "acceptance": "Acceptance",
    "other": "Other",
}

RULES = [  # (category, sentence pattern)
    ("payment", r"\bpay\w*\b.*\bwithin\b.*\bdays?\b|\bnet\s*\d+"),
    ("invoicing", r"\binvoic\w*\b.*\b(monthly|weekly|quarterly|in arrears|in advance|on (signature|completion))\b"),
    ("reporting", r"\b(report|update|summary|review meeting|steering)\b.*\b(every|each|weekly|fortnightly|monthly|quarterly)\b|"
                  r"\b(weekly|fortnightly|monthly|quarterly)\b.*\b(report|update|summary|meeting)\b"),
    ("insurance", r"\bmaintain\b.*\binsurance\b"),
    ("data", r"\bnotify\b.*\b(breach|incident)\b.*\bwithin\b|\bwithin\b.*\bhours?\b.*\b(breach|incident)\b"),
    ("acceptance", r"\b(test|review)\b.*\bdeliverable\b.*\bwithin\b|\bdeemed accepted\b"),
    ("warranty", r"\bwarrants?\b.*\b(months?|days?)\b"),
    ("confidentiality", r"\bconfidential\w*\b.*\b(continues?|surviv\w*)\b|\b(continues?|surviv\w*)\b.*\b(\d+|one|two|three|five) years?\b"),
    ("non_solicit", r"\bsolicit\b|\bemploy\b.*\bemployee\b"),
]


@dataclass
class Obligation:
    id: str
    contract_id: str
    category: str
    owner: str  # us, them or both
    text: str  # the contract's sentence
    clause: str
    cadence: str = ""  # "per invoice", "monthly", "every 2 weeks", "ongoing", "once"
    due: Optional[date] = None  # a fixed date, when the contract gives one
    note: str = ""


@dataclass
class KeyDate:
    contract_id: str
    kind: str  # start, end, renewal_notice, confidentiality_end, non_solicit_end
    label: str
    when: date
    evidence: str = ""
    clause: str = ""


@dataclass
class Terms:
    start: Optional[date] = None
    term_months: Optional[int] = None
    end: Optional[date] = None
    auto_renew: bool = False
    renewal_months: Optional[int] = None
    renewal_notice_days: Optional[int] = None
    evidence: dict = field(default_factory=dict)


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def add_days(d: date, days: int) -> date:
    from datetime import timedelta

    return d + timedelta(days=days)


MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}


def parse_date(text: str) -> Optional[date]:
    """The first date written like 'November 20, 2026', '20 November 2026' or '2026-11-20'."""
    m = re.search(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),?\s+(\d{4})\b", text or "", re.I)
    if m:
        return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    m = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})\b", text or "", re.I)
    if m:
        return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text or "")
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def owner_of(sentence: str, p: Parties) -> str:
    s = re.sub(r"^\s*\d+(?:\.\d+)*\s+", "", sentence)
    if re.match(r"(each|either|both|neither) part(y|ies)", s, re.I):
        return "both"
    us = re.search(rf"\b(the )?{re.escape(p.us)}\b", s, re.I)
    them = re.search(rf"\b(the )?{re.escape(p.them)}\b", s, re.I)
    if us and (not them or us.start() < them.start()):
        return "us"
    if them:
        return "them"
    return "both"


def cadence_of(sentence: str) -> str:
    s = sentence.lower()
    m = re.search(r"every (two|three|four|\d+) weeks", s)
    if m:
        n = {"two": 2, "three": 3, "four": 4}.get(m.group(1), m.group(1))
        return f"every {n} weeks"
    for word, label in (("weekly", "weekly"), ("fortnight", "every 2 weeks"), ("monthly", "monthly"), ("each month", "monthly"),
                        ("every month", "monthly"), ("quarterly", "quarterly"), ("each invoice", "per invoice"), ("annually", "yearly")):
        if word in s:
            return label
    if re.search(r"\binvoice\b", s):
        return "per invoice"
    if re.search(r"\bmaintain|at all times|throughout\b", s):
        return "ongoing"
    return "when triggered"


def terms(text: str, clauses: List[Clause]) -> Terms:
    t = Terms()
    sents = C.sentences(text)
    for s in sents:
        if t.start is None and re.search(r"\b(made on|dated|effective|starts? on|commenc\w+ on|start date)\b", s, re.I):
            d = parse_date(s)
            if d:
                t.start, t.evidence["start"] = d, s
        if t.term_months is None and re.search(r"\b(continues? for|term of|for an? (initial )?(period|term) of|initial term)\b", s, re.I) \
                and not re.search(r"confidential|solicit|warrant", s, re.I):
            m = C.months_in(s)
            if m:
                t.term_months, t.evidence["term"] = m, s
        if t.end is None and re.search(r"\b(ends? on|expires? on|until)\b", s, re.I) and not re.search(r"confidential|solicit", s, re.I):
            d = parse_date(s)
            if d:
                t.end, t.evidence["end"] = d, s
        if not t.auto_renew and re.search(r"automatic\w*\s+renew|renew\w*\s+automatic|auto-?renew", s, re.I):
            t.auto_renew = True
            t.renewal_notice_days = C.days_in(s)
            m = re.search(r"successive (\d+)-month", s)
            t.renewal_months = int(m.group(1)) if m else C.months_in(s)
            t.evidence["renewal"] = s
    if t.end is None and t.start and t.term_months:
        t.end = add_days(add_months(t.start, t.term_months), -1)
    return t


def extract(contract_id: str, text: str, clauses: List[Clause], parties: Parties) -> List[Obligation]:
    out: List[Obligation] = []
    seen = set()
    for s in C.sentences(text):
        if not re.search(r"\b(shall|will|must|agrees? to|is to|continues?|invoiced)\b", s, re.I):
            continue
        for cat, rx in RULES:
            if re.search(rx, s, re.I):
                key = (cat, s)
                if key in seen:
                    break
                seen.add(key)
                oid = "OB-" + hashlib.sha1(f"{contract_id}|{s}".encode("utf-8")).hexdigest()[:8]
                out.append(Obligation(oid, contract_id, cat, owner_of(s, parties), s, C.clause_of(clauses, s), cadence_of(s)))
                break
    return out


def key_dates(contract_id: str, t: Terms, obligations: List[Obligation]) -> List[KeyDate]:
    out: List[KeyDate] = []
    if t.start:
        out.append(KeyDate(contract_id, "start", "Starts", t.start, t.evidence.get("start", "")))
    if t.end:
        label = "Current term ends" + (" (renews automatically)" if t.auto_renew else "")
        out.append(KeyDate(contract_id, "end", label, t.end, t.evidence.get("term") or t.evidence.get("end", "")))
        if t.auto_renew and t.renewal_notice_days:
            out.append(KeyDate(contract_id, "renewal_notice", f"Last day to give {t.renewal_notice_days} days' notice to stop the renewal",
                               add_days(t.end, -t.renewal_notice_days), t.evidence.get("renewal", "")))
        for ob in obligations:
            if ob.category in ("confidentiality", "non_solicit"):
                m = C.months_in(ob.text)
                if m and re.search(r"\bafter\b", ob.text, re.I):
                    when = add_months(t.end, m)
                    kind = "confidentiality_end" if ob.category == "confidentiality" else "non_solicit_end"
                    label = "Confidentiality duty ends" if ob.category == "confidentiality" else "No-hiring restriction ends"
                    out.append(KeyDate(contract_id, kind, label, when, ob.text, ob.clause))
                    ob.due = when
    return out


def roll_forward(t: Terms, today: date) -> Terms:
    """A signed auto-renewing contract whose first term has passed is in a renewal term now: move the end to the current term."""
    if t.auto_renew and t.end and t.end < today and t.renewal_months:
        end = t.end
        while end < today:
            end = add_months(end, t.renewal_months)
        t.end = end
        t.evidence["rolled"] = True
    return t
