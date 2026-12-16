from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

RATINGS = ["high", "medium", "low", "ok"]  # most to least serious
PRIORITY = {"high": "Must change", "medium": "Should change", "low": "Nice to have", "ok": "Fine as it is"}


class Notes:
    """Plain-English notes about missing, skipped or doubtful data, shown in the report."""

    def __init__(self) -> None:
        self.items: List[str] = []

    def add(self, text: str) -> None:
        if text not in self.items:
            self.items.append(text)


@dataclass
class Doc:
    title: str
    text: str
    source: str = ""


@dataclass
class Clause:
    num: str  # "9", or "" if the contract has no numbering
    heading: str
    text: str
    areas: List[str] = field(default_factory=list)


@dataclass
class Parties:
    us: str  # the defined term for you in the contract, e.g. "Supplier"
    them: str  # e.g. "Client"
    us_name: str = ""  # the full name, e.g. "Brightwork Studio Ltd"
    them_name: str = ""
    side: str = "supplier"  # supplier: you provide the services; customer: you buy them


@dataclass
class Redline:
    original: str  # the exact words in the contract ("" to add a new clause)
    replacement: str  # what you'd like it to say ("" to delete)
    reason: str = ""


@dataclass
class Finding:
    area: str
    rating: str  # high, medium, low or ok
    title: str  # one line: the risk in plain words
    quote: str  # the words in the contract that show it ("" if the contract is silent)
    why: str  # what it means for you
    redlines: List[Redline] = field(default_factory=list)
    ask: str = ""  # what to ask for
    fallback: str = ""  # what you could settle for
    source: str = "rules"  # rules or claude
    clause: str = ""  # clause number


@dataclass
class Result:
    name: str
    doc: Doc
    clauses: List[Clause]
    parties: Parties
    value: Optional[float]  # contract value, a year
    value_text: str  # where the value came from
    findings: List[Finding]
    payment_days: Optional[int] = None
    headline: str = ""
    verdict: str = ""
    email: Dict[str, str] = field(default_factory=dict)  # subject, body: a draft to the other side
    summary: str = ""  # Claude's (or plain) one-paragraph summary of the contract
