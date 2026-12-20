"""Jira Cloud, read-only: each issue's status history (changelog) becomes an event log.

Uses a JQL search with your email and an API token (GET requests only). Process X-Ray cannot create, edit,
move or comment on an issue.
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

from ..mining import EventLog, parse_ts

UA = "Process X-Ray (read-only)"
MAX_ISSUES = 3000
SECRET = "JIRA_API_TOKEN"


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


def normalise(issues: List[dict], project_names: Optional[Dict[str, str]] = None, source: str = "jira") -> EventLog:
    """Jira issues (with expand=changelog) -> event log. The first event is the status the issue was created in."""
    names = project_names or {}
    log = EventLog(source=source)
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        if not key:
            continue
        project = ((f.get("project") or {}).get("key")) or key.split("-")[0]
        attrs = {"client": names.get(project, project), "type": ((f.get("issuetype") or {}).get("name") or ""),
                 "priority": ((f.get("priority") or {}).get("name") or ""), "team": ((f.get("components") or [{}])[0] or {}).get("name", "")}
        summary = f.get("summary", "") or ""
        changes = []
        for hist in (issue.get("changelog") or {}).get("histories", []) or []:
            ts = parse_ts(hist.get("created", ""))
            who = (hist.get("author") or {}).get("displayName", "")
            for item in hist.get("items", []) or []:
                if item.get("field") == "status" and ts is not None:
                    changes.append((ts, item.get("fromString") or "", item.get("toString") or "", who))
        changes.sort(key=lambda x: x[0])
        created = parse_ts(f.get("created", ""))
        first = changes[0][1] if changes else ((f.get("status") or {}).get("name") or "")
        reporter = (f.get("reporter") or {}).get("displayName", "")
        if created is not None and first:
            log.add(key, first, created, reporter, attrs, summary)
        for ts, _, to, who in changes:
            if to:
                log.add(key, to, ts, who, attrs, summary)
    return log.finish()


def from_fixture(path: Path, project_names: Optional[Dict[str, str]] = None) -> EventLog:
    data = json.loads(path.read_text(encoding="utf-8"))
    return normalise(data.get("issues", []), project_names, source="demo")


def test(site: str, email: str, token: str) -> Tuple[bool, str]:
    site = site_of(site)
    if not site or "." not in site:
        return False, "Enter your Jira site, for example youragency.atlassian.net."
    if not email or not token:
        return False, "Enter your Jira email and an API token."
    try:
        me = http_get(f"https://{site}/rest/api/3/myself", _headers(email, token))
    except Exception as exc:
        return False, friendly(exc)
    return True, f"Connected to {site} as {me.get('displayName') or email} (read-only)."


def fetch(site: str, email: str, token: str, projects: List[str], days: int = 120,
          project_names: Optional[Dict[str, str]] = None) -> EventLog:
    site = site_of(site)
    if not projects:
        raise ValueError("List the Jira project keys to analyse (settings.ini, [jira] projects).")
    jql = f"project in ({', '.join(projects)}) AND created >= -{max(1, int(days))}d ORDER BY created ASC"
    fields = "summary,status,created,issuetype,priority,project,reporter,components"
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": fields, "expand": "changelog"}
        if page:
            params["nextPageToken"] = page
        data = http_get(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), _headers(email, token))
        batch = data.get("issues", [])
        for issue in batch:  # the search returns at most 40 changelog entries; page the rest (read-only GETs)
            cl = issue.get("changelog") or {}
            if cl.get("total", 0) > len(cl.get("histories", [])):
                start, hist = 0, []
                while True:
                    more = http_get(f"https://{site}/rest/api/3/issue/{issue['key']}/changelog?startAt={start}&maxResults=100",
                                    _headers(email, token))
                    hist += more.get("values", [])
                    start += 100
                    if more.get("isLast", True) or start >= more.get("total", 0):
                        break
                issue["changelog"] = {"histories": hist}
        issues.extend(batch)
        page = data.get("nextPageToken")
        if not page or data.get("isLast") or not batch:
            break
    return normalise(issues, project_names, source="jira")
