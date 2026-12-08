"""Jira Cloud snapshot import (live two-way sync is in jira_sync.py). Project OS runs one JQL search with your email and API token and copies the issues
into a local board. It cannot create, edit, move or comment on anything in Jira.

The same normaliser reads a saved Jira search response (JSON) for the file import and the demo.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

SPRINT_FIELD, POINTS_FIELD = "customfield_10020", "customfield_10016"
MAX_ISSUES = 2000
UA = "Project OS (read-only import)"
PRIORITY_MAP = {"highest": 1, "blocker": 1, "critical": 1, "high": 2, "medium": 3, "low": 4, "lowest": 4, "trivial": 4, "minor": 4, "major": 2}


def site_of(value: str) -> str:
    return re.sub(r"^https?://", "", (value or "").strip()).strip("/")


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
            return f"Jira refused the credentials (HTTP {exc.code}). Check the email, API token and your read access."
        if exc.code == 400:
            return "Jira did not accept the JQL query (HTTP 400). Check it in Jira's issue search first."
        if exc.code == 404:
            return "Jira could not find that site (HTTP 404). Check the address, for example youragency.atlassian.net."
        return f"Jira returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Jira: {getattr(exc, 'reason', exc)}."
    return f"Jira: {exc}"


def fetch(site: str, email: str, token: str, jql: str) -> List[dict]:
    """GET-only JQL search, paged. Returns raw Jira issues."""
    site = site_of(site)
    if not site or "." not in site:
        raise ValueError("Enter your Jira site, for example youragency.atlassian.net.")
    if not email or not token:
        raise ValueError("Enter your Jira email and an API token.")
    if not (jql or "").strip():
        raise ValueError("Enter a JQL query, for example: project = KES AND statusCategory != Done")
    fields = ",".join(["summary", "status", "assignee", "duedate", "updated", "created", "issuetype", "priority", "labels", "issuelinks",
                       "description", "project", SPRINT_FIELD, POINTS_FIELD])
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": fields}
        if page:
            params["nextPageToken"] = page
        data = http_get(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), _headers(email, token))
        issues.extend(data.get("issues", []))
        page = data.get("nextPageToken")
        if not page or data.get("isLast"):
            break
    return issues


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
    if node.get("type") == "listItem":
        return "- " + inner
    return inner + ("\n" if node.get("type") in ("paragraph", "heading", "listItem", "bulletList", "orderedList") else "")


def _sprint(value) -> dict:
    sprints = [s for s in (value or []) if isinstance(s, dict)]
    for state in ("active", "future", "closed"):
        hit = [s for s in sprints if s.get("state") == state]
        if hit:
            return sorted(hit, key=lambda s: s.get("startDate") or "")[-1 if state == "closed" else 0]
    return {}


def map_type(name: str) -> str:
    n = (name or "").lower()
    if "bug" in n or "defect" in n:
        return "bug"
    if "improve" in n:
        return "improvement"
    if n in ("task", "sub-task", "subtask", "chore"):
        return "chore"
    return "feature"


def map_status(status: dict) -> str:
    cat = ((status or {}).get("statusCategory") or {}).get("key", "new")
    name = (status or {}).get("name", "").lower()
    if cat == "done":
        return "canceled" if any(w in name for w in ("cancel", "won't", "wont", "reject")) else "done"
    if cat == "indeterminate":
        return "in_review" if "review" in name or "qa" in name else "in_progress"
    return "todo" if name in ("to do", "todo", "selected for development", "ready") else "backlog"


def normalise(issues: List[dict], site: str = "") -> List[dict]:
    """Raw Jira issues -> plain records Velocity can import (no workspace ids yet)."""
    out = []
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        sp = _sprint(f.get(SPRINT_FIELD))
        pts = f.get(POINTS_FIELD)
        links = []
        for ln in f.get("issuelinks") or []:
            t = ((ln.get("type") or {}).get("name") or "").lower()
            kind = "blocks" if "block" in t else ("duplicates" if "dup" in t else "relates")
            if ln.get("outwardIssue"):
                links.append({"type": kind, "key": ln["outwardIssue"].get("key", "")})
            elif ln.get("inwardIssue") and kind == "relates":
                links.append({"type": kind, "key": ln["inwardIssue"].get("key", "")})
        out.append({
            "key": key, "title": f.get("summary") or key, "description": adf_text(f.get("description")).strip()[:20000],
            "status": map_status(f.get("status") or {}), "priority": PRIORITY_MAP.get(((f.get("priority") or {}).get("name") or "").lower(), 0),
            "type": map_type((f.get("issuetype") or {}).get("name", "")),
            "assignee": (f.get("assignee") or {}).get("displayName") or "", "assignee_email": (f.get("assignee") or {}).get("emailAddress") or "",
            "labels": [str(x).lower() for x in (f.get("labels") or [])], "due": f.get("duedate"),
            "estimate": pts if isinstance(pts, (int, float)) else None,
            "project": (f.get("project") or {}).get("name") or key.split("-")[0], "project_key": (f.get("project") or {}).get("key") or key.split("-")[0],
            "sprint": sp.get("name", ""), "sprint_start": (sp.get("startDate") or "")[:10], "sprint_end": (sp.get("endDate") or "")[:10],
            "created": f.get("created"), "updated": f.get("updated"), "url": f"https://{site}/browse/{key}" if site else "", "links": links,
        })
    return out


def from_export(text: str) -> Tuple[List[dict], str]:
    """A saved Jira search response ({"issues": [...]}) or a bare list of issues."""
    data = json.loads(text)
    if isinstance(data, list):
        return normalise(data), ""
    if isinstance(data, dict) and isinstance(data.get("issues"), list):
        return normalise(data["issues"], site_of(data.get("site", ""))), site_of(data.get("site", ""))
    raise ValueError("This JSON is not a Jira search export (expected an object with an 'issues' list).")
