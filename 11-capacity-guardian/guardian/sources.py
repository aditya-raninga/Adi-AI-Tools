"""Getting the team in: CSV files (templates/), the tool's own JSON, and Float (read-only API).

Nothing here writes to Float or any other system. Exports are CSV files for you to use.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Dict, List, Tuple

from .model import Allocation, Person, Project, Team, TimeOff, next_id, pdate, team_from_dict

PALETTE = ["#38bdf8", "#f472b6", "#a78bfa", "#34d399", "#fbbf24", "#fb923c", "#60a5fa", "#4ade80", "#e879f9", "#2dd4bf", "#facc15", "#f87171"]
FLOAT_BASE = "https://api.float.com/v3"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "x"


def _rows(text: str) -> List[Dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO((text or "").lstrip("﻿"))))
    return [{(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items()} for r in rows]


def _yes(v: str) -> bool:
    return (v or "").strip().lower() in ("yes", "y", "true", "1", "x")


def import_csv(t: Team, kind: str, text: str) -> Tuple[int, List[str]]:
    """Adds rows to the team. Returns (rows added, notes). People and projects are matched by name."""
    rows = _rows(text)
    if not rows:
        raise ValueError("The CSV file has no rows.")
    notes: List[str] = []
    added = 0
    by_name = {p.name.lower(): p for p in t.people}
    proj_by_name = {p.name.lower(): p for p in t.projects}

    def project_for(name: str) -> Project:
        p = proj_by_name.get(name.lower())
        if p is None:
            p = Project(id=slug(name), name=name, color=PALETTE[len(t.projects) % len(PALETTE)])
            while t.project(p.id):
                p.id += "-2"
            t.projects.append(p)
            proj_by_name[name.lower()] = p
            notes.append(f"New project added: {name}.")
        return p

    if kind == "people":
        if "name" not in rows[0]:
            raise ValueError("people.csv needs a name column (see templates/people_template.csv).")
        for r in rows:
            if not r.get("name") or r["name"].lower() in by_name:
                continue
            p = Person(id=slug(r["name"]), name=r["name"], role=r.get("role") or "Unassigned", weekly_hours=float(r.get("weekly_hours") or 40),
                       skills=[s.strip() for s in re.split(r"[;,]", r.get("skills", "")) if s.strip()], email=r.get("email", ""))
            t.people.append(p)
            by_name[p.name.lower()] = p
            added += 1
    elif kind == "projects":
        for r in rows:
            if not r.get("name"):
                continue
            p = project_for(r["name"])
            p.client = r.get("client") or p.client
            p.priority = (r.get("priority") or p.priority).lower() if (r.get("priority") or "").lower() in ("high", "normal", "low") else p.priority
            p.flexible = _yes(r.get("flexible", "")) or p.flexible
            p.deadline = pdate(r.get("deadline")) or p.deadline
            p.tentative = _yes(r.get("tentative", "")) or p.tentative
            added += 1
    elif kind in ("allocations", "time_off"):
        for i, r in enumerate(rows, 2):
            person = by_name.get((r.get("person") or "").lower())
            s, e = pdate(r.get("start")), pdate(r.get("end")) or pdate(r.get("start"))
            if person is None or not s:
                notes.append(f"Row {i}: unknown person '{r.get('person')}' or missing start date; skipped.")
                continue
            if kind == "allocations":
                if not r.get("project"):
                    notes.append(f"Row {i}: no project; skipped.")
                    continue
                hpd = float(r.get("hours_per_day") or 0) or float(r.get("hours_per_week") or 0) / 5
                t.allocations.append(Allocation(next_id(t.allocations, "a"), person.id, project_for(r["project"]).id, s, max(s, e), round(hpd, 2),
                                                _yes(r.get("tentative", "")), r.get("note", "")))
            else:
                t.time_off.append(TimeOff(next_id(t.time_off, "o"), person.id, s, max(s, e), r.get("reason") or "Leave"))
            added += 1
    else:
        raise ValueError("kind must be people, projects, allocations or time_off")
    return added, notes


def export_csv(t: Team) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["person", "role", "project", "client", "start", "end", "hours_per_day", "tentative", "note"])
    people = {p.id: p for p in t.people}
    projects = {p.id: p for p in t.projects}
    for a in sorted(t.allocations, key=lambda a: (people[a.person].name if a.person in people else a.person, a.start)):
        p, pr = people.get(a.person), projects.get(a.project)
        w.writerow([p.name if p else a.person, p.role if p else "", pr.name if pr else a.project, pr.client if pr else "", a.start, a.end,
                    f"{a.hours_per_day:g}", "yes" if a.tentative else "", a.note])
    return buf.getvalue()


# ----------------------------------------------------------------------------- Float (read-only)


def float_team(people: List[dict], projects: List[dict], tasks: List[dict], timeoffs: List[dict], name: str = "Team (from Float)") -> Team:
    """Float API v3 shapes (/people, /projects, /tasks, /timeoffs) -> a Team."""
    t = team_from_dict({"name": name})
    pid_map: Dict[int, str] = {}
    for p in people:
        if p.get("active") in (0, False) or not p.get("name"):
            continue
        days = p.get("work_days_hours")
        weekly = 40.0
        if isinstance(days, list) and len(days) == 7:  # Float lists Sunday first
            weekly = sum(float(h or 0) for h in days[1:6])
        role = ((p.get("department") or {}).get("name") if isinstance(p.get("department"), dict) else "") or p.get("job_title") or "Unassigned"
        tags = [x.get("name", "") if isinstance(x, dict) else str(x) for x in p.get("tags") or []]
        person = Person(id=slug(p["name"]), name=p["name"], role=role, weekly_hours=weekly, skills=[x for x in tags if x], email=p.get("email") or "")
        t.people.append(person)
        pid_map[p.get("people_id")] = person.id
    prj_map: Dict[int, str] = {}
    for i, pr in enumerate(projects):
        if not pr.get("name"):
            continue
        tags = [x.get("name", "") if isinstance(x, dict) else str(x) for x in pr.get("tags") or []]
        proj = Project(id=slug(pr["name"]), name=pr["name"], client=pr.get("client_name") or "", color="#" + (pr.get("color") or PALETTE[i % len(PALETTE)].lstrip("#")),
                       priority="high" if "high" in [x.lower() for x in tags] else "low" if "low" in [x.lower() for x in tags] else "normal",
                       flexible="flexible" in [x.lower() for x in tags], deadline=pdate(pr.get("end_date")) if "deadline" in [x.lower() for x in tags] else None,
                       tentative=pr.get("tentative") in (1, True))
        t.projects.append(proj)
        prj_map[pr.get("project_id")] = proj.id
    for k in tasks:
        s, e = pdate(k.get("start_date")), pdate(k.get("end_date"))
        ids = k.get("people_ids") or ([k.get("people_id")] if k.get("people_id") else [])
        if not s or not e or k.get("project_id") not in prj_map:
            continue
        for pid in ids:
            if pid in pid_map:
                t.allocations.append(Allocation(next_id(t.allocations, "a"), pid_map[pid], prj_map[k["project_id"]], s, e, float(k.get("hours") or 0),
                                                k.get("status") == 1, k.get("notes") or ""))
    for o in timeoffs:
        s = pdate(o.get("start_date"))
        for pid in o.get("people_ids") or []:
            if s and pid in pid_map:
                t.time_off.append(TimeOff(next_id(t.time_off, "o"), pid_map[pid], s, pdate(o.get("end_date")) or s, o.get("timeoff_type_name") or "Leave"))
    return t


def fetch_float(token: str, contact: str, start: date, weeks: int) -> Tuple[list, list, list, list]:
    """GET requests only."""
    if not token:
        raise ValueError("Add FLOAT_API_TOKEN to the .env file (Float > Team settings > Integrations > API).")

    def get_all(path: str) -> list:
        out, page, pages = [], 1, 1
        sep = "&" if "?" in path else "?"
        while page <= pages and page <= 100:
            req = urllib.request.Request(f"{FLOAT_BASE}{path}{sep}per-page=200&page={page}",
                                         headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                                                  "User-Agent": f"Capacity Guardian (read-only) ({contact or 'no-reply@example.com'})"})
            for attempt in range(4):
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        pages = int(resp.headers.get("X-Pagination-Page-Count", "1") or 1)
                        out += json.loads(resp.read().decode("utf-8") or "[]")
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code == 429 and attempt < 3:
                        time.sleep(int(exc.headers.get("Retry-After", "5") or 5) + 1)
                        continue
                    raise
            page += 1
        return out

    q = urllib.parse.urlencode({"start_date": start.isoformat(), "end_date": (start + timedelta(weeks=weeks)).isoformat()})
    return get_all("/people"), get_all("/projects"), get_all(f"/tasks?{q}"), get_all(f"/timeoffs?{q}")
