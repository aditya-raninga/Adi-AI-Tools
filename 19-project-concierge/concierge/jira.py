"""Jira, read-only: brings each client's Jira tickets into the workspace so the concierge can answer "what's the status of PROJ-12?".

It only reads (GET /rest/api/3/search/jql). Nothing in Jira is created, changed or commented on.
Needs JIRA_SITE (https://yourteam.atlassian.net), JIRA_EMAIL and JIRA_API_TOKEN in .env, and [data] jira_projects in settings.ini
mapping each client id in your workspace to a Jira project key, e.g.  jira_projects = kestrel=KES, marigold=MAR
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List

FIELDS = "summary,status,updated,issuetype"
STATUS_MAP = {"to do": "New", "open": "New", "backlog": "New", "in progress": "In progress", "in review": "In progress",
              "done": "Done", "closed": "Done", "resolved": "Done"}


def parse_map(text: str) -> Dict[str, str]:
    out = {}
    for part in (text or "").split(","):
        if "=" in part:
            cid, key = part.split("=", 1)
            if cid.strip() and key.strip():
                out[cid.strip()] = key.strip().upper()
    return out


def normalise(issues: List[dict]) -> List[dict]:
    """Jira issue objects -> workspace tickets."""
    out = []
    for it in issues:
        f = it.get("fields") or {}
        status = ((f.get("status") or {}).get("name") or "").strip()
        out.append({"id": it.get("key", ""), "title": (f.get("summary") or "").strip()[:200],
                    "status": STATUS_MAP.get(status.lower(), status or "New"), "updated": (f.get("updated") or "")[:10],
                    "type": ((f.get("issuetype") or {}).get("name") or "Task"), "note": ""})
    return [t for t in out if t["id"]]


def fetch(env: Dict[str, str], project_key: str, limit: int = 50) -> List[dict]:
    site, email, token = env.get("JIRA_SITE", "").rstrip("/"), env.get("JIRA_EMAIL", ""), env.get("JIRA_API_TOKEN", "")
    if not (site.startswith("https://") and email and token):
        raise ValueError("JIRA_SITE (https://...), JIRA_EMAIL and JIRA_API_TOKEN are needed in .env")
    jql = f'project = "{project_key}" ORDER BY updated DESC'
    url = f"{site}/rest/api/3/search/jql?" + urllib.parse.urlencode({"jql": jql, "fields": FIELDS, "maxResults": limit})
    auth = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {auth}", "Accept": "application/json",
                                               "User-Agent": "Project Concierge (read-only)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Jira returned HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise ValueError(f"could not reach Jira ({exc.reason})") from None
    return normalise(data.get("issues") or [])
