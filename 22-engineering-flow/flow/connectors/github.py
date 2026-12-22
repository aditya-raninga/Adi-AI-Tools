"""GitHub, read-only: pull requests (with first commit and reviews), production deployments and incident issues.

Uses a fine-grained personal access token with read access to Contents/metadata, Pull requests, Deployments and
Issues. Only GET requests are sent. Engineering Flow cannot comment, merge, deploy or change anything.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import PR, Dataset, Deploy, Incident, parse_ts

SECRET = "GITHUB_TOKEN"
API = "https://api.github.com"
UA = "Engineering Flow (read-only)"
JIRA_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")


def _headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token.strip()}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": UA}


def http_get(url: str, token: str, timeout: int = 30):
    req = urllib.request.Request(url, method="GET", headers=_headers(token))
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and exc.headers.get("Retry-After") and attempt < 3:
                time.sleep(min(60, int(exc.headers.get("Retry-After") or 5) + 1))
                continue
            raise
    return None


def friendly(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"GitHub refused the token (HTTP {exc.code}). Check it has read access to these repositories."
        if exc.code == 404:
            return "GitHub could not find that owner or repository (HTTP 404), or the token cannot see it."
        return f"GitHub returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach GitHub: {getattr(exc, 'reason', exc)}."
    return f"GitHub: {exc}"


def normalise_repo(repo: str, team: str, raw: dict, env: str = "production") -> Tuple[List[PR], List[Deploy], List[Incident]]:
    """raw: {pulls, commits: {number: [...]}, reviews: {number: [...]}, deployments, statuses: {id: [...]}, incidents}
    in the shapes the GitHub REST API returns."""
    prs: List[PR] = []
    for p in raw.get("pulls", []):
        n = int(p.get("number", 0))
        commits = (raw.get("commits") or {}).get(str(n), [])
        firsts = [parse_ts(((c.get("commit") or {}).get("author") or {}).get("date")) for c in commits]
        firsts = [x for x in firsts if x]
        reviews = [r for r in (raw.get("reviews") or {}).get(str(n), []) if r.get("submitted_at")]
        reviews.sort(key=lambda r: r["submitted_at"])
        approved = next((parse_ts(r["submitted_at"]) for r in reviews if r.get("state") == "APPROVED"), None)
        text = f"{p.get('title', '')} {(p.get('head') or {}).get('ref', '')}"
        m = JIRA_KEY.search(text)
        prs.append(PR(id=f"{repo}#{n}", repo=repo, number=n, title=(p.get("title") or "")[:200], author=(p.get("user") or {}).get("login", ""),
                      team=team, created=parse_ts(p.get("created_at")), first_commit=min(firsts) if firsts else None,
                      first_review=parse_ts(reviews[0]["submitted_at"]) if reviews else None, approved=approved,
                      merged=parse_ts(p.get("merged_at")), size=int(p.get("additions") or 0) + int(p.get("deletions") or 0),
                      reviewers=sorted({(r.get("user") or {}).get("login", "") for r in reviews} - {""}), jira_key=m.group(0) if m else ""))
    deploys: List[Deploy] = []
    for d in raw.get("deployments", []):
        if (d.get("environment") or "").lower() != env.lower():
            continue
        sts = sorted((raw.get("statuses") or {}).get(str(d.get("id")), []), key=lambda s: s.get("created_at", ""))
        final = sts[-1]["state"] if sts else "success"
        if final in ("pending", "queued", "in_progress"):
            continue
        deploys.append(Deploy(id=f"{repo}@{d.get('id')}", repo=repo, team=team, at=parse_ts(d.get("created_at")), ok=final == "success"))
    incidents: List[Incident] = []
    for i in raw.get("incidents", []):
        labels = [(lb.get("name") or "").lower() for lb in i.get("labels", [])]
        sev = next((lb for lb in labels if re.fullmatch(r"sev\d", lb)), "")
        incidents.append(Incident(id=f"INC-{repo}-{i.get('number')}", repo=repo, team=team, title=(i.get("title") or "")[:200],
                                  started=parse_ts(i.get("created_at")), resolved=parse_ts(i.get("closed_at")), severity=sev))
    return [p for p in prs if p.created], [d for d in deploys if d.at], [i for i in incidents if i.started]


def from_fixture(path: Path, teams: Dict[str, str], ds: Dataset) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for repo, raw in sorted(data.get("repos", {}).items()):
        prs, deps, incs = normalise_repo(repo, teams.get(repo, repo), raw)
        ds.prs += prs
        ds.deploys += deps
        ds.incidents += incs


def test(owner: str, token: str) -> Tuple[bool, str]:
    if not owner or not token:
        return False, "Enter the GitHub owner (organisation or user) and a read-only token."
    try:
        me = http_get(f"{API}/user", token)
    except Exception as exc:
        return False, friendly(exc)
    return True, f"Connected to GitHub as {(me or {}).get('login', 'you')} (read-only)."


def fetch(owner: str, repos: List[str], token: str, teams: Dict[str, str], days: int, env: str, ds: Dataset) -> None:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    for repo in repos:
        base = f"{API}/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}"
        raw: dict = {"pulls": [], "commits": {}, "reviews": {}, "deployments": [], "statuses": {}, "incidents": []}
        for page in range(1, 11):
            batch = http_get(f"{base}/pulls?state=all&sort=updated&direction=desc&per_page=100&page={page}", token) or []
            fresh = [p for p in batch if (parse_ts(p.get("updated_at")) or since) >= since]
            for p in fresh:
                n = p["number"]
                detail = http_get(f"{base}/pulls/{n}", token) or {}
                p["additions"], p["deletions"] = detail.get("additions", 0), detail.get("deletions", 0)
                raw["commits"][str(n)] = http_get(f"{base}/pulls/{n}/commits?per_page=100", token) or []
                raw["reviews"][str(n)] = http_get(f"{base}/pulls/{n}/reviews?per_page=100", token) or []
            raw["pulls"] += fresh
            if len(fresh) < len(batch) or len(batch) < 100:
                break
        for page in range(1, 6):
            batch = http_get(f"{base}/deployments?environment={urllib.parse.quote(env)}&per_page=100&page={page}", token) or []
            batch = [d for d in batch if (parse_ts(d.get("created_at")) or since) >= since]
            for d in batch:
                raw["statuses"][str(d["id"])] = http_get(f"{base}/deployments/{d['id']}/statuses?per_page=20", token) or []
            raw["deployments"] += batch
            if len(batch) < 100:
                break
        issues = http_get(f"{base}/issues?labels=incident&state=all&since={since.strftime('%Y-%m-%dT%H:%M:%SZ')}&per_page=100", token) or []
        raw["incidents"] = [i for i in issues if "pull_request" not in i]
        prs, deps, incs = normalise_repo(repo, teams.get(repo, teams.get(repo.lower(), repo)), raw, env)
        ds.prs += prs
        ds.deploys += deps
        ds.incidents += incs
