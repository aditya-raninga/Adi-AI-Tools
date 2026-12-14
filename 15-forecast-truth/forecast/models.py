"""Deals and buyer activity, plus the CSV/JSON loaders."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CATEGORIES = ("commit", "best_case", "pipeline", "omitted")
CATEGORY_LABELS = {"commit": "Commit", "best_case": "Best case", "pipeline": "Pipeline", "omitted": "Omitted"}


@dataclass
class Deal:
    id: str
    name: str
    company: str = ""
    owner: str = ""
    stage: str = ""
    amount: float = 0.0
    close_date: Optional[date] = None
    created: Optional[date] = None
    category: str = "pipeline"
    probability: Optional[float] = None  # the CRM's (claimed) probability, 0-100
    next_step: str = ""
    next_step_date: Optional[date] = None
    status: str = "open"  # open, won, lost
    closed_on: Optional[date] = None
    contacts: List[str] = field(default_factory=list)  # buyer emails
    close_history: List[Tuple[date, date]] = field(default_factory=list)  # (changed on, close date)
    stage_history: List[Tuple[date, str]] = field(default_factory=list)  # (changed on, stage)
    category_history: List[Tuple[date, str]] = field(default_factory=list)
    last_activity: Optional[date] = None
    source: str = ""
    url: str = ""


@dataclass
class Activity:
    id: str
    deal: str
    when: datetime
    kind: str  # email, meeting, call, note
    side: str  # buyer or us
    who: str
    text: str
    subject: str = ""

    def api(self) -> dict:
        return {"id": self.id, "deal": self.deal, "when": self.when.isoformat(), "kind": self.kind, "side": self.side, "who": self.who,
                "subject": self.subject, "text": self.text}


@dataclass
class Dataset:
    deals: List[Deal] = field(default_factory=list)
    activities: List[Activity] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def deal(self, key: str) -> Optional[Deal]:
        k = (key or "").strip().lower()
        for d in self.deals:
            if d.id.lower() == k:
                return d
        hits = [d for d in self.deals if k and (k in d.name.lower() or k in d.company.lower()) and d.status == "open"]
        return hits[0] if len(hits) == 1 else None

    def activity(self, aid: str) -> Optional[Activity]:
        idx = getattr(self, "_aidx", None)
        if idx is None or len(idx) != len(self.activities):
            idx = {a.id: a for a in self.activities}
            self._aidx = idx
        return idx.get(aid)

    def activities_of(self, deal_id: str) -> List[Activity]:
        return sorted((a for a in self.activities if a.deal == deal_id), key=lambda a: a.when)


def parse_day(v) -> Optional[date]:
    if v is None or v == "":
        return None
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    s = str(v).strip()
    if re.fullmatch(r"\d{12,14}", s):  # epoch milliseconds (HubSpot)
        return datetime.fromtimestamp(int(s) / 1000, tz=timezone.utc).date()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
        except ValueError:
            continue
    return None


def parse_when(v: str) -> datetime:
    v = (v or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        v += "T12:00:00"
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def money(v) -> float:
    s = re.sub(r"[^\d.\-]", "", str(v or ""))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def category_value(v: str) -> str:
    k = re.sub(r"[^a-z]", "", (v or "").lower())
    if k in ("commit", "committed", "closed"):
        return "commit"
    if k in ("bestcase", "best", "upside", "probable"):
        return "best_case"
    if k in ("omitted", "omit", "excluded"):
        return "omitted"
    return "pipeline"


def history(points: List[Tuple[Optional[date], object]]) -> list:
    out: list = []
    for when, value in sorted((p for p in points if p[0] and p[1]), key=lambda p: p[0]):
        if not out or out[-1][1] != value:
            out.append((when, value))
    return out


def read_csv_text(text: str) -> List[Dict[str, str]]:
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text.lstrip("﻿")))]


DEAL_COLUMNS = ["id", "name", "company", "owner", "stage", "amount", "close_date", "created", "category", "probability", "next_step",
                "next_step_date", "status", "closed_on", "contacts", "close_date_history", "stage_history"]
ACTIVITY_COLUMNS = ["deal_id", "when", "kind", "side", "who", "subject", "text"]


def _pairs(text: str, value_parser) -> list:
    """'2026-09-01:2026-10-15; 2026-10-02:2026-11-30' -> [(changed on, value), ...]"""
    out = []
    for part in re.split(r"[;|]", text or ""):
        if ":" in part:
            when, val = part.split(":", 1)
            w, v = parse_day(when.strip()), value_parser(val.strip())
            if w and v:
                out.append((w, v))
    return out


def from_csv_folder(folder: Path) -> Dataset:
    ds = Dataset()
    p = Path(folder) / "deals.csv"
    if not p.is_file():
        return ds
    for n, r in enumerate(read_csv_text(p.read_text(encoding="utf-8")), start=2):
        if not r.get("name"):
            continue
        prob = r.get("probability", "")
        d = Deal(id=r.get("id") or f"D-{n}", name=r["name"], company=r.get("company", ""), owner=r.get("owner", ""), stage=r.get("stage", ""),
                 amount=money(r.get("amount")), close_date=parse_day(r.get("close_date")), created=parse_day(r.get("created")),
                 category=category_value(r.get("category", "")), probability=money(prob) if prob else None, next_step=r.get("next_step", ""),
                 next_step_date=parse_day(r.get("next_step_date")), status=(r.get("status") or "open").lower(), closed_on=parse_day(r.get("closed_on")),
                 contacts=[c.strip().lower() for c in re.split(r"[;,]", r.get("contacts", "")) if c.strip()], source="CSV")
        if d.status not in ("open", "won", "lost"):
            ds.notes.append(f"deals.csv row {n}: status '{d.status}' is not open, won or lost; treated as open.")
            d.status = "open"
        d.close_history = history(_pairs(r.get("close_date_history", ""), parse_day))
        d.stage_history = history(_pairs(r.get("stage_history", ""), lambda x: x))
        ds.deals.append(d)
    a = Path(folder) / "activities.csv"
    if a.is_file():
        ids = {d.id for d in ds.deals}
        for n, r in enumerate(read_csv_text(a.read_text(encoding="utf-8")), start=2):
            if r.get("deal_id") not in ids:
                ds.notes.append(f"activities.csv row {n}: deal_id '{r.get('deal_id')}' is not in deals.csv; skipped.")
                continue
            try:
                ds.activities.append(Activity(id=f"A-{len(ds.activities) + 1:04d}", deal=r["deal_id"], when=parse_when(r.get("when", "")),
                                              kind=r.get("kind") or "email", side="us" if r.get("side", "").lower() in ("us", "team", "ours") else "buyer",
                                              who=r.get("who", ""), text=r.get("text", ""), subject=r.get("subject", "")))
            except ValueError as exc:
                ds.notes.append(f"activities.csv row {n}: {exc}")
    return ds
