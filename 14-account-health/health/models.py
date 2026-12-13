"""The records Account Health works with, and loaders for the JSON data file and the CSV import files."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROLES = ("sponsor", "champion", "user", "finance", "blocker", "unknown")
KINDS = ("email", "meeting", "slack", "call", "note")


@dataclass
class Account:
    id: str
    name: str
    arr: float = 0.0
    renewal: Optional[date] = None
    csm: str = ""
    segment: str = ""
    domains: List[str] = field(default_factory=list)
    slack_channel: str = ""
    since: Optional[date] = None


@dataclass
class Contact:
    id: str
    account: str
    name: str
    title: str = ""
    email: str = ""
    role: str = "unknown"


@dataclass
class Event:
    id: str
    account: str
    kind: str
    when: datetime
    who: str
    side: str  # "client" or "team"
    text: str
    subject: str = ""
    contact: str = ""  # contact id when the client-side person is known

    def api(self) -> dict:
        return {"id": self.id, "account": self.account, "kind": self.kind, "when": self.when.isoformat(), "who": self.who,
                "side": self.side, "subject": self.subject, "text": self.text, "contact": self.contact}


@dataclass
class Invoice:
    number: str
    account: str
    amount: float
    issued: Optional[date]
    due: date
    paid: Optional[date] = None


@dataclass
class Ticket:
    id: str
    account: str
    opened: datetime
    title: str
    priority: str = "P3"  # P1 (urgent) to P3
    closed: Optional[datetime] = None
    text: str = ""


@dataclass
class Dataset:
    accounts: List[Account] = field(default_factory=list)
    contacts: List[Contact] = field(default_factory=list)
    events: List[Event] = field(default_factory=list)
    invoices: List[Invoice] = field(default_factory=list)
    tickets: List[Ticket] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def account(self, key: str) -> Optional[Account]:
        k = (key or "").strip().lower()
        if not k:
            return None
        for a in self.accounts:
            if a.id.lower() == k or a.name.lower() == k:
                return a
        hits = [a for a in self.accounts if k in a.name.lower()]
        return hits[0] if len(hits) == 1 else None

    def event(self, eid: str) -> Optional[Event]:
        return self._events_by_id().get(eid)

    def _events_by_id(self) -> Dict[str, Event]:
        cache = getattr(self, "_eidx", None)
        if cache is None or len(cache) != len(self.events):
            cache = {e.id: e for e in self.events}
            object.__setattr__(self, "_eidx", cache)
        return cache

    def contacts_of(self, account_id: str) -> List[Contact]:
        return [c for c in self.contacts if c.account == account_id]

    def events_of(self, account_id: str) -> List[Event]:
        return sorted((e for e in self.events if e.account == account_id), key=lambda e: e.when)


# ----------------------------------------------------------------------------- parsing helpers


def parse_day(v) -> Optional[date]:
    v = (v or "").strip() if isinstance(v, str) else v
    if not v:
        return None
    if isinstance(v, date):
        return v
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y", "%b %d %Y"):
        try:
            return datetime.strptime(v[:10] if fmt == "%Y-%m-%d" else v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"not a date: {v!r} (use YYYY-MM-DD)")


def parse_when(v) -> datetime:
    v = (v or "").strip()
    if not v:
        raise ValueError("missing date/time")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        v += "T12:00:00"
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def money(v) -> float:
    s = re.sub(r"[^\d.\-]", "", str(v or ""))
    return float(s) if s not in ("", "-", ".") else 0.0


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40] or "account"


# ----------------------------------------------------------------------------- loaders


def from_json(data: dict) -> Dataset:
    ds = Dataset()
    for a in data.get("accounts", []):
        ds.accounts.append(Account(id=a.get("id") or slug(a["name"]), name=a["name"], arr=money(a.get("arr")), renewal=parse_day(a.get("renewal")),
                                   csm=a.get("csm", ""), segment=a.get("segment", ""), domains=list(a.get("domains") or []),
                                   slack_channel=a.get("slack_channel", ""), since=parse_day(a.get("since"))))
    for c in data.get("contacts", []):
        role = c.get("role") if c.get("role") in ROLES else "unknown"
        ds.contacts.append(Contact(id=c["id"], account=c["account"], name=c["name"], title=c.get("title", ""), email=c.get("email", ""), role=role))
    for e in data.get("events", []):
        ds.events.append(Event(id=e["id"], account=e["account"], kind=e.get("kind", "note"), when=parse_when(e["when"]), who=e.get("who", ""),
                               side=e.get("side", "client"), text=e.get("text", ""), subject=e.get("subject", ""), contact=e.get("contact", "")))
    for i in data.get("invoices", []):
        ds.invoices.append(Invoice(number=i["number"], account=i["account"], amount=money(i["amount"]), issued=parse_day(i.get("issued")),
                                   due=parse_day(i["due"]), paid=parse_day(i.get("paid"))))
    for t in data.get("tickets", []):
        ds.tickets.append(Ticket(id=t["id"], account=t["account"], opened=parse_when(t["opened"]), title=t.get("title", ""),
                                 priority=t.get("priority", "P3"), closed=parse_when(t["closed"]) if t.get("closed") else None, text=t.get("text", "")))
    return ds


def to_json(ds: Dataset) -> dict:
    def conv(obj):
        d = asdict(obj)
        for k, v in d.items():
            if isinstance(v, (date, datetime)):
                d[k] = v.isoformat()
        return d
    return {"accounts": [conv(a) for a in ds.accounts], "contacts": [conv(c) for c in ds.contacts], "events": [conv(e) for e in ds.events],
            "invoices": [conv(i) for i in ds.invoices], "tickets": [conv(t) for t in ds.tickets]}


CSV_FILES = {
    "accounts": ["name", "arr", "renewal", "csm", "segment", "domains", "slack_channel"],
    "contacts": ["account", "name", "title", "email", "role"],
    "events": ["account", "when", "kind", "who", "side", "subject", "text"],
    "invoices": ["account", "number", "amount", "issued", "due", "paid"],
    "tickets": ["account", "id", "opened", "closed", "priority", "title"],
}


def read_csv_text(text: str) -> List[Dict[str, str]]:
    rows = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def from_csv_folder(folder: Path) -> Dataset:
    """Reads accounts.csv (required) plus contacts/events/invoices/tickets.csv if present. Accounts are matched by name."""
    ds = Dataset()
    folder = Path(folder)
    acc_path = folder / "accounts.csv"
    if not acc_path.is_file():
        return ds
    by_name: Dict[str, str] = {}
    for r in read_csv_text(acc_path.read_text(encoding="utf-8")):
        if not r.get("name"):
            continue
        a = Account(id=slug(r["name"]), name=r["name"], arr=money(r.get("arr")), csm=r.get("csm", ""), segment=r.get("segment", ""),
                    domains=[d.strip().lower() for d in re.split(r"[;,]", r.get("domains", "")) if d.strip()],
                    slack_channel=r.get("slack_channel", "").lstrip("#"))
        try:
            a.renewal = parse_day(r.get("renewal"))
        except ValueError as exc:
            ds.notes.append(f"accounts.csv, {a.name}: {exc}")
        ds.accounts.append(a)
        by_name[a.name.lower()] = a.id

    def acct(r: dict, fname: str, n: int) -> Optional[str]:
        aid = by_name.get((r.get("account") or "").lower())
        if not aid:
            ds.notes.append(f"{fname} row {n}: account '{r.get('account')}' is not in accounts.csv; skipped.")
        return aid

    def rows(name: str):
        p = folder / f"{name}.csv"
        return list(enumerate(read_csv_text(p.read_text(encoding="utf-8")), start=2)) if p.is_file() else []

    for n, r in rows("contacts"):
        aid = acct(r, "contacts.csv", n)
        if aid and r.get("name"):
            role = r.get("role", "").lower()
            ds.contacts.append(Contact(id=f"C-{len(ds.contacts) + 1:03d}", account=aid, name=r["name"], title=r.get("title", ""),
                                       email=r.get("email", "").lower(), role=role if role in ROLES else "unknown"))
    for n, r in rows("events"):
        aid = acct(r, "events.csv", n)
        if not aid:
            continue
        try:
            ds.events.append(Event(id=f"E-{len(ds.events) + 1:04d}", account=aid, kind=r.get("kind") or "note", when=parse_when(r.get("when")),
                                   who=r.get("who", ""), side="team" if r.get("side", "").lower() == "team" else "client",
                                   text=r.get("text", ""), subject=r.get("subject", "")))
        except ValueError as exc:
            ds.notes.append(f"events.csv row {n}: {exc}")
    for n, r in rows("invoices"):
        aid = acct(r, "invoices.csv", n)
        if not aid:
            continue
        try:
            ds.invoices.append(Invoice(number=r.get("number") or f"INV-{n}", account=aid, amount=money(r.get("amount")),
                                       issued=parse_day(r.get("issued")), due=parse_day(r.get("due")), paid=parse_day(r.get("paid"))))
        except (ValueError, TypeError) as exc:
            ds.notes.append(f"invoices.csv row {n}: {exc}")
    for n, r in rows("tickets"):
        aid = acct(r, "tickets.csv", n)
        if not aid:
            continue
        try:
            ds.tickets.append(Ticket(id=r.get("id") or f"T-{n}", account=aid, opened=parse_when(r.get("opened")), title=r.get("title", ""),
                                     priority=(r.get("priority") or "P3").upper(), closed=parse_when(r["closed"]) if r.get("closed") else None))
        except ValueError as exc:
            ds.notes.append(f"tickets.csv row {n}: {exc}")
    link_contacts(ds)
    return ds


def link_contacts(ds: Dataset) -> None:
    """Fills Event.contact from the sender's name or email, so the relationship map can count people."""
    for e in ds.events:
        if e.contact or e.side != "client":
            continue
        who = (e.who or "").lower()
        for c in ds.contacts_of(e.account):
            if who and (who == c.name.lower() or (c.email and who == c.email.lower()) or who == c.name.lower().split(" ")[0]):
                e.contact = c.id
                break
