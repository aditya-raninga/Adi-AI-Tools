"""Getting plans in and out.

In:  CSV (templates/tasks_template.csv), JSON (the tool's own format), Microsoft Project XML (MSPDI, "Save As XML"
     in Project; Primavera P6 and most planners can also write it), and Jira (read-only: issues, estimates and
     "is blocked by" links become tasks and dependencies).
Out: CSV, JSON and Microsoft Project XML, so the plan opens in the tools your client uses.

Nothing here writes to Jira or any other system.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .cpm import LINK_TYPES, Link, Project, Task, compute, parse_date, project_from_dict

MAX_TASKS = 600
MSP_NS = "http://schemas.microsoft.com/project"
MSP_TYPE = {"FF": 0, "FS": 1, "SF": 2, "SS": 3}
MSP_TYPE_BACK = {v: k for k, v in MSP_TYPE.items()}
CSV_FIELDS = ["id", "name", "phase", "duration", "optimistic", "pessimistic", "predecessors", "owner", "milestone", "done_pct",
              "actual_start", "actual_finish", "target", "notes"]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "plan").lower()).strip("-")[:40] or "plan"


# ----------------------------------------------------------------------------- CSV


def parse_preds(text: str) -> List[Link]:
    """'T3, T4SS+2, T7FF-1' -> links. Lags are working days."""
    out = []
    for part in re.split(r"[;,\s]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.-]+?)(FS|SS|FF|SF)?([+-]\d+(?:\.\d+)?)?d?", part, flags=re.I)
        if not m:
            raise ValueError(f"Could not read the predecessor '{part}'. Use forms like T3, T4SS+2 or T7FF-1.")
        out.append(Link(m.group(1), (m.group(2) or "FS").upper(), float(m.group(3) or 0)))
    return out


def format_preds(links: List[Link]) -> str:
    parts = []
    for l in links:
        s = l.pred + ("" if l.type == "FS" and not l.lag else l.type)
        if l.lag:
            s += f"{l.lag:+g}"
        parts.append(s)
    return ", ".join(parts)


def _yes(v: str) -> bool:
    return str(v or "").strip().lower() in ("yes", "y", "true", "1", "x", "milestone")


def from_csv(text: str, name: str, start: Optional[date] = None) -> Project:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise ValueError("The CSV file has no rows.")
    norm = [{(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items()} for r in rows]
    if "id" not in norm[0] or "name" not in norm[0]:
        raise ValueError("The CSV needs at least the columns id and name (see templates/tasks_template.csv).")
    tasks = []
    for r in norm[:MAX_TASKS]:
        if not r.get("id"):
            continue
        ms = _yes(r.get("milestone", "")) or r.get("duration") in ("0", "0.0")
        tasks.append({"id": r["id"], "name": r.get("name") or r["id"], "phase": r.get("phase", ""), "duration": 0 if ms else (r.get("duration") or 1),
                      "optimistic": r.get("optimistic") or None, "pessimistic": r.get("pessimistic") or None,
                      "preds": [l.to_dict() for l in parse_preds(r.get("predecessors", ""))], "owner": r.get("owner", ""), "milestone": ms,
                      "done_pct": r.get("done_pct") or 0, "actual_start": r.get("actual_start") or None,
                      "actual_finish": r.get("actual_finish") or None, "target": r.get("target") or None, "notes": r.get("notes", "")})
    first = min((parse_date(t["actual_start"]) for t in tasks if parse_date(t["actual_start"])), default=None)
    return project_from_dict({"id": slug(name), "name": name, "start": (start or first or date.today()).isoformat(),
                              "status_date": date.today().isoformat(), "tasks": tasks, "source": "CSV import"})


def to_csv(p: Project) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_FIELDS + ["start", "finish", "total_float", "critical"])
    s = compute(p)
    for t in p.tasks:
        r = s.rows[t.id]
        w.writerow([t.id, t.name, t.phase, f"{t.duration:g}", f"{t.low:g}", f"{t.high:g}", format_preds(t.preds), t.owner,
                    "yes" if t.milestone else "", f"{t.done_pct:g}", t.actual_start or "", t.actual_finish or "", t.target or "", t.notes,
                    r.start.isoformat(), r.finish.isoformat(), f"{r.tf:g}", "yes" if r.critical else ""])
    return buf.getvalue()


# ----------------------------------------------------------------------------- JSON


def from_json(text: str, name: str = "") -> Project:
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ValueError("The JSON file needs a top-level object with a 'tasks' list (see templates/plan_template.json).")
    if name and not data.get("name"):
        data["name"] = name
    data.setdefault("id", slug(data.get("name") or name))
    data["tasks"] = data["tasks"][:MAX_TASKS]
    return project_from_dict(data)


# ----------------------------------------------------------------------------- Microsoft Project XML (MSPDI)


def _msp_duration_days(text: str) -> float:
    """PT40H0M0S -> 5 working days (8-hour days)."""
    m = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?T?(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?", (text or "").strip())
    if not m:
        return 0.0
    d, h, mi, s = (float(x or 0) for x in m.groups())
    return round(d + (h + mi / 60 + s / 3600) / 8, 2)


def from_msp_xml(text: str, name: str = "") -> Project:
    # Plain ElementTree with external entities disabled by default in the stdlib parser; refuse DTDs outright.
    if re.search(r"<!DOCTYPE|<!ENTITY", text[:5000], flags=re.I):
        raise ValueError("The XML file declares a DTD or entities, which is not allowed.")
    root = ET.fromstring(text)
    ns = {"m": MSP_NS} if root.tag.startswith("{") else {}
    q = (lambda tag: f"m:{tag}") if ns else (lambda tag: tag)

    def val(el, tag, default=""):
        x = el.find(q(tag), ns)
        return x.text.strip() if x is not None and x.text else default

    title = name or val(root, "Title") or val(root, "Name") or "Imported plan"
    start = parse_date(val(root, "StartDate")) or date.today()
    status = parse_date(val(root, "StatusDate")) or None
    tasks, uid_to_id, phase = [], {}, ""
    raw = root.find(q("Tasks"), ns)
    items = list(raw.findall(q("Task"), ns)) if raw is not None else []
    for el in items:
        if val(el, "UID") == "0" or val(el, "IsNull") == "1":
            continue
        uid = val(el, "UID")
        tid = val(el, "WBS") or val(el, "ID") or uid
        tid = "T" + tid if re.fullmatch(r"[\d.]+", tid) else tid
        if val(el, "Summary") == "1":
            phase = val(el, "Name")
            continue
        uid_to_id[uid] = tid
        tasks.append((el, tid, phase))
    out = []
    for el, tid, ph in tasks[:MAX_TASKS]:
        links = []
        for pl in el.findall(q("PredecessorLink"), ns):
            pid = uid_to_id.get(val(pl, "PredecessorUID"))
            if not pid:
                continue
            typ = MSP_TYPE_BACK.get(int(val(pl, "Type", "1") or 1), "FS")
            lag = round(float(val(pl, "LinkLag", "0") or 0) / 4800, 2)  # tenths of a minute, 8-hour days
            links.append({"pred": pid, "type": typ, "lag": lag})
        ms = val(el, "Milestone") == "1"
        dur = _msp_duration_days(val(el, "Duration"))
        pct = float(val(el, "PercentComplete", "0") or 0)
        out.append({"id": tid, "name": val(el, "Name") or tid, "phase": ph, "duration": 0 if ms else max(dur, 0.0), "milestone": ms,
                    "preds": links, "done_pct": pct, "actual_start": val(el, "ActualStart")[:10] or None,
                    "actual_finish": val(el, "ActualFinish")[:10] or None, "notes": val(el, "Notes")[:500],
                    "target": val(el, "Deadline")[:10] or None})
    if not out:
        raise ValueError("No tasks were found in the XML file.")
    return project_from_dict({"id": slug(title), "name": title, "start": start.isoformat(), "status_date": status.isoformat() if status else None,
                              "tasks": out, "source": "Microsoft Project XML"})


def to_msp_xml(p: Project) -> str:
    s = compute(p)
    ET.register_namespace("", MSP_NS)
    root = ET.Element(f"{{{MSP_NS}}}Project")

    def sub(parent, tag, text=None):
        el = ET.SubElement(parent, f"{{{MSP_NS}}}{tag}")
        if text is not None:
            el.text = str(text)
        return el

    sub(root, "Name", p.name)
    sub(root, "Title", p.name)
    sub(root, "StartDate", f"{p.start.isoformat()}T08:00:00")
    if p.status_date:
        sub(root, "StatusDate", f"{p.status_date.isoformat()}T17:00:00")
    sub(root, "MinutesPerDay", 480)
    sub(root, "MinutesPerWeek", 2400)
    tasks_el = sub(root, "Tasks")
    uid = {t.id: i + 1 for i, t in enumerate(p.tasks)}
    phases: Dict[str, int] = {}
    next_uid = len(p.tasks) + 1
    row = 0
    for ph in dict.fromkeys(t.phase for t in p.tasks if t.phase):
        phases[ph] = next_uid
        next_uid += 1
    done_phases = set()
    for t in p.tasks:
        if t.phase and t.phase not in done_phases:
            done_phases.add(t.phase)
            row += 1
            el = sub(tasks_el, "Task")
            sub(el, "UID", phases[t.phase])
            sub(el, "ID", row)
            sub(el, "Name", t.phase)
            sub(el, "OutlineLevel", 1)
            sub(el, "Summary", 1)
        row += 1
        r = s.rows[t.id]
        el = sub(tasks_el, "Task")
        sub(el, "UID", uid[t.id])
        sub(el, "ID", row)
        sub(el, "Name", t.name)
        sub(el, "WBS", t.id)
        sub(el, "OutlineLevel", 2 if t.phase else 1)
        sub(el, "Start", f"{r.start.isoformat()}T08:00:00")
        sub(el, "Finish", f"{r.finish.isoformat()}T17:00:00")
        sub(el, "Duration", f"PT{int(round(t.duration * 8))}H0M0S")
        sub(el, "Milestone", 1 if t.milestone else 0)
        sub(el, "PercentComplete", int(t.done_pct))
        if t.target:
            sub(el, "Deadline", f"{t.target.isoformat()}T17:00:00")
        if t.notes:
            sub(el, "Notes", t.notes)
        for l in t.preds:
            pl = sub(el, "PredecessorLink")
            sub(pl, "PredecessorUID", uid[l.pred])
            sub(pl, "Type", MSP_TYPE[l.type])
            sub(pl, "LinkLag", int(round(l.lag * 4800)))
            sub(pl, "LagFormat", 7)
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(root, encoding="unicode")


# ----------------------------------------------------------------------------- Jira (read-only)


def _adf_text(node) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        return " ".join(_adf_text(c) for c in node.get("content", []) or [])
    if isinstance(node, list):
        return " ".join(_adf_text(c) for c in node)
    return ""


def jira_project(issues: List[dict], key: str, name: str, today: date, points_per_day: float = 1.0) -> Project:
    """Jira issues -> a plan. Epics become phases, each other issue a task. Duration comes from the original
    estimate (8-hour days), else story points / points_per_day, else 3 days. 'is blocked by' links become
    finish-to-start dependencies. Done issues keep their dates. Comments become notes (third-party text)."""
    epics = {i.get("key"): (i.get("fields") or {}).get("summary", "") for i in issues
             if ((i.get("fields") or {}).get("issuetype") or {}).get("name", "").lower() == "epic"}
    tasks: List[dict] = []
    keys = {i.get("key") for i in issues}
    created_min: Optional[date] = None
    for i in issues:
        f = i.get("fields") or {}
        if (f.get("issuetype") or {}).get("name", "").lower() == "epic":
            continue
        est = f.get("timeoriginalestimate")
        pts = f.get("customfield_10016")
        if est:
            dur = round(float(est) / 28800, 1)
        elif pts:
            dur = round(float(pts) / max(0.1, points_per_day), 1)
        else:
            dur = 3.0
        status = f.get("status") or {}
        cat = (status.get("statusCategory") or {}).get("key", "")
        preds = []
        for link in f.get("issuelinks") or []:
            lt = (link.get("type") or {}).get("inward", "")
            other = (link.get("inwardIssue") or {}).get("key")
            if other and "blocked by" in lt.lower() and other in keys and other not in epics:
                preds.append({"pred": other, "type": "FS", "lag": 0})
        created = parse_date(f.get("created"))
        if created and (created_min is None or created < created_min):
            created_min = created
        started = parse_date(f.get("statuscategorychangedate")) if cat in ("indeterminate", "done") else None
        finished = parse_date(f.get("resolutiondate")) if cat == "done" else None
        parent = (f.get("parent") or {}).get("key") or f.get("customfield_10014")
        comments = [_adf_text(c.get("body"))[:300] for c in ((f.get("comment") or {}).get("comments") or [])][-2:]
        is_ms = "milestone" in [x.lower() for x in f.get("labels") or []]
        tasks.append({"id": i.get("key"), "name": f.get("summary", i.get("key")), "phase": epics.get(parent, ""), "duration": 0 if is_ms else dur,
                      "milestone": is_ms, "preds": preds, "owner": (f.get("assignee") or {}).get("displayName", ""),
                      "done_pct": 100 if cat == "done" else (50 if cat == "indeterminate" else 0),
                      "actual_start": started.isoformat() if started else None,
                      "actual_finish": finished.isoformat() if finished else None,
                      "target": f.get("duedate") if is_ms else None, "notes": " | ".join(c for c in comments if c.strip())})
    if not tasks:
        raise ValueError(f"No issues were found in Jira project {key}.")
    start = created_min or today
    return project_from_dict({"id": slug(f"jira-{key}"), "name": name or f"{key} (from Jira)", "start": start.isoformat(),
                              "status_date": today.isoformat(), "tasks": tasks[:MAX_TASKS], "source": f"Jira {key} (read-only)"})


def fetch_jira(site: str, email: str, token: str, key: str) -> List[dict]:
    """Reads the project's issues. GET/search only: nothing is created, changed or deleted."""
    if not (site and email and token and key):
        raise ValueError("Jira needs site, email and project in settings.ini ([connector:jira]) and JIRA_API_TOKEN in .env.")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,19}", key):
        raise ValueError("The Jira project key should look like KES or WEB.")
    auth = {"Authorization": "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode(), "Accept": "application/json",
            "User-Agent": "Schedule AI (read-only)"}
    fields = "summary,status,issuetype,created,resolutiondate,statuscategorychangedate,assignee,labels,comment,duedate,parent,issuelinks,timeoriginalestimate,customfield_10016,customfield_10014"
    issues: List[dict] = []
    page = None
    while len(issues) < MAX_TASKS:
        params = {"jql": f'project = "{key}" ORDER BY created ASC', "maxResults": 100, "fields": fields}
        if page:
            params["nextPageToken"] = page
        req = urllib.request.Request(f"https://{site}/rest/api/3/search/jql?" + urllib.parse.urlencode(params), headers=auth)
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
        issues += data.get("issues", [])
        page = data.get("nextPageToken")
        if not page or data.get("isLast"):
            break
    return issues


def import_file(filename: str, content: str, today: date) -> Project:
    name = re.sub(r"\.(csv|json|xml)$", "", filename or "Imported plan", flags=re.I).replace("_", " ").strip() or "Imported plan"
    low = (filename or "").lower()
    head = content.lstrip()[:200]
    if low.endswith(".xml") or head.startswith("<"):
        return from_msp_xml(content, "")
    if low.endswith(".json") or head.startswith("{"):
        return from_json(content, name)
    return from_csv(content, name)
