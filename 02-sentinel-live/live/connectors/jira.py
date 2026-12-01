"""Jira Cloud, read-only: the open issues in one project become ticket cards on the account.

Runs one JQL search with your email and an API token (GET only). Sentinel Live cannot create, edit, move or
comment on an issue.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.parse
import urllib.request
from typing import List

from ..context import Item, parse_day, words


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


def normalise(issues: List[dict], site: str) -> List[Item]:
    out = []
    for issue in issues:
        f = issue.get("fields") or {}
        key = issue.get("key", "")
        status = (f.get("status") or {}).get("name", "")
        labels = [str(x).lower() for x in f.get("labels") or []]
        if "blocked" in labels and "block" not in status.lower():
            status = f"{status} (blocked)"
        title = f.get("summary") or key
        out.append(Item(id=key, kind="ticket", title=title, status=status, owner=(f.get("assignee") or {}).get("displayName", ""),
                        due=parse_day(f.get("duedate")), detail=adf_text(f.get("description")).strip()[:400], source="Jira",
                        keywords=[w for w in words(title) if len(w) > 4][:4], url=f"https://{site}/browse/{key}" if site else ""))
    return out


def fetch(site: str, email: str, token: str, project: str, limit: int = 200) -> List[Item]:
    site = re.sub(r"^https?://", "", site.strip()).strip("/")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,20}", project or ""):
        raise ValueError(f"'{project}' is not a Jira project key")
    jql = f"project = {project} AND statusCategory != Done ORDER BY updated DESC"
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    issues = []
    next_token = ""
    seen = set()
    while len(issues) < limit:
        params = {"jql": jql, "maxResults": min(limit - len(issues), 100),
                  "fields": "summary,status,assignee,duedate,labels,description"}
        if next_token:
            params["nextPageToken"] = next_token
        query = urllib.parse.urlencode(params)
        req = urllib.request.Request(f"https://{site}/rest/api/3/search/jql?{query}", method="GET",
                                     headers={"Authorization": f"Basic {auth}", "Accept": "application/json", "User-Agent": "Sentinel Live (read-only)"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
        issues.extend(data.get("issues", []))
        next_token = data.get("nextPageToken", "")
        if data.get("isLast") is True or not next_token or next_token in seen:
            break
        seen.add(next_token)
    return normalise(issues[:limit], site)
