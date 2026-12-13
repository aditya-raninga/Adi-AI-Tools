"""Data model and parsers: people, projects, calendar (ICS), commits (GitHub API JSON or CSV) and ticket
activity (Jira search JSON with changelog and comments, or CSV). Standard library only.

Files in the data folder (demo_data/ for the demo, my_data/ for your own; templates/ has a blank of each):
  people.csv          name, email, github, jira_name, role, bill_rate, day_hours
  projects.csv        id, name, client, billable, rate, jira_key, repos, domains, keywords
  calendars/*.ics     one calendar export per person (owner = X-WR-CALNAME email, or the file name)
  commits.json        {"repos": {"owner/repo": [GitHub commit objects]}}   or commits.csv (repo, sha, author, date, message)
  jira.json           a Jira search response with expand=changelog and the comment field   or tickets.csv
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,6})\b")


@dataclass
class Person:
    name: str
    email: str
    github: str = ""
    jira_name: str = ""
    role: str = ""
    bill_rate: float = 0.0
    day_hours: float = 8.0


@dataclass
class Project:
    id: str
    name: str
    client: str
    billable: bool = True
    rate: float = 0.0
    jira_key: str = ""
    repos: List[str] = field(default_factory=list)
    domains: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)


@dataclass
class Signal:
    id: str
    person: str  # person name
    kind: str  # meeting, commit, ticket
    start: datetime
    end: Optional[datetime]
    text: str  # event title, commit message or ticket action + summary
    ref: str = ""  # event uid, short sha, or issue key
    repo: str = ""
    attendees: List[str] = field(default_factory=list)
    source: str = ""

    def to_json(self) -> dict:
        return {"id": self.id, "kind": self.kind, "start": self.start.isoformat(timespec="minutes"),
                "end": self.end.isoformat(timespec="minutes") if self.end else None, "text": self.text, "ref": self.ref,
                "repo": self.repo, "attendees": self.attendees, "source": self.source}


@dataclass
class Dataset:
    people: List[Person] = field(default_factory=list)
    projects: List[Project] = field(default_factory=list)
    signals: List[Signal] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def project(self, pid: str) -> Optional[Project]:
        return next((p for p in self.projects if p.id == pid), None)

    def person_by(self, value: str) -> Optional[Person]:
        v = (value or "").strip().lower()
        if not v:
            return None
        for p in self.people:
            if v in (p.email.lower(), p.github.lower(), p.jira_name.lower(), p.name.lower()):
                return p
        return None


def _rows(text: str) -> List[Dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO((text or "").lstrip("﻿")), strict=True))
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        raise ValueError("CSV row does not match header")
    return [{re.sub(r"[^a-z0-9]+", "_", (k or "").strip().lower()).strip("_"): (v or "").strip() for k, v in r.items()}
            for r in rows]


def _num(v: str, default: float = 0.0) -> float:
    try:
        return float(re.sub(r"[^\d.\-]", "", v or "") or default)
    except ValueError:
        return default


def _split(v: str) -> List[str]:
    return [x.strip() for x in re.split(r"[;|]", v or "") if x.strip()]


def people_from_csv(text: str) -> List[Person]:
    return [Person(name=r.get("name", ""), email=r.get("email", ""), github=r.get("github", ""), jira_name=r.get("jira_name", ""),
                   role=r.get("role", ""), bill_rate=_num(r.get("bill_rate", "")), day_hours=_num(r.get("day_hours", ""), 8.0) or 8.0)
            for r in _rows(text) if r.get("name")]


def projects_from_csv(text: str) -> List[Project]:
    return [Project(id=r.get("id", ""), name=r.get("name", ""), client=r.get("client", ""),
                    billable=(r.get("billable", "yes").lower() not in ("no", "false", "0", "n")), rate=_num(r.get("rate", "")),
                    jira_key=r.get("jira_key", "").upper(), repos=_split(r.get("repos", "")), domains=[d.lower() for d in _split(r.get("domains", ""))],
                    keywords=[k.lower() for k in _split(r.get("keywords", ""))]) for r in _rows(text) if r.get("id") and r.get("name")]


def parse_dt(value: str, offset_hours: float = 0.0) -> Optional[datetime]:
    v = (value or "").strip()
    if not v:
        return None
    utc = v.endswith("Z") or v.endswith("+00:00")
    v = v.rstrip("Z")
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})[T ](\d{2}):?(\d{2})(?::?(\d{2}))?", v)
    if not m:
        return None
    try:
        dt = datetime(*[int(x) for x in m.groups()[:5]], int(m.group(6) or 0))
    except ValueError:
        return None
    tz = re.search(r"([+-])(\d{2}):?(\d{2})$", v[19:]) if len(v) > 19 else None
    if tz and not utc:
        sign = 1 if tz.group(1) == "+" else -1
        dt -= sign * timedelta(hours=int(tz.group(2)), minutes=int(tz.group(3)))
        utc = True
    return dt + timedelta(hours=offset_hours) if utc else dt


# ----------------------------------------------------------------------------- calendar (ICS)


def _unfold(text: str) -> List[str]:
    out: List[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _ics_text(v: str) -> str:
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def events_from_ics(text: str, owner: Optional[Person], ds: Dataset, offset_hours: float = 0.0, source: str = "calendar") -> List[Signal]:
    lines = _unfold(text)
    if owner is None:
        name = next((ln.split(":", 1)[1] for ln in lines if ln.upper().startswith("X-WR-CALNAME:")), "")
        owner = ds.person_by(name)
    if owner is None:
        return []
    out, ev = [], None
    for ln in lines:
        if ln == "BEGIN:VEVENT":
            ev = {"attendees": []}
        elif ln == "END:VEVENT" and ev is not None:
            start, end = ev.get("start"), ev.get("end")
            if start and end and end > start and ev.get("status", "").upper() != "CANCELLED" and not ev.get("allday"):
                uid = ev.get("uid", "") or f"{start.isoformat()}"
                out.append(Signal(id="E-" + hashlib.sha1(f"{uid}|{start.isoformat()}".encode("utf-8")).hexdigest()[:8], person=owner.name, kind="meeting", start=start, end=end,
                                  text=ev.get("summary", "(no title)"), ref=uid, attendees=sorted(set(ev["attendees"]) - {owner.email.lower()}),
                                  source=source))
            ev = None
        elif ev is not None and ":" in ln:
            head, val = ln.split(":", 1)
            name = head.split(";")[0].upper()
            if name == "SUMMARY":
                ev["summary"] = _ics_text(val)
            elif name == "UID":
                ev["uid"] = val.strip()
            elif name in ("DTSTART", "DTEND"):
                if "VALUE=DATE" in head.upper() and "T" not in val:
                    ev["allday"] = True
                ev["start" if name == "DTSTART" else "end"] = parse_dt(val, offset_hours)
            elif name == "STATUS":
                ev["status"] = val
            elif name == "ATTENDEE":
                m = re.search(r"mailto:([^\s;]+)", ln, re.I)
                if m:
                    ev["attendees"].append(m.group(1).lower())
    return out


# ----------------------------------------------------------------------------- commits (GitHub)


def commits_from_github(repo: str, rows: List[dict], ds: Dataset, offset_hours: float = 0.0) -> List[Signal]:
    out = []
    for c in rows:
        commit = c.get("commit") or {}
        author = commit.get("author") or {}
        who = ds.person_by((c.get("author") or {}).get("login", "")) or ds.person_by(author.get("email", "")) or ds.person_by(author.get("name", ""))
        when = parse_dt(author.get("date", ""), offset_hours)
        msg = (commit.get("message") or "").strip().split("\n")[0][:200]
        if who is None or when is None or msg.lower().startswith("merge "):
            continue
        sha = (c.get("sha") or "")[:7]
        out.append(Signal(id="C-" + sha, person=who.name, kind="commit", start=when, end=None, text=msg, ref=sha, repo=repo, source="github"))
    return out


def commits_from_csv(text: str, ds: Dataset) -> List[Signal]:
    out = []
    for r in _rows(text):
        who = ds.person_by(r.get("author", "") or r.get("email", ""))
        when = parse_dt(r.get("date", ""))
        if who and when:
            sha = (r.get("sha") or f"{len(out):07d}")[:7]
            out.append(Signal(id="C-" + sha, person=who.name, kind="commit", start=when, end=None, text=r.get("message", "")[:200], ref=sha,
                              repo=r.get("repo", ""), source="file"))
    return out


# ----------------------------------------------------------------------------- tickets (Jira)


def _adf_text(body) -> str:
    if isinstance(body, str):
        return body
    parts: List[str] = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("type") == "text":
                parts.append(n.get("text", ""))
            for ch in n.get("content", []) or []:
                walk(ch)
    walk(body)
    return " ".join(parts)


def tickets_from_jira(data: dict, ds: Dataset, offset_hours: float = 0.0) -> List[Signal]:
    out = []
    for issue in data.get("issues", []):
        key = issue.get("key", "")
        f = issue.get("fields") or {}
        summary = (f.get("summary") or "")[:120]
        for h in (issue.get("changelog") or {}).get("histories", []):
            who = ds.person_by((h.get("author") or {}).get("emailAddress", "")) or ds.person_by((h.get("author") or {}).get("displayName", ""))
            when = parse_dt(h.get("created", ""), offset_hours)
            st = next((i for i in h.get("items", []) if i.get("field") == "status"), None)
            if who and when and st:
                out.append(Signal(id=f"J-{key}-{len(out)}", person=who.name, kind="ticket", start=when, end=None,
                                  text=f"{key} moved {st.get('fromString')} -> {st.get('toString')}: {summary}", ref=key, source="jira"))
        for c in ((f.get("comment") or {}).get("comments") or []):
            who = ds.person_by((c.get("author") or {}).get("emailAddress", "")) or ds.person_by((c.get("author") or {}).get("displayName", ""))
            when = parse_dt(c.get("created", ""), offset_hours)
            if who and when:
                out.append(Signal(id=f"J-{key}-{len(out)}", person=who.name, kind="ticket", start=when, end=None,
                                  text=f"{key} comment: {_adf_text(c.get('body'))[:140]}", ref=key, source="jira"))
    return out


def tickets_from_csv(text: str, ds: Dataset) -> List[Signal]:
    out = []
    for r in _rows(text):
        who = ds.person_by(r.get("person", "") or r.get("author", ""))
        when = parse_dt(r.get("date", ""))
        key = r.get("key", "") or r.get("issue", "")
        if who and when and key:
            out.append(Signal(id=f"J-{key}-{len(out)}", person=who.name, kind="ticket", start=when, end=None,
                              text=f"{key} {r.get('action', 'updated')}: {r.get('summary', '')}"[:200], ref=key, source="file"))
    return out


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def load_folder(folder: Path, offset_hours: float = 0.0) -> Dataset:
    ds = Dataset()
    ds.people = people_from_csv(read_text(folder / "people.csv"))
    ds.projects = projects_from_csv(read_text(folder / "projects.csv"))
    cal = folder / "calendars"
    if cal.is_dir():
        for f in sorted(cal.glob("*.ics")):
            owner = ds.person_by(f.stem) or next((p for p in ds.people if p.email.split("@")[0].lower() == f.stem.lower()), None)
            ds.signals += events_from_ics(read_text(f), owner, ds, offset_hours, source="calendar file")
    if (folder / "commits.json").is_file():
        data = json.loads(read_text(folder / "commits.json") or "{}")
        for repo, rows in (data.get("repos") or {}).items():
            ds.signals += commits_from_github(repo, rows, ds, offset_hours)
    ds.signals += commits_from_csv(read_text(folder / "commits.csv"), ds)
    if (folder / "jira.json").is_file():
        ds.signals += tickets_from_jira(json.loads(read_text(folder / "jira.json") or "{}"), ds, offset_hours)
    ds.signals += tickets_from_csv(read_text(folder / "tickets.csv"), ds)
    if not ds.people:
        ds.notes.append("No people.csv yet. Add your team on the Sources screen (a blank is in templates/).")
    if not ds.projects:
        ds.notes.append("No projects.csv yet: activity cannot be matched to projects.")
    seen = set()
    uniq = []
    for s in sorted(ds.signals, key=lambda s: (s.person, s.start, s.id)):
        if (s.person, s.id) not in seen:
            seen.add((s.person, s.id))
            uniq.append(s)
    ds.signals = uniq
    return ds
