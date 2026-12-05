"""Pages and accounts."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional, Tuple


class Notes:
    """Plain-English notes about pages that were skipped or could not be read."""

    def __init__(self) -> None:
        self.items: List[str] = []

    def add(self, text: str) -> None:
        if text not in self.items:
            self.items.append(text)


@dataclass
class Page:
    id: str  # S1, S2... (Y1 for your own notes)
    url: str
    title: str
    text: str  # readable text, one block per line
    fetched: Optional[date] = None
    description: str = ""
    blocks: List[Tuple[str, str]] = field(default_factory=list)
    links: List[Tuple[str, str]] = field(default_factory=list)
    kind: str = "web"  # web or "you" (your private notes)
    hidden_chars: int = 0  # text hidden from people that was left out
    flags: List[str] = field(default_factory=list)  # phrases aimed at an AI

    @property
    def site(self) -> str:
        from urllib.parse import urlparse
        return urlparse(self.url).netloc.replace("www.", "") if self.url.startswith("http") else "your notes"


@dataclass
class Account:
    name: str
    slug: str
    kind: str = "client"
    website: str = ""
    contact: str = ""
    purpose: str = ""
    suggested: List[str] = field(default_factory=list)
    pages: List[Page] = field(default_factory=list)

    def page(self, pid: str) -> Optional[Page]:
        return next((p for p in self.pages if p.id == pid), None)

    @property
    def public(self) -> List[Page]:
        return [p for p in self.pages if p.kind != "you"]
