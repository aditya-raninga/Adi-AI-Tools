"""Read-only timesheet connections: Harvest and Clockify.

Each one only reads time entries. Nothing here can create, change or delete anything in your
time-tracking tool. (The Clockify report endpoint is a POST, but it is a read-only report query.)
Tokens come from the .env file: HARVEST_TOKEN, CLOCKIFY_API_KEY.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from typing import Dict, List, Optional

from ..data import Entry, Project, norm, parse_date

MAX_PAGES = 200
UA = "Profit Guard (read-only)"


def _request(url: str, headers: Dict[str, str], body: Optional[dict] = None):
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, headers={"Accept": "application/json", "User-Agent": UA,
                                                              **({"Content-Type": "application/json"} if data else {}), **headers},
                                     method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(int(exc.headers.get("Retry-After", "5")) + 1)
                continue
            raise


def _pid(name: str, projects: List[Project]) -> str:
    k = norm(name)
    for p in projects:
        if norm(p.name) == k or norm(p.id) == k:
            return p.id
    return name


def harvest_entries_from_json(rows: List[dict], projects: List[Project]) -> List[Entry]:
    out = []
    for e in rows:
        day = parse_date(e.get("spent_date", ""))
        if not day or not e.get("hours"):
            continue
        out.append(Entry(id=f"H{e.get('id', len(out) + 1)}", day=day, person=(e.get("user") or {}).get("name", "Unknown"),
                         project=_pid((e.get("project") or {}).get("name", ""), projects), hours=float(e["hours"]),
                         billable=bool(e.get("billable", True)), task=(e.get("task") or {}).get("name", ""), notes=e.get("notes") or ""))
    return out


def load_harvest(token: str, account: str, since: date, projects: List[Project], notes: List[str]) -> List[Entry]:
    if not (token and account):
        notes.append("Harvest is switched on, but HARVEST_TOKEN (.env) or account_id (settings.ini) is missing.")
        return []
    headers = {"Authorization": f"Bearer {token}", "Harvest-Account-Id": account}
    rows: List[dict] = []
    url = "https://api.harvestapp.com/v2/time_entries?" + urllib.parse.urlencode({"from": since.isoformat(), "per_page": 2000})
    try:
        for _ in range(MAX_PAGES):
            data = _request(url, headers)
            rows += data.get("time_entries", [])
            url = (data.get("links") or {}).get("next")
            if not url:
                break
    except urllib.error.HTTPError as exc:
        notes.append(f"Harvest returned an error ({exc.code}). Check HARVEST_TOKEN and account_id.")
    except Exception as exc:
        notes.append(f"Could not read Harvest: {exc}")
    return harvest_entries_from_json(rows, projects)


def clockify_entries_from_json(rows: List[dict], projects: List[Project]) -> List[Entry]:
    out = []
    for e in rows:
        interval = e.get("timeInterval") or {}
        seconds = interval.get("duration") or 0
        if isinstance(seconds, str):
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", seconds)
            seconds = (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)) if m else 0
        day = parse_date(str(interval.get("start", ""))[:10])
        if not day or seconds <= 0:
            continue
        out.append(Entry(id=f"C{e.get('_id', len(out) + 1)}", day=day, person=e.get("userName", "Unknown"),
                         project=_pid(e.get("projectName") or "", projects), hours=round(seconds / 3600, 2),
                         billable=bool(e.get("billable", True)), task=e.get("taskName", "") or "", notes=e.get("description", "") or ""))
    return out


def load_clockify(key: str, workspace: str, since: date, projects: List[Project], notes: List[str]) -> List[Entry]:
    if not (key and workspace):
        notes.append("Clockify is switched on, but CLOCKIFY_API_KEY (.env) or workspace_id (settings.ini) is missing.")
        return []
    url = f"https://reports.api.clockify.me/v1/workspaces/{workspace}/reports/detailed"
    rows: List[dict] = []
    try:
        for page in range(1, MAX_PAGES):
            body = {"dateRangeStart": f"{since.isoformat()}T00:00:00.000Z", "dateRangeEnd": f"{date.today().isoformat()}T23:59:59.999Z",
                    "detailedFilter": {"page": page, "pageSize": 1000}, "exportType": "JSON"}
            batch = (_request(url, {"X-Api-Key": key}, body) or {}).get("timeentries", [])
            rows += batch
            if len(batch) < 1000:
                break
    except urllib.error.HTTPError as exc:
        notes.append(f"Clockify returned an error ({exc.code}). Check CLOCKIFY_API_KEY and workspace_id.")
    except Exception as exc:
        notes.append(f"Could not read Clockify: {exc}")
    return clockify_entries_from_json(rows, projects)
