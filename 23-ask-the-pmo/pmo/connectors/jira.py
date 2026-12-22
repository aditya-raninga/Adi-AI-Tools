"""Jira Cloud, read-only: issues for the issues table (key, project, type, status, priority, assignee, points, dates, sprint).

JQL search with your email and an API token, GET requests only. Ask the PMO cannot create, edit, move or comment on issues.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Tuple

SECRET = "JIRA_API_TOKEN"
UA = "Ask the PMO (read-only)"
POINTS, SPRINT = "customfield_10016", "customfield_10020"
MAX_ISSUES = 5000


def site_of(raw: str) -> str:
    return re.sub(r"^https?://", "", (raw or "").strip()).strip("/")


def _headers(email: str, token: str) -> Dict[str, str]:
    auth = base64.b64encode(f"{email.strip()}:{token.strip()}".encode()).decode()
    return {"Authorization": f"Basic {auth}", "Accept": "application/json", "User-Agent": UA}


def http_get(url: str, headers: Dict[str, str]) -> dict:
    req = urllib.request.Request(url, method="GET", headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(min(30, int(exc.headers.get("Retry-After", "5") or 5) + 1))
                continue
            raise
    return {}


def friendly(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return {401: "Jira refused the credentials (HTTP 401).", 403: "Jira refused access (HTTP 403).",
                404: "Jira could not find that address (HTTP 404)."}.get(exc.code, f"Jira returned HTTP {exc.code}.")
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Jira: {getattr(exc, 'reason', exc)}."
    return f"Jira: {exc}"


def to_csv(issues: List[dict]) -> str:
    """Jira search results -> issues.csv in this tool's schema."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["issue_key", "project_id", "type", "status", "priority", "assignee", "story_points", "created", "resolved", "sprint"])
    for i in issues:
        f = i.get("fields") or {}
        sprints = [s for s in (f.get(SPRINT) or []) if isinstance(s, dict)]
        w.writerow([i.get("key", ""), (f.get("project") or {}).get("key", ""), (f.get("issuetype") or {}).get("name", ""),
                    (f.get("status") or {}).get("name", ""), (f.get("priority") or {}).get("name", ""), (f.get("assignee") or {}).get("displayName", ""),
                    f.get(POINTS) if isinstance(f.get(POINTS), (int, float)) else "", (f.get("created") or "")[:10], (f.get("resolutiondate") or "")[:10],
                    sprints[-1].get("name", "") if sprints else ""])
    return buf.getvalue()


def test(site: str, email: str, token: str) -> Tuple[bool, str]:
    site = site_of(site)
    if not site or "." not in site or not email or not token:
        return False, "Enter your Jira site, email and an API token."
    try:
        me = http_get(f"https://{site}/rest/api/3/myself", _headers(email, token))
    except Exception as exc:
        return False, friendly(exc)
    return True, f"Connected to {site} as {me.get('displayName') or email} (read-only)."


def fetch(site: str, email: str, token: str, projects: List[str]) -> List[dict]:
    site = site_of(site)
    jql = f"project in ({', '.join(projects)}) ORDER BY created ASC"
    fields = f"project,issuetype,status,priority,assignee,created,resolutiondate,{POINTS},{SPRINT}"
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": fields}
        if page:
            params["nextPageToken"] = page
        data = http_get(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), _headers(email, token))
        issues += data.get("issues", [])
        page = data.get("nextPageToken")
        if not page or data.get("isLast") or not data.get("issues"):
            break
    return issues
