"""Reads every source for a project into one list of Source records, read-only.

Sources: Slack channels, Jira issues, email (Gmail or an .mbox export) through Sentinel's connectors, plus meeting
notes (Markdown or text files in the project's notes folder). Each record gets a short stable id (SL-..., JI-...,
EM-..., MN-...) that citations point to.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .config import FIXTURES, TOOL_DIR, Project, Settings
from .connectors import gmail, jira, slack
from .models import parse_dt

PREFIX = {"slack": "SL", "email": "EM", "jira": "JI", "notes": "MN"}
LABEL = {"slack": "Slack", "email": "Email", "jira": "Jira", "notes": "Meeting notes"}


@dataclass
class Source:
    id: str
    kind: str  # slack | email | jira | notes
    title: str
    when: datetime
    who: str
    side: str  # team | client | ""
    text: str
    url: str = ""
    meta: Dict[str, object] = field(default_factory=dict)

    def api(self, full: bool = False) -> dict:
        return {"id": self.id, "kind": self.kind, "kind_label": LABEL[self.kind], "title": self.title, "when": self.when.isoformat(),
                "who": self.who, "side": self.side, "url": self.url, "meta": self.meta,
                "text": self.text if full else (self.text[:280] + ("…" if len(self.text) > 280 else ""))}


def sid(kind: str, raw_id: str) -> str:
    return f"{PREFIX[kind]}-{hashlib.sha1(raw_id.encode('utf-8')).hexdigest()[:6]}"


# ----------------------------------------------------------------------------- meeting notes


def parse_note(path: Path) -> Optional[dict]:
    """A meeting note: '# Title', 'Date: YYYY-MM-DD', 'Attendees: Name (Org, Role), ...', then '## Section' with '- ' bullets."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.splitlines()
    title = next((ln.lstrip("# ").strip() for ln in lines if ln.startswith("# ")), path.stem.replace("-", " ").title())
    m = re.search(r"^Date:\s*(\d{4}-\d{2}-\d{2})", text, flags=re.M)
    when = parse_dt(m.group(1) + "T10:00:00+00:00") if m else None
    if when is None:
        return None
    attendees = []
    a = re.search(r"^Attendees:\s*(.+)$", text, flags=re.M)
    if a:
        for part in re.findall(r"([^,(]+?)\s*\(([^)]*)\)|([^,]+)", a.group(1)):
            name = (part[0] or part[2]).strip()
            info = [x.strip() for x in part[1].split(",")] if part[1] else []
            if name:
                attendees.append({"name": name, "org": info[0] if info else "", "role": info[1] if len(info) > 1 else ""})
    sections: Dict[str, List[str]] = {}
    current = "notes"
    for ln in lines:
        if ln.startswith("## "):
            current = ln[3:].strip().lower()
            continue
        if ln.strip().startswith(("- ", "* ")):
            sections.setdefault(current, []).append(ln.strip()[2:].strip())
    return {"title": title, "when": when, "attendees": attendees, "sections": sections, "text": text}


def read_notes(folder: Path, project: Project) -> List[Source]:
    out = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in (".md", ".txt") or p.name.startswith("."):
            continue
        n = parse_note(p)
        if not n:
            continue
        out.append(Source(sid("notes", f"{project.id}/{p.name}"), "notes", n["title"], n["when"],
                          ", ".join(x["name"] for x in n["attendees"][:3]) + ("…" if len(n["attendees"]) > 3 else ""), "", n["text"],
                          meta={"attendees": n["attendees"], "sections": n["sections"], "file": p.name}))
    return out


# ----------------------------------------------------------------------------- everything for one project


def _from_messages(msgs, kind: str) -> List[Source]:
    out = []
    for m in msgs:
        title = m.subject or m.channel or LABEL[kind]
        out.append(Source(sid(kind, m.id), kind, title, m.when, m.sender, m.side, m.text, m.url,
                          meta={"channel": m.channel, "thread": m.thread}))
    return out


def _from_tasks(tasks) -> List[Source]:
    out = []
    for t in tasks:
        body = t.text or ""
        out.append(Source(sid("jira", t.id), "jira", f"{t.key} {t.title}", t.updated or t.created or datetime.now(timezone.utc),
                          t.assignee, "team", body or t.title, t.url,
                          meta={"key": t.key, "status": t.status, "assignee": t.assignee, "due": t.due.isoformat() if t.due else "",
                                "done": t.done, "blocked": t.blocked, "blocked_reason": t.blocked_reason, "type": t.type,
                                "estimate": t.estimate, "summary": t.title}))
    return out


def load_project(project: Project, s: Settings, env: Dict[str, str], warnings: List[str]) -> List[Source]:
    now = s.now or datetime.now(timezone.utc)
    since = now - timedelta(days=s.history_days)
    clients = [project.client]
    out: List[Source] = []
    if s.demo:
        out += _from_messages(slack.from_fixture(FIXTURES / "slack.json", clients, since), "slack")
        out += _from_tasks(jira.from_fixture(FIXTURES / "jira.json", clients, since))
        out += _from_messages(gmail.from_fixture(FIXTURES / "mail.mbox", clients, since, s.team_domains, s.me), "email")
    else:
        if s.enabled("slack"):
            try:
                out += _from_messages(slack.fetch({**s.connectors.get("slack", {}), "SLACK_TOKEN": env.get("SLACK_TOKEN", "")}, clients, since), "slack")
            except Exception as exc:
                warnings.append(f"Slack: {exc}"[:200])
        if s.enabled("jira"):
            try:
                out += _from_tasks(jira.fetch({**s.connectors.get("jira", {}), "JIRA_API_TOKEN": env.get("JIRA_API_TOKEN", "")}, clients, since))
            except Exception as exc:
                warnings.append(f"Jira: {exc}"[:200])
        if s.enabled("gmail"):
            try:
                out += _from_messages(gmail.fetch({**s.connectors.get("gmail", {}), "_tool_dir": str(TOOL_DIR),
                                                   "_email_domains": ",".join(s.team_domains)}, clients, since), "email")
            except Exception as exc:
                warnings.append(f"Gmail: {exc}"[:200])
        data = TOOL_DIR / "my_data"
        if (data / "slack.json").is_file():
            out += _from_messages(slack.from_fixture(data / "slack.json", clients, since), "slack")
        if (data / "jira.json").is_file():
            out += _from_tasks(jira.from_fixture(data / "jira.json", clients, since))
        for mbox in sorted(data.glob("*.mbox")) if data.is_dir() else []:
            out += _from_messages(gmail.read_mbox(mbox, clients, s.team_domains, s.me, since), "email")
    out += read_notes(project.notes_folder, project)
    seen, uniq = set(), []
    for x in sorted(out, key=lambda r: (r.when, r.id)):
        if x.id not in seen:
            seen.add(x.id)
            uniq.append(x)
    return uniq


def export_sources(sources: List[Source]) -> str:
    return json.dumps([x.api(full=True) for x in sources], ensure_ascii=False, indent=1)
