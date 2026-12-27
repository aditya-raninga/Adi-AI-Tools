"""Jira Cloud, read-only: issues matching a JQL search (for example the last sprint's issues) become sticky notes for a retro.

Uses your email and an API token, with your own read access. Only GET requests are sent: Workshop AI cannot create, edit,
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
from typing import Dict, List, Tuple

ID = "jira"
NAME = "Jira"
DEFAULT_JQL = "sprint in closedSprints() AND updated >= -14d ORDER BY updated DESC"
MAX_ISSUES = 60


def site_of(cfg: Dict[str, str]) -> str:
    return re.sub(r"^https?://", "", (cfg.get("site") or "").strip()).strip("/")


def _headers(cfg: Dict[str, str]) -> Dict[str, str]:
    auth = base64.b64encode(f"{(cfg.get('email') or '').strip()}:{(cfg.get('JIRA_API_TOKEN') or '').strip()}".encode()).decode()
    return {"Authorization": f"Basic {auth}", "Accept": "application/json", "User-Agent": "Workshop AI (read-only)"}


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
            return f"Jira refused the credentials (HTTP {exc.code}). Check the email, the API token and your read access."
        if exc.code == 404:
            return "Jira could not find that address (HTTP 404). Check the site."
        return f"Jira returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Jira: {getattr(exc, 'reason', exc)}."
    return f"Jira: {exc}"


def adf_text(node) -> str:
    """Jira's rich text (Atlassian Document Format) -> plain text."""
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


def normalise(issues: List[dict], site: str) -> List[dict]:
    out = []
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        text = (adf_text(f.get("description")).strip() or f.get("summary") or "").strip()
        if not text:
            continue
        reporter = f.get("reporter") or {}
        out.append({"source": "jira", "account": ((f.get("project") or {}).get("name") or key.split("-")[0])[:80],
                    "person": reporter.get("displayName", ""), "email": "", "date": (f.get("created") or "")[:10],
                    "title": f"{key} {f.get('summary') or ''}".strip()[:140], "text": text[:8000],
                    "ref": f"https://{site}/browse/{key}" if site else key})
    return out


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    site = site_of(cfg)
    if not site or "." not in site:
        return False, "Enter your Jira site, for example youragency.atlassian.net."
    if not cfg.get("email") or not cfg.get("JIRA_API_TOKEN"):
        return False, "Enter your Jira email and an API token."
    try:
        me = http_get(f"https://{site}/rest/api/3/myself", _headers(cfg))
    except Exception as exc:
        return False, friendly(exc)
    return True, f"Connected to {site} as {me.get('displayName') or cfg.get('email')} (read-only)."


def fetch(cfg: Dict[str, str]) -> List[dict]:
    site = site_of(cfg)
    jql = (cfg.get("jql") or DEFAULT_JQL).strip()
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_ISSUES:
        params = {"jql": jql, "maxResults": 100, "fields": "summary,description,created,reporter,project"}
        if page:
            params["nextPageToken"] = page
        data = http_get(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), _headers(cfg))
        issues.extend(data.get("issues", []))
        page = data.get("nextPageToken")
        if not page or data.get("isLast"):
            break
    return normalise(issues, site)
