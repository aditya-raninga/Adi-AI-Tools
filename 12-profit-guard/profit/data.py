"""The data model and the file loaders (CSV and Markdown). Standard library only.

Files in the data folder (demo_data/ for the demo, my_data/ for your own; templates/ has a blank of each):
  projects.csv       id, name, client, type (fixed / retainer / tm), fee, quoted_hours, rate, start, end,
                     percent_complete, margin_floor, pm
  people.csv         name, role, cost_rate, bill_rate, capacity_hours (a week)
  time_entries.csv   id, date, person, project, hours, billable, task, notes  (Harvest/Clockify exports also work)
  invoices.csv       number, date, client, project, amount, status
  messages.csv       id, date, project, from, channel, text     (client requests: emails, Slack, call notes)
  sow/<project id>.md   the signed scope of work for that project
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class Person:
    name: str
    role: str
    cost_rate: float
    bill_rate: float
    capacity: float = 36.0


@dataclass
class Project:
    id: str
    name: str
    client: str
    type: str  # fixed, retainer, tm, internal
    fee: float = 0.0  # fixed: total fee; retainer: monthly fee; tm: budget cap
    quoted_hours: float = 0.0  # fixed: quoted hours; retainer: monthly hours cap
    rate: float = 0.0  # tm: hourly bill rate
    start: Optional[date] = None
    end: Optional[date] = None
    pct_complete: Optional[float] = None
    floor: Optional[float] = None
    pm: str = ""


@dataclass
class Entry:
    id: str
    day: date
    person: str
    project: str  # project id
    hours: float
    billable: bool = True
    task: str = ""
    notes: str = ""


@dataclass
class Invoice:
    number: str
    day: Optional[date]
    client: str
    project: str
    amount: float
    status: str = ""


@dataclass
class Message:
    id: str
    day: Optional[date]
    project: str
    sender: str
    channel: str
    text: str


@dataclass
class Dataset:
    projects: List[Project] = field(default_factory=list)
    people: List[Person] = field(default_factory=list)
    entries: List[Entry] = field(default_factory=list)
    invoices: List[Invoice] = field(default_factory=list)
    messages: List[Message] = field(default_factory=list)
    sow: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def project(self, key: str) -> Optional[Project]:
        k = norm(key)
        for p in self.projects:
            if norm(p.id) == k or norm(p.name) == k:
                return p
        hits = [p for p in self.projects if k and (k in norm(p.name) or k in norm(p.client))]
        return hits[0] if len(hits) == 1 else None

    def person(self, name: str) -> Optional[Person]:
        k = norm(name)
        return next((p for p in self.people if norm(p.name) == k), None)


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def parse_date(value: str) -> Optional[date]:
    v = (value or "").strip()
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%b %d, %Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v[:19], fmt).date()
        except ValueError:
            continue
    return None


def parse_num(value: str) -> Optional[float]:
    v = re.sub(r"[^\d.\-]", "", (value or "").replace(",", ""))
    if not v or v in ("-", "."):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def parse_pct(value: str) -> Optional[float]:
    n = parse_num(value)
    if n is None:
        return None
    return n / 100 if n > 1 else n


def parse_bool(value: str, default: bool = True) -> bool:
    v = (value or "").strip().lower()
    if v in ("yes", "y", "true", "1", "billable"):
        return True
    if v in ("no", "n", "false", "0", "non-billable", "nonbillable"):
        return False
    return default


TYPE_ALIASES = {"fixed": "fixed", "fixed fee": "fixed", "retainer": "retainer", "monthly retainer": "retainer",
                "tm": "tm", "t&m": "tm", "t m": "tm", "time and materials": "tm", "internal": "internal"}


def _rows(text: str) -> List[Dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    out = []
    for row in reader:
        if None in row:
            raise ValueError("CSV row has more fields than the header")
        out.append({norm(k).replace(" ", "_"): (v or "").strip() for k, v in row.items() if k})
    return out


def _pick(row: Dict[str, str], *names: str) -> str:
    for n in names:
        if row.get(n):
            return row[n]
    return ""


def projects_from_csv(text: str) -> List[Project]:
    out = []
    for i, r in enumerate(_rows(text), 1):
        name = _pick(r, "name", "project", "project_name")
        if not name:
            continue
        t = TYPE_ALIASES.get(norm(_pick(r, "type", "billing", "billing_type")), "fixed")
        out.append(Project(id=_pick(r, "id", "project_id") or f"P{i}", name=name, client=_pick(r, "client", "client_name"), type=t,
                           fee=parse_num(_pick(r, "fee", "budget", "monthly_fee")) or 0.0,
                           quoted_hours=parse_num(_pick(r, "quoted_hours", "hours", "monthly_hours")) or 0.0,
                           rate=parse_num(_pick(r, "rate", "bill_rate")) or 0.0,
                           start=parse_date(_pick(r, "start", "start_date")), end=parse_date(_pick(r, "end", "end_date")),
                           pct_complete=parse_pct(_pick(r, "percent_complete", "pct_complete")),
                           floor=parse_pct(_pick(r, "margin_floor")), pm=_pick(r, "pm", "project_manager")))
    return out


def people_from_csv(text: str) -> List[Person]:
    out = []
    for r in _rows(text):
        name = _pick(r, "name", "person")
        if not name:
            continue
        out.append(Person(name=name, role=_pick(r, "role", "title") or "Team", cost_rate=parse_num(_pick(r, "cost_rate", "cost")) or 0.0,
                          bill_rate=parse_num(_pick(r, "bill_rate", "rate")) or 0.0,
                          capacity=parse_num(_pick(r, "capacity_hours", "capacity")) or 36.0))
    return out


def entries_from_csv(text: str, projects: List[Project], start_index: int = 1) -> List[Entry]:
    """Accepts this tool's template and the common Harvest / Clockify / Toggl export columns."""
    by_key = {}
    for p in projects:
        by_key[norm(p.id)] = p.id
        by_key[norm(p.name)] = p.id
    out = []
    for i, r in enumerate(_rows(text), start_index):
        day = parse_date(_pick(r, "date", "spent_date", "start_date"))
        hours = parse_num(_pick(r, "hours", "duration_decimal", "time_decimal"))
        person = _pick(r, "person", "user", "member") or " ".join(x for x in (_pick(r, "first_name"), _pick(r, "last_name")) if x)
        proj = _pick(r, "project", "project_id", "project_name")
        if not day or not hours or not person:
            continue
        pid = by_key.get(norm(proj), proj)
        out.append(Entry(id=_pick(r, "id", "entry_id") or f"T{i:04d}", day=day, person=person, project=pid, hours=hours,
                         billable=parse_bool(_pick(r, "billable", "billable_"), True), task=_pick(r, "task", "category"),
                         notes=_pick(r, "notes", "description", "note")))
    return out


def invoices_from_csv(text: str, projects: List[Project]) -> List[Invoice]:
    by_key = {norm(p.name): p.id for p in projects}
    by_key.update({norm(p.id): p.id for p in projects})
    out = []
    for r in _rows(text):
        amt = parse_num(_pick(r, "amount", "total", "subtotal"))
        if amt is None:
            continue
        proj = _pick(r, "project", "project_id")
        out.append(Invoice(number=_pick(r, "number", "invoice_number", "id"), day=parse_date(_pick(r, "date", "issue_date")),
                           client=_pick(r, "client", "contact"), project=by_key.get(norm(proj), proj), amount=amt,
                           status=_pick(r, "status")))
    return out


def messages_from_csv(text: str, projects: List[Project]) -> List[Message]:
    by_key = {norm(p.name): p.id for p in projects}
    by_key.update({norm(p.id): p.id for p in projects})
    out = []
    for i, r in enumerate(_rows(text), 1):
        body = _pick(r, "text", "body", "message")
        if not body:
            continue
        proj = _pick(r, "project", "project_id")
        out.append(Message(id=_pick(r, "id") or f"M{i:02d}", day=parse_date(_pick(r, "date")), project=by_key.get(norm(proj), proj),
                           sender=_pick(r, "from", "sender", "who"), channel=_pick(r, "channel", "source") or "email", text=body))
    return out


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def load_folder(folder: Path) -> Dataset:
    ds = Dataset()
    ds.projects = projects_from_csv(read_text(folder / "projects.csv"))
    ds.people = people_from_csv(read_text(folder / "people.csv"))
    ds.entries = entries_from_csv(read_text(folder / "time_entries.csv"), ds.projects)
    ds.invoices = invoices_from_csv(read_text(folder / "invoices.csv"), ds.projects)
    ds.messages = messages_from_csv(read_text(folder / "messages.csv"), ds.projects)
    sow_dir = folder / "sow"
    if sow_dir.is_dir():
        for f in sorted(sow_dir.glob("*.md")):
            p = ds.project(f.stem)
            ds.sow[p.id if p else f.stem] = read_text(f)
    if not ds.projects:
        ds.notes.append("No projects.csv yet. Import one on the Data screen (a blank is in templates/).")
    if ds.projects and not ds.people:
        ds.notes.append("No people.csv: cost and bill rates are missing, so margins cannot be worked out.")
    known = {p.id for p in ds.projects}
    stray = sorted({e.project for e in ds.entries if e.project not in known})
    if stray:
        ds.notes.append(f"{len(stray)} project name(s) in the timesheets are not in projects.csv: " + ", ".join(stray[:5]))
    return ds
