"""The records Engineering Flow works on, independent of where they came from."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple


def parse_ts(value) -> Optional[datetime]:
    v = (value or "").strip() if isinstance(value, str) else ""
    if not v:
        return None
    v = v.replace("Z", "+00:00")
    if len(v) >= 5 and v[-5] in "+-" and v[-3] != ":" and v[-4:].isdigit():
        v = v[:-2] + ":" + v[-2:]
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
        except ValueError:
            continue
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


@dataclass
class PR:
    id: str                      # repo#number
    repo: str
    number: int
    title: str
    author: str
    team: str
    created: datetime
    first_commit: Optional[datetime] = None
    first_review: Optional[datetime] = None
    approved: Optional[datetime] = None
    merged: Optional[datetime] = None
    deployed: Optional[datetime] = None
    deploy_id: str = ""
    size: int = 0                # lines added + deleted
    reviewers: List[str] = field(default_factory=list)
    jira_key: str = ""


@dataclass
class Deploy:
    id: str
    repo: str
    team: str
    at: datetime
    ok: bool = True
    prs: List[str] = field(default_factory=list)
    incident: str = ""


@dataclass
class Incident:
    id: str
    repo: str
    team: str
    title: str
    started: datetime
    resolved: Optional[datetime] = None
    severity: str = ""
    deploy_id: str = ""


@dataclass
class Issue:
    key: str
    title: str
    team: str
    category: str
    assignee: str
    created: datetime
    status: str
    history: List[Tuple[datetime, str]] = field(default_factory=list)  # (when, status entered), first = created status
    points: Optional[float] = None
    epic: str = ""


@dataclass
class Dataset:
    prs: List[PR] = field(default_factory=list)
    deploys: List[Deploy] = field(default_factory=list)
    incidents: List[Incident] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)
    source: str = ""
    notes: List[str] = field(default_factory=list)

    def ids(self) -> set:
        return {p.id for p in self.prs} | {d.id for d in self.deploys} | {i.id for i in self.incidents} | {i.key for i in self.issues}

    def texts(self) -> Dict[str, str]:
        """Third-party text per record, for the injection scan and for Claude (wrapped as untrusted)."""
        out = {p.id: p.title for p in self.prs}
        out.update({i.id: i.title for i in self.incidents})
        out.update({i.key: i.title for i in self.issues})
        return out


def link_deploys(ds: Dataset, incident_window_hours: float = 48.0) -> None:
    """Each merged PR ships with the first deployment of its repo at or after the merge; an incident in the same repo
    within the window after a deployment (and before the next one) marks that deployment as a change failure."""
    by_repo: Dict[str, List[Deploy]] = {}
    for d in sorted(ds.deploys, key=lambda d: d.at):
        by_repo.setdefault(d.repo, []).append(d)
    for p in ds.prs:
        if p.merged is None:
            continue
        for d in by_repo.get(p.repo, []):
            if d.at >= p.merged and d.ok:
                p.deployed, p.deploy_id = d.at, d.id
                d.prs.append(p.id)
                break
    for inc in ds.incidents:
        if inc.deploy_id:
            d = next((d for d in ds.deploys if d.id == inc.deploy_id), None)
            if d:
                d.incident = inc.id
            continue
        deps = by_repo.get(inc.repo, [])
        for i, d in enumerate(deps):
            nxt = deps[i + 1].at if i + 1 < len(deps) else None
            if d.at <= inc.started and (inc.started - d.at).total_seconds() <= incident_window_hours * 3600 and (nxt is None or inc.started < nxt):
                d.incident, inc.deploy_id = inc.id, d.id
                break
