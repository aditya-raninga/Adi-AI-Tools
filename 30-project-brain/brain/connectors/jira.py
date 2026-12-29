"""Jira Cloud, read-only: issues in each client's projects (status, assignee, due date, estimate, sprint, blocked).

Uses a JQL search with your email and an API token. Project Brain cannot create, edit, move or comment on an issue.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Client, Task, parse_day, parse_dt
from .common import client_by_project, friendly_http, http_json, query

ID = "jira"
NAME = "Jira"
FIELDS = [
    {"name": "site", "label": "Jira site", "secret": False, "help": "Your Jira Cloud address, for example youragency.atlassian.net.",
     "where": "The first part of the address bar when you open Jira."},
    {"name": "email", "label": "Your Jira email", "secret": False, "help": "The email you sign in to Jira with.",
     "where": "Your Atlassian account email."},
    {"name": "JIRA_API_TOKEN", "label": "Jira API token", "secret": True,
     "help": "An API token acts as you, with your own read access. Project Brain only runs searches.",
     "where": "id.atlassian.com/manage-profile/security/api-tokens > Create API token."},
]
SCOPES = ["Search and read issues in the client projects you list (JQL search, read-only)", "Read your own profile, to test the connection"]
SPRINT_FIELD, POINTS_FIELD, FLAGGED_FIELD = "customfield_10020", "customfield_10016", "customfield_10021"
MAX_ISSUES = 2000


def needs() -> str:
    return ""


def _site(cfg: Dict[str, str]) -> str:
    site = re.sub(r"^https?://", "", cfg.get("site", "").strip()).strip("/")
    return site


def _headers(cfg: Dict[str, str]) -> Dict[str, str]:
    auth = base64.b64encode(f"{cfg.get('email', '').strip()}:{cfg.get('JIRA_API_TOKEN', '').strip()}".encode()).decode()
    return {"Authorization": f"Basic {auth}"}


def adf_text(node) -> str:
    """Jira's rich-text description (Atlassian Document Format) -> plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_text(n) for n in node)
    if node.get("type") == "text":
        return node.get("text", "")
    inner = adf_text(node.get("content") or [])
    return inner + ("\n" if node.get("type") in ("paragraph", "heading", "listItem") else "")


def _pick_sprint(value) -> dict:
    sprints = [s for s in (value or []) if isinstance(s, dict)]
    for state in ("active", "future", "closed"):
        hit = [s for s in sprints if s.get("state") == state]
        if hit:
            return sorted(hit, key=lambda s: s.get("startDate") or "")[-1 if state == "closed" else 0]
    return {}


def normalise(issues: List[dict], site: str, clients: List[Client], fields: Optional[Dict[str, str]] = None) -> List[Task]:
    """Jira search results -> Tasks. Issues in projects no client is linked to are skipped."""
    f_sprint = (fields or {}).get("sprint_field", SPRINT_FIELD)
    f_points = (fields or {}).get("points_field", POINTS_FIELD)
    f_flag = (fields or {}).get("flagged_field", FLAGGED_FIELD)
    out: List[Task] = []
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        client = client_by_project(clients, ((f.get("project") or {}).get("key")) or key.split("-")[0])
        if client is None:
            continue
        status = f.get("status") or {}
        done = (status.get("statusCategory") or {}).get("key") == "done"
        sprint = _pick_sprint(f.get(f_sprint))
        points = f.get(f_points)
        seconds = f.get("timeoriginalestimate")
        estimate = float(points) if isinstance(points, (int, float)) else (round(seconds / 3600.0, 1) if isinstance(seconds, (int, float)) else None)
        labels = [str(x).lower() for x in (f.get("labels") or [])]
        blockers = [ln for ln in (f.get("issuelinks") or []) if (ln.get("type") or {}).get("inward") == "is blocked by" and ln.get("inwardIssue")
                    and ((ln["inwardIssue"].get("fields") or {}).get("status") or {}).get("statusCategory", {}).get("key") != "done"]
        flagged = bool(f.get(f_flag))
        blocked = not done and (flagged or "blocked" in labels or status.get("name", "").lower() == "blocked" or bool(blockers))
        reason = ""
        if blockers:
            reason = "blocked by " + ", ".join(b["inwardIssue"].get("key", "") for b in blockers)
        elif flagged:
            reason = "flagged as an impediment"
        elif blocked:
            reason = "marked Blocked"
        out.append(Task(
            id=f"jira:{key}", source="jira", client=client.name, key=key, title=f.get("summary", "") or key, status=status.get("name", ""),
            assignee=(f.get("assignee") or {}).get("displayName", ""), due=parse_day(f.get("duedate")), updated=parse_dt(f.get("updated")),
            created=parse_dt(f.get("created")), type=((f.get("issuetype") or {}).get("name") or "task").lower(), estimate=estimate,
            sprint=sprint.get("name", ""), sprint_end=parse_day(sprint.get("endDate")), sprint_start=parse_day(sprint.get("startDate")),
            sprint_state=sprint.get("state", ""), blocked=blocked, blocked_reason=reason,
            url=f"https://{site}/browse/{key}" if site else "", done=done, text=adf_text(f.get("description")).strip()[:2000]))
    return out


def from_fixture(path: Path, clients: List[Client], since: datetime) -> List[Task]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [t for t in normalise(data.get("issues", []), data.get("site", ""), clients)
            if not t.done or (t.updated and t.updated >= since)]


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    site = _site(cfg)
    if not site or "." not in site:
        return False, "Enter your Jira site, for example youragency.atlassian.net."
    if not cfg.get("email") or not cfg.get("JIRA_API_TOKEN"):
        return False, "Enter your Jira email and an API token."
    try:
        me = http_json(f"https://{site}/rest/api/3/myself", _headers(cfg))
    except Exception as exc:
        return False, friendly_http(exc, "Jira")
    return True, f"Connected to {site} as {me.get('displayName') or cfg.get('email')} (read-only)."


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[Task]:
    site = _site(cfg)
    projects = sorted({p for c in clients for p in c.jira_projects})
    if not projects:
        return []
    days = max(1, (datetime.now(since.tzinfo) - since).days + 1)
    jql = f"project in ({', '.join(projects)}) AND (statusCategory != Done OR updated >= -{days}d) ORDER BY updated DESC"
    names = {"sprint_field": cfg.get("sprint_field") or SPRINT_FIELD, "points_field": cfg.get("points_field") or POINTS_FIELD,
             "flagged_field": cfg.get("flagged_field") or FLAGGED_FIELD}
    wanted = ",".join(["summary", "status", "assignee", "duedate", "updated", "created", "issuetype", "timeoriginalestimate", "labels",
                       "issuelinks", "description", "project"] + list(names.values()))
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": wanted, "nextPageToken": page}
        data = http_json(f"https://{site}/rest/api/3/search/jql?" + query(params), _headers(cfg))
        issues.extend(data.get("issues", []))
        page = data.get("nextPageToken")
        if not page or data.get("isLast"):
            break
    return normalise(issues, site, clients, names)
