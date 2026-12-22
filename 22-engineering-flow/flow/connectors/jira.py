"""Jira Cloud, read-only: issues with their status history, type, labels, assignee and epic.

JQL search with your email and an API token, GET requests only. Engineering Flow cannot create, edit, move or comment on issues.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Dataset, Issue, parse_ts

SECRET = "JIRA_API_TOKEN"
UA = "Engineering Flow (read-only)"
MAX_ISSUES = 3000
POINTS_FIELD = "customfield_10016"


def site_of(raw: str) -> str:
    return re.sub(r"^https?://", "", (raw or "").strip()).strip("/")


def _headers(email: str, token: str) -> Dict[str, str]:
    auth = base64.b64encode(f"{email.strip()}:{token.strip()}".encode()).decode()
    return {"Authorization": f"Basic {auth}", "Accept": "application/json", "User-Agent": UA}


def http_get(url: str, headers: Dict[str, str], timeout: int = 30) -> dict:
    req = urllib.request.Request(url, method="GET", headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(min(30, int(exc.headers.get("Retry-After", "5") or 5) + 1))
                continue
            raise
    return {}


def friendly(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"Jira refused the credentials (HTTP {exc.code}). Check the email, token and read permissions."
        if exc.code == 404:
            return "Jira could not find that address (HTTP 404). Check the site."
        return f"Jira returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Jira: {getattr(exc, 'reason', exc)}."
    return f"Jira: {exc}"


def category_of(issuetype: str, labels: List[str]) -> str:
    """Investment category: labels win (tech-debt, ktlo, maintenance), then the issue type."""
    ls = {x.lower() for x in labels}
    if ls & {"tech-debt", "techdebt", "tech_debt", "refactor"}:
        return "Tech debt"
    if ls & {"ktlo", "maintenance", "support", "ops", "upgrade"}:
        return "KTLO"
    t = (issuetype or "").lower()
    if t in ("bug", "defect", "incident", "hotfix"):
        return "Bug"
    if t in ("chore", "maintenance", "support"):
        return "KTLO"
    return "Feature"


def normalise(issues: List[dict], teams: Dict[str, str]) -> List[Issue]:
    out: List[Issue] = []
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        created = parse_ts(f.get("created"))
        if not key or created is None:
            continue
        project = ((f.get("project") or {}).get("key")) or key.split("-")[0]
        changes = []
        for h in (issue.get("changelog") or {}).get("histories", []) or []:
            ts = parse_ts(h.get("created"))
            for item in h.get("items", []) or []:
                if item.get("field") == "status" and ts:
                    changes.append((ts, item.get("fromString") or "", item.get("toString") or ""))
        changes.sort(key=lambda x: x[0])
        status = (f.get("status") or {}).get("name", "")
        first = changes[0][1] if changes else status
        history = [(created, first)] + [(ts, to) for ts, _, to in changes if to]
        pts = f.get(POINTS_FIELD)
        parent = f.get("parent") or {}
        out.append(Issue(key=key, title=(f.get("summary") or "")[:200], team=teams.get(project, project),
                         category=category_of(((f.get("issuetype") or {}).get("name") or ""), f.get("labels") or []),
                         assignee=(f.get("assignee") or {}).get("displayName", ""), created=created, status=status, history=history,
                         points=float(pts) if isinstance(pts, (int, float)) else None,
                         epic=((parent.get("fields") or {}).get("summary") or parent.get("key") or "")))
    return out


def from_fixture(path: Path, teams: Dict[str, str], ds: Dataset) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    ds.issues += normalise(data.get("issues", []), teams)


def test(site: str, email: str, token: str) -> Tuple[bool, str]:
    site = site_of(site)
    if not site or "." not in site or not email or not token:
        return False, "Enter your Jira site, email and an API token."
    try:
        me = http_get(f"https://{site}/rest/api/3/myself", _headers(email, token))
    except Exception as exc:
        return False, friendly(exc)
    return True, f"Connected to {site} as {me.get('displayName') or email} (read-only)."


def fetch(site: str, email: str, token: str, projects: List[str], days: int, teams: Dict[str, str], ds: Dataset) -> None:
    site = site_of(site)
    jql = f"project in ({', '.join(projects)}) AND (updated >= -{max(1, int(days))}d OR statusCategory != Done) ORDER BY created ASC"
    fields = f"summary,status,created,issuetype,labels,assignee,project,parent,{POINTS_FIELD}"
    issues: List[dict] = []
    page: Optional[str] = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": fields, "expand": "changelog"}
        if page:
            params["nextPageToken"] = page
        data = http_get(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), _headers(email, token))
        issues += data.get("issues", [])
        page = data.get("nextPageToken")
        if not page or data.get("isLast") or not data.get("issues"):
            break
    ds.issues += normalise(issues, teams)
