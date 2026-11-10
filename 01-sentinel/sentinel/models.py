"""The normalised model every connector produces, plus small time helpers.

Connectors turn Slack messages, emails, Jira issues, CRM records and dropped files into
these few shapes, so the detectors, the ranking and Claude never need to know where a
record came from.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

SOURCE_PREFIX = {"slack": "SL", "email": "EM", "jira": "JI", "salesforce": "SF", "hubspot": "HS", "files": "FD", "plugin": "PL"}
SOURCE_LABEL = {"slack": "Slack", "email": "Email", "jira": "Jira", "salesforce": "Salesforce", "hubspot": "HubSpot",
                "files": "File drop", "plugin": "Plugin"}


@dataclass
class Client:
    name: str
    domains: List[str] = field(default_factory=list)
    slack_channels: List[str] = field(default_factory=list)
    jira_projects: List[str] = field(default_factory=list)
    crm_ids: List[str] = field(default_factory=list)
    monthly_value: Optional[float] = None
    lead: str = ""
    renewal_date: Optional[date] = None
    prospect: bool = False


@dataclass
class Message:
    id: str
    source: str  # slack | email | files | plugin
    client: str
    when: datetime  # timezone-aware
    sender: str
    side: str  # client | team
    text: str
    thread: str = ""
    url: str = ""
    to_me: bool = False
    replied: bool = False
    subject: str = ""
    channel: str = ""


@dataclass
class Task:
    id: str
    source: str  # jira | salesforce | hubspot | files | plugin
    client: str
    key: str
    title: str
    status: str = ""
    assignee: str = ""
    due: Optional[date] = None
    updated: Optional[datetime] = None
    created: Optional[datetime] = None
    type: str = ""  # story, bug, task, case, invoice...
    estimate: Optional[float] = None
    sprint: str = ""
    sprint_end: Optional[date] = None
    blocked: bool = False
    url: str = ""
    done: bool = False
    sprint_state: str = ""  # active | future | closed | ""
    sprint_start: Optional[date] = None
    text: str = ""  # description; third-party text
    blocked_reason: str = ""


@dataclass
class Deal:
    id: str
    source: str  # salesforce | hubspot | files | plugin
    client: str
    name: str
    stage: str = ""
    amount: Optional[float] = None
    close_date: Optional[date] = None
    close_date_history: List[date] = field(default_factory=list)  # every close date the deal has had, oldest first
    last_activity: Optional[date] = None
    owner: str = ""
    url: str = ""
    stage_since: Optional[date] = None
    status: str = "open"  # open | won | lost
    kind: str = "new"  # new | renewal
    notes: str = ""  # free text from the CRM; third-party text


@dataclass
class Evidence:
    id: str
    source: str
    when: Optional[datetime]
    who: str
    excerpt: str
    url: str = ""
    client: str = ""
    full: str = ""  # the complete text quotes are checked against; never sent to the browser
    kind: str = ""  # message | task | deal
    ref: str = ""  # id of the underlying record
    date_only: bool = False  # a calendar date (deal activity), never shifted by the viewer's time zone

    def api(self, wall_clock: bool = False) -> dict:
        return {"id": self.id, "source": self.source, "when": iso(self.when, wall_clock or self.date_only), "who": self.who,
                "excerpt": self.excerpt, "url": self.url}


@dataclass
class Dataset:
    """Everything read in one refresh."""

    clients: List[Client] = field(default_factory=list)
    messages: List[Message] = field(default_factory=list)
    tasks: List[Task] = field(default_factory=list)
    deals: List[Deal] = field(default_factory=list)
    evidence: Dict[str, Evidence] = field(default_factory=dict)
    by_ref: Dict[str, str] = field(default_factory=dict)  # record id -> evidence id

    def client(self, name: str) -> Optional[Client]:
        key = (name or "").strip().lower()
        for c in self.clients:
            if c.name.lower() == key:
                return c
        for c in self.clients:
            if key and key in c.name.lower():
                return c
        return None


class Notes:
    """Plain-English warnings about missing or messy input."""

    def __init__(self) -> None:
        self.items: List[str] = []

    def add(self, text: str) -> None:
        if text not in self.items:
            self.items.append(text)


# ----------------------------------------------------------------------------- helpers


def iso(value, wall_clock: bool = False) -> Optional[str]:
    """ISO text. wall_clock=True drops the time zone, so a browser shows the time as written (the demo's 09:00 reads
    09:00 wherever the viewer is) and the output stays the same on every machine."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return (value.replace(tzinfo=None) if wall_clock else value).isoformat(timespec="seconds")
    return value.isoformat()


def evidence_id(source: str, record_id: str) -> str:
    """Short, stable id Claude cites in square brackets, for example [SL-1a2b3c4d]."""
    prefix = SOURCE_PREFIX.get(source, "XX")
    return f"{prefix}-{hashlib.sha1(record_id.encode('utf-8')).hexdigest()[:8]}"


def parse_dt(value) -> Optional[datetime]:
    """Dates and date-times in the formats the connectors meet, always returned timezone-aware."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        secs = float(value) / (1000.0 if value > 1e11 else 1.0)
        return datetime.fromtimestamp(secs, tz=timezone.utc)
    text = str(value).strip()
    if re.fullmatch(r"\d{12,13}", text):
        return datetime.fromtimestamp(int(text) / 1000.0, tz=timezone.utc)
    text = text.replace("Z", "+00:00")
    text = re.sub(r"\.(\d{1,6})\d*(?=[+-]\d{2}:?\d{2}$|$)", lambda m: "." + m.group(1).ljust(6, "0"), text)
    for candidate in (text, re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)):
        try:
            dt = datetime.fromisoformat(candidate)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%b %d, %Y", "%d %b %Y", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def parse_day(value) -> Optional[date]:
    dt = parse_dt(value)
    return dt.date() if dt else None


def money(value) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(value)) or "x")
    except ValueError:
        return None


def working_days_between(start: date, end: date) -> int:
    """Whole working days (Mon to Fri) after `start` up to and including `end`."""
    if end <= start:
        return 0
    days, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days += 1
    return days


def add_working_days(start: date, n: int) -> date:
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def short_day(d) -> str:
    """'Tue 3 Nov'"""
    if isinstance(d, datetime):
        d = d.date()
    return f"{d:%a} {d.day} {d:%b}"


def first_name(name: str) -> str:
    return (name or "").strip().split(" ")[0] if name else ""


def split_list(value: str) -> List[str]:
    return [v.strip() for v in re.split(r"[;,]", value or "") if v.strip()]

