"""Read-only inputs: the team list, Jira issues, Slack activity, calendar load, check-ins, goals and 1:1 notes.

Privacy by design:
- From Slack we keep only WHO posted and WHEN (to count after-hours load per week). Message text is dropped
  on read, except in the recognition channel (public praise), whose text is shown as recognition.
- From Jira we keep assignee, points, status history and labels. Nothing else.
- Every connection is read-only: GET requests only. Nothing is ever posted, changed or deleted.
"""
from __future__ import annotations

import base64
import csv
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

UA = "Team Pulse (read-only)"


@dataclass
class Person:
    id: str
    name: str
    role: str = ""
    email: str = ""
    capacity_points: float = 8.0
    jira_name: str = ""
    slack_id: str = ""
    next_one_on_one: str = ""
    shares_checkins: bool = False


@dataclass
class Issue:
    key: str
    project: str
    title: str
    assignee: str
    points: float
    status: str
    done: bool
    created: Optional[datetime]
    resolved: Optional[datetime]
    blocked_spans: List[Tuple[datetime, datetime]] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    url: str = ""


@dataclass
class Activity:
    person: str  # person id
    when: datetime  # local time


@dataclass
class Recognition:
    id: str
    when: datetime
    giver: str
    to: List[str]  # person ids
    text: str
    source: str  # "Slack #kudos", "Client email"...


@dataclass
class Sources:
    people: List[Person] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)
    activity: List[Activity] = field(default_factory=list)
    recognition: List[Recognition] = field(default_factory=list)
    calendar: Dict[Tuple[str, str], Dict[str, float]] = field(default_factory=dict)  # (person, week) -> meeting_hours, pto_days
    checkins: Dict[Tuple[str, str], Dict[str, float]] = field(default_factory=dict)  # (person, week) -> energy, workload
    goals: List[dict] = field(default_factory=list)
    one_on_ones: Dict[str, dict] = field(default_factory=dict)
    loaded: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def person(self, key: str) -> Optional[Person]:
        k = (key or "").strip().lower()
        if not k:
            return None
        return (next((p for p in self.people if p.id == k), None)
                or next((p for p in self.people if p.name.lower() == k), None)
                or next((p for p in self.people if k in p.name.lower()), None))


# ----------------------------------------------------------------------------- small helpers


def parse_dt(value) -> Optional[datetime]:
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    m = re.match(r"^(.*[+-]\d\d)(\d\d)$", s)
    if m and "T" in s:
        s = f"{m.group(1)}:{m.group(2)}"
    for fmt in (None, "%Y-%m-%d"):
        try:
            d = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


def week_of(d) -> str:
    """ISO Monday of the week, as YYYY-MM-DD."""
    day = d.date() if isinstance(d, datetime) else d
    return (day - timedelta(days=day.weekday())).isoformat()


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "yes", "y", "true")


def _rows(path: Path) -> List[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def _num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------------------- team and file inputs


def load_team(path: Path) -> List[Person]:
    people = []
    for r in _rows(path):
        name = r.get("name", "")
        if not name:
            continue
        people.append(Person(id=r.get("id") or slug(name), name=name, role=r.get("role", ""), email=r.get("email", ""),
                             capacity_points=_num(r.get("capacity_points"), 8.0) or 8.0, jira_name=r.get("jira_name") or name,
                             slack_id=r.get("slack_id", ""), next_one_on_one=r.get("next_one_on_one", ""),
                             shares_checkins=_yes(r.get("shares_checkins"))))
    return people


def load_files(folder: Path, src: Sources) -> None:
    """calendar.csv, checkins.csv, recognition.csv, goals.json, one_on_ones.json and an optional activity.csv."""
    cal = folder / "calendar.csv"
    if cal.is_file():
        for r in _rows(cal):
            p = src.person(r.get("person", ""))
            if p and r.get("week"):
                src.calendar[(p.id, week_of(parse_dt(r["week"]) or datetime.now(timezone.utc)))] = {
                    "meeting_hours": _num(r.get("meeting_hours")), "pto_days": _num(r.get("pto_days"))}
        src.loaded.append("calendar.csv")
    chk = folder / "checkins.csv"
    if chk.is_file():
        for r in _rows(chk):
            p = src.person(r.get("person", ""))
            if p and r.get("week"):
                src.checkins[(p.id, week_of(parse_dt(r["week"]) or datetime.now(timezone.utc)))] = {
                    "energy": _num(r.get("energy"), 0), "workload": _num(r.get("workload"), 0), "shared": _yes(r.get("shared", "yes"))}
        src.loaded.append("checkins.csv")
    rec = folder / "recognition.csv"
    if rec.is_file():
        for i, r in enumerate(_rows(rec)):
            to = [p.id for p in (src.person(x) for x in re.split(r"[;,]", r.get("to", ""))) if p]
            when = parse_dt(r.get("when"))
            if to and when and r.get("text"):
                src.recognition.append(Recognition(f"RC-{i + 1:03d}", when, r.get("from", ""), to, r["text"][:600], r.get("source") or "Imported"))
        src.loaded.append("recognition.csv")
    act = folder / "activity.csv"  # optional: when you cannot connect Slack, export timestamps of work activity
    if act.is_file():
        for r in _rows(act):
            p = src.person(r.get("person", ""))
            when = parse_dt(r.get("when"))
            if p and when:
                src.activity.append(Activity(p.id, when))
        src.loaded.append("activity.csv")
    goals = folder / "goals.json"
    if goals.is_file():
        for g in json.loads(goals.read_text(encoding="utf-8")):
            p = src.person(g.get("person", ""))
            if p:
                src.goals.append({**g, "person": p.id})
        src.loaded.append("goals.json")
    ones = folder / "one_on_ones.json"
    if ones.is_file():
        for k, v in json.loads(ones.read_text(encoding="utf-8")).items():
            p = src.person(k)
            if p:
                src.one_on_ones[p.id] = v
        src.loaded.append("one_on_ones.json")


# ----------------------------------------------------------------------------- Jira (read-only)


def normalise_jira(issues: List[dict], people: List[Person], site: str = "") -> List[Issue]:
    by_jira = {p.jira_name.lower(): p.id for p in people}
    out = []
    for it in issues:
        f = it.get("fields") or {}
        who = ((f.get("assignee") or {}).get("displayName") or "").lower()
        status = (f.get("status") or {}).get("name") or ""
        done = ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "done"
        spans: List[Tuple[datetime, datetime]] = []
        opened: Optional[datetime] = None
        histories = sorted(((it.get("changelog") or {}).get("histories") or []), key=lambda h: h.get("created", ""))
        for h in histories:
            when = parse_dt(h.get("created"))
            for item in h.get("items") or []:
                if item.get("field") != "status" or when is None:
                    continue
                if (item.get("toString") or "").lower() == "blocked":
                    opened = when
                elif (item.get("fromString") or "").lower() == "blocked" and opened:
                    spans.append((opened, when))
                    opened = None
        if opened:
            spans.append((opened, datetime.max.replace(tzinfo=timezone.utc)))
        pts = f.get("customfield_10016")
        out.append(Issue(key=it.get("key", ""), project=((f.get("project") or {}).get("key") or ""), title=f.get("summary") or "",
                         assignee=by_jira.get(who, ""), points=float(pts) if isinstance(pts, (int, float)) else 0.0, status=status,
                         done=done, created=parse_dt(f.get("created")), resolved=parse_dt(f.get("resolutiondate")),
                         blocked_spans=spans, labels=[str(x) for x in (f.get("labels") or [])],
                         url=f"https://{site}/browse/{it.get('key')}" if site else ""))
    return out


def fetch_jira(cfg: Dict[str, str], env: Dict[str, str], since: datetime) -> List[dict]:
    site = (cfg.get("site") or "").replace("https://", "").strip("/")
    email, token = cfg.get("email", ""), env.get("JIRA_API_TOKEN", "")
    if not (site and email and token):
        raise ValueError("Jira needs site and email in settings.ini and JIRA_API_TOKEN in .env")
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    jql = cfg.get("jql") or f"updated >= '{since.date().isoformat()}' ORDER BY updated DESC"
    issues, start = [], 0
    while True:
        q = urllib.parse.urlencode({"jql": jql, "startAt": start, "maxResults": 100, "expand": "changelog",
                                    "fields": "summary,status,assignee,customfield_10016,project,labels,created,resolutiondate"})
        req = urllib.request.Request(f"https://{site}/rest/api/3/search?{q}", headers={
            "Authorization": f"Basic {auth}", "Accept": "application/json", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
        batch = data.get("issues") or []
        issues += batch
        start += len(batch)
        if not batch or start >= int(data.get("total") or 0) or start >= 2000:
            return issues


# ----------------------------------------------------------------------------- Slack (read-only)


def normalise_slack(data: dict, people: List[Person], kudos_channel: str, tz_hours: float) -> Tuple[List[Activity], List[Recognition]]:
    """Activity keeps only (person, local time). Recognition keeps the public kudos text."""
    by_slack = {p.slack_id: p for p in people if p.slack_id}
    names = {u.get("id"): (u.get("real_name") or u.get("name") or "") for u in data.get("users") or []}
    shift = timedelta(hours=tz_hours)
    acts: List[Activity] = []
    recs: List[Recognition] = []
    for ch in data.get("channels") or []:
        is_kudos = (ch.get("name") or "").lstrip("#").lower() == kudos_channel.lstrip("#").lower()
        for m in ch.get("messages") or []:
            if m.get("subtype") or not m.get("ts"):
                continue
            when = datetime.fromtimestamp(float(m["ts"]), tz=timezone.utc) + shift
            author = by_slack.get(m.get("user", ""))
            if author and not is_kudos:
                acts.append(Activity(author.id, when))
            if is_kudos:
                text = m.get("text") or ""
                to = [by_slack[u].id for u in re.findall(r"<@([A-Z0-9]+)>", text) if u in by_slack]
                clean = re.sub(r"<@([A-Z0-9]+)>", lambda mm: "@" + (by_slack[mm.group(1)].name if mm.group(1) in by_slack
                                                                     else names.get(mm.group(1), "someone")), text)
                giver = author.name if author else names.get(m.get("user", ""), "Someone")
                if to:
                    recs.append(Recognition(f"KU-{m['ts'].split('.')[0][-6:]}", when, giver, to, clean[:600], f"Slack #{kudos_channel.lstrip('#')}"))
    return acts, recs


def _slack(token: str, method: str, **params) -> dict:
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"https://slack.com/api/{method}?{q}", headers={"Authorization": f"Bearer {token}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    if not data.get("ok"):
        raise ValueError(f"Slack {method}: {data.get('error')}")
    return data


def fetch_slack(cfg: Dict[str, str], env: Dict[str, str], since: datetime) -> dict:
    """Reads users and channel history (read-only scopes: channels:history, channels:read, users:read)."""
    token = env.get("SLACK_TOKEN", "")
    if not token:
        raise ValueError("Slack needs SLACK_TOKEN in .env")
    users = _slack(token, "users.list", limit=500).get("members") or []
    chans = [c for c in _slack(token, "conversations.list", types="public_channel", exclude_archived="true", limit=500).get("channels") or []
             if c.get("is_member")]
    out = {"users": [{"id": u.get("id"), "real_name": (u.get("profile") or {}).get("real_name", "")} for u in users], "channels": []}
    for c in chans[:50]:
        msgs, cursor = [], ""
        for _ in range(20):
            data = _slack(token, "conversations.history", channel=c["id"], oldest=str(since.timestamp()), limit=200,
                          **({"cursor": cursor} if cursor else {}))
            msgs += [{"user": m.get("user"), "ts": m.get("ts"), "subtype": m.get("subtype"),
                      "text": m.get("text") if c.get("name") == cfg.get("kudos_channel", "kudos") else ""} for m in data.get("messages") or []]
            cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        out["channels"].append({"id": c["id"], "name": c.get("name"), "messages": msgs})
    return out


# ----------------------------------------------------------------------------- everything


def load_all(folder: Path, jira_cfg: Dict[str, str], slack_cfg: Dict[str, str], env: Dict[str, str], since: datetime,
             tz_hours: float = 0.0, demo: bool = False) -> Sources:
    src = Sources()
    team = folder / "team.csv"
    if not team.is_file():
        src.warnings.append("No team.csv yet. Copy templates/team_template.csv to my_data/team.csv and list your team.")
        return src
    src.people = load_team(team)
    src.loaded.append("team.csv")
    load_files(folder, src)
    # Jira: demo fixture, else live (when enabled), else an exported jira.json in the data folder.
    raw_issues: Optional[List[dict]] = None
    if demo or not _yes(jira_cfg.get("enabled")):
        if (folder / "jira.json").is_file():
            raw_issues = json.loads((folder / "jira.json").read_text(encoding="utf-8")).get("issues") or []
            src.loaded.append("jira.json")
    else:
        try:
            raw_issues = fetch_jira(jira_cfg, env, since)
            src.loaded.append("Jira (live, read-only)")
        except (ValueError, urllib.error.URLError, OSError) as exc:
            src.warnings.append(f"Jira: {exc}")
    if raw_issues is not None:
        src.issues = normalise_jira(raw_issues, src.people, jira_cfg.get("site", ""))
    slack_data: Optional[dict] = None
    if demo or not _yes(slack_cfg.get("enabled")):
        if (folder / "slack.json").is_file():
            slack_data = json.loads((folder / "slack.json").read_text(encoding="utf-8"))
            src.loaded.append("slack.json")
    else:
        try:
            slack_data = fetch_slack(slack_cfg, env, since)
            src.loaded.append("Slack (live, read-only)")
        except (ValueError, urllib.error.URLError, OSError) as exc:
            src.warnings.append(f"Slack: {exc}")
    if slack_data is not None:
        acts, recs = normalise_slack(slack_data, src.people, slack_cfg.get("kudos_channel", "kudos"), tz_hours)
        src.activity += acts
        src.recognition += recs
    src.recognition.sort(key=lambda r: r.when, reverse=True)
    return src
