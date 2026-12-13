"""Read-only live connections: Google Calendar (secret iCal address), GitHub commits and Jira ticket activity.

Every call here is an HTTP GET that reads data. Nothing can create, change or delete anything in those systems.
Secrets come from the .env file only:
  Google Calendar  one secret iCal address per person, in settings.ini [calendars] as  person@email = ENV_VAR_NAME,
                   with ENV_VAR_NAME=https://calendar.google.com/calendar/ical/.../basic.ics in .env
                   (Google Calendar > Settings > your calendar > "Secret address in iCal format")
  GitHub           GITHUB_TOKEN (a fine-grained token with read-only "Contents" access), repos in settings.ini [github]
  Jira             JIRA_API_TOKEN, plus site, email and project keys in settings.ini [jira]
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from typing import Dict, List

from ..data import Dataset, Signal, commits_from_github, events_from_ics, tickets_from_jira

UA = "Auto Time (read-only)"
MAX_PAGES = 20


def _get(url: str, headers: Dict[str, str]) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers}, method="GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def calendars(s, env: Dict[str, str], ds: Dataset) -> List[Signal]:
    out: List[Signal] = []
    for pair in s.calendars:
        email, _, var = (x.strip() for x in pair.partition("="))
        url = env.get(var, "")
        owner = ds.person_by(email)
        if not url or owner is None:
            ds.notes.append(f"Calendar for {email}: {'no address in .env (' + var + ')' if not url else 'not in people.csv'}.")
            continue
        if not url.startswith("https://"):
            ds.notes.append(f"Calendar for {email}: the address must start with https://.")
            continue
        try:
            out += events_from_ics(_get(url, {}).decode("utf-8", "replace"), owner, ds, s.utc_offset_hours, source="google calendar")
        except Exception as exc:
            ds.notes.append(f"Could not read the calendar for {email}: {type(exc).__name__}.")
    return out


def github(s, env: Dict[str, str], ds: Dataset, since: date) -> List[Signal]:
    token = env.get("GITHUB_TOKEN", "")
    if not s.github_repos:
        return []
    if not token:
        ds.notes.append("GitHub repos are listed in settings.ini, but GITHUB_TOKEN is not in .env.")
        return []
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    out: List[Signal] = []
    for repo in s.github_repos:
        rows: List[dict] = []
        try:
            for page in range(1, MAX_PAGES + 1):
                q = urllib.parse.urlencode({"since": f"{since.isoformat()}T00:00:00Z", "per_page": 100, "page": page})
                batch = json.loads(_get(f"https://api.github.com/repos/{repo}/commits?{q}", headers))
                rows += batch
                if len(batch) < 100:
                    break
        except urllib.error.HTTPError as exc:
            ds.notes.append(f"GitHub returned {exc.code} for {repo}. Check the repo name and GITHUB_TOKEN.")
        except Exception as exc:
            ds.notes.append(f"Could not read GitHub {repo}: {type(exc).__name__}.")
        out += commits_from_github(repo, rows, ds, s.utc_offset_hours)
    return out


def jira(s, env: Dict[str, str], ds: Dataset, since: date) -> List[Signal]:
    token = env.get("JIRA_API_TOKEN", "")
    if not (s.jira_site and s.jira_projects):
        return []
    if not (token and s.jira_email):
        ds.notes.append("Jira is set up in settings.ini, but JIRA_API_TOKEN (.env) or the Jira email is missing.")
        return []
    auth = base64.b64encode(f"{s.jira_email}:{token}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Accept": "application/json"}
    site = s.jira_site.rstrip("/")
    if not site.startswith("https://"):
        site = "https://" + site
    jql = f"project in ({', '.join(s.jira_projects)}) AND updated >= \"{since.isoformat()}\" ORDER BY updated DESC"
    issues: List[dict] = []
    token_next = ""
    try:
        for _ in range(MAX_PAGES):
            q = {"jql": jql, "fields": "summary,comment,project", "expand": "changelog", "maxResults": 100}
            if token_next:
                q["nextPageToken"] = token_next
            data = json.loads(_get(f"{site}/rest/api/3/search/jql?{urllib.parse.urlencode(q)}", headers))
            issues += data.get("issues", [])
            token_next = data.get("nextPageToken") or ""
            if not token_next:
                break
    except urllib.error.HTTPError as exc:
        ds.notes.append(f"Jira returned {exc.code}. Check the site, email and JIRA_API_TOKEN.")
    except Exception as exc:
        ds.notes.append(f"Could not read Jira: {type(exc).__name__}.")
    return tickets_from_jira({"issues": issues}, ds, s.utc_offset_hours)


def fetch_all(s, env: Dict[str, str], ds: Dataset, since: date) -> List[Signal]:
    return calendars(s, env, ds) + github(s, env, ds, since) + jira(s, env, ds, since)
