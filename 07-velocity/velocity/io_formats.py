"""Import (Jira export JSON, Jira or Velocity CSV) into the local workspace, and export files for Jira's CSV importer.

Exports are files for you to upload yourself. Velocity never writes to Jira.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

from .config import PRIORITIES, STATUS_LABEL
from .store import Store, parse_day

JIRA_STATUS = {"triage": "To Do", "backlog": "Backlog", "todo": "To Do", "in_progress": "In Progress", "in_review": "In Review",
               "done": "Done", "canceled": "Won't Do"}
JIRA_TYPE = {"feature": "Story", "bug": "Bug", "chore": "Task", "improvement": "Improvement"}
JIRA_PRIORITY = {0: "", 1: "Highest", 2: "High", 3: "Medium", 4: "Low"}
TEMPLATE_COLUMNS = ["Title", "Description", "Type", "Status", "Priority", "Assignee", "Labels", "Project", "Cycle", "Estimate", "Due"]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "item"


def _ensure_person(store: Store, name: str, email: str = "") -> str:
    if not name and not email:
        return ""
    p = store.person(email) if email else None
    p = p or store.person(name)
    if p:
        return p["id"]
    pid = _slug(name or email.split("@")[0])
    base, n = pid, 2
    while any(x["id"] == pid for x in store.data["people"]):
        pid, n = f"{base}-{n}", n + 1
    store.data["people"].append({"id": pid, "name": name or email, "email": email, "role": "Imported"})
    return pid


def _ensure_project(store: Store, name: str, key: str = "") -> str:
    if not name:
        return ""
    for p in store.data["projects"]:
        if p["name"].lower() == name.lower() or (key and p.get("jira_key") == key):
            return p["id"]
    pid = _slug(name)
    store.data["projects"].append({"id": pid, "name": name, "client": "", "lead": None, "target": None, "jira_key": key,
                                   "description": "Imported from Jira."})
    return pid


def _ensure_cycle(store: Store, name: str, start: str, end: str) -> str:
    if not name:
        return ""
    for c in store.data["cycles"]:
        if c["name"].lower() == name.lower():
            return c["id"]
    if not (parse_day(start) and parse_day(end)):
        return ""
    cid = "c-" + _slug(name)
    store.data["cycles"].append({"id": cid, "name": name, "number": None, "start": start, "end": end})
    return cid


def import_records(store: Store, records: List[dict], source: str = "import") -> Dict[str, int]:
    """Adds (or refreshes, matched by external key) issues from normalised records. Returns counts."""
    counts = {"created": 0, "updated": 0, "people_added": 0, "projects_added": 0, "cycles_added": 0, "links": 0, "skipped": 0}
    before = {k: len(store.data[k]) for k in ("people", "projects", "cycles")}
    key_to_id: Dict[str, str] = {}
    with store.lock:
        for r in records:
            fields = {"title": r.get("title") or r.get("key") or "", "description": r.get("description") or "", "status": r.get("status") or "backlog",
                      "priority": r.get("priority") or 0, "type": r.get("type") or "feature", "labels": r.get("labels") or [],
                      "estimate": r.get("estimate"), "due": r.get("due") or None}
            pid = _ensure_person(store, r.get("assignee", ""), r.get("assignee_email", ""))
            if pid:
                fields["assignee"] = pid
            prj = _ensure_project(store, r.get("project", ""), r.get("project_key", ""))
            if prj:
                fields["project"] = prj
            cyc = _ensure_cycle(store, r.get("sprint", ""), r.get("sprint_start", ""), r.get("sprint_end", ""))
            if cyc:
                fields["cycle"] = cyc
            existing = store.issue(r["key"]) if r.get("key") else None
            if existing is not None and existing.get("external_key"):
                upd = {k: v for k, v in fields.items() if k not in ("description",) or v}
                issue, errs = store.update(existing["id"], upd, who=source, save=False)
                counts["updated" if issue else "skipped"] += 1
            else:
                issue, errs = store.create(fields, who=source, source="import", save=False)
                if issue is None:
                    counts["skipped"] += 1
                    continue
                if r.get("status") and issue["status"] != r["status"]:
                    issue["status"] = r["status"]
                counts["created"] += 1
                if r.get("key"):
                    issue["external_key"] = r["key"]
                    issue["external_url"] = r.get("url", "")
                if r.get("created"):
                    issue["created"] = str(r["created"])[:19]
                if r.get("status") in ("done", "canceled"):
                    issue["completed"] = str(r.get("updated") or issue["created"])[:19]
            if issue is not None and r.get("key"):
                key_to_id[r["key"]] = issue["id"]
        for r in records:
            for ln in r.get("links") or []:
                a, b = key_to_id.get(r.get("key", "")), key_to_id.get(ln.get("key", ""))
                if a and b and not store.link(a, ln["type"], b, who=source, save=False):
                    counts["links"] += 1
        store.save()
    counts["people_added"] = len(store.data["people"]) - before["people"]
    counts["projects_added"] = len(store.data["projects"]) - before["projects"]
    counts["cycles_added"] = len(store.data["cycles"]) - before["cycles"]
    return counts


def _col(row: Dict[str, str], *names: str) -> str:
    low = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        v = low.get(n.lower())
        if v:
            return v.strip()
    return ""


def records_from_csv(text: str) -> List[dict]:
    """Velocity's template or a Jira CSV export (repeated Labels / Sprint columns are merged)."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    rows = list(reader)
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    out = []
    for raw in rows[1:]:
        if not any(c.strip() for c in raw):
            continue
        row: Dict[str, str] = {}
        labels: List[str] = []
        for h, v in zip(header, raw):
            if h.lower() in ("labels", "label") and v.strip():
                labels += [x.strip().lower() for x in re.split(r"[,;]", v) if x.strip()]
            elif h and h not in row:
                row[h] = v
        status_raw = _col(row, "Status").lower().replace(" ", "_")
        status = {"to_do": "todo", "selected_for_development": "todo", "won't_do": "canceled", "in_review": "in_review",
                  "in_progress": "in_progress"}.get(status_raw, status_raw)
        if status not in STATUS_LABEL:
            status = "backlog"
        pr = _col(row, "Priority").lower()
        prio = {n.lower(): i for i, n in PRIORITIES.items()}.get(pr, {"highest": 1, "lowest": 4, "blocker": 1}.get(pr, 0))
        est = _col(row, "Estimate", "Story Points", "Custom field (Story Points)", "Custom field (Story point estimate)")
        try:
            estimate = float(est) if est else None
        except ValueError:
            estimate = None
        typ = _col(row, "Type", "Issue Type").lower()
        out.append({"key": _col(row, "Issue key", "Key"), "title": _col(row, "Title", "Summary"), "description": _col(row, "Description"),
                    "status": status, "priority": prio,
                    "type": {"story": "feature", "task": "chore", "sub-task": "chore", "epic": "feature"}.get(typ, typ if typ in JIRA_TYPE else "feature"),
                    "assignee": _col(row, "Assignee"), "labels": labels, "project": _col(row, "Project", "Project name", "Component/s"),
                    "sprint": _col(row, "Cycle", "Sprint"), "estimate": estimate, "due": (parse_day(_col(row, "Due", "Due date", "Due Date")) or "") and
                    parse_day(_col(row, "Due", "Due date", "Due Date")).isoformat()})
    return [r for r in out if r["title"]]


def jira_csv(store: Store, issues: List[dict]) -> str:
    """CSV laid out for Jira's CSV importer (External System Import > CSV). Repeated Labels columns; links by Issue ID."""
    max_labels = max([len(i.get("labels") or []) for i in issues] + [1])
    header = (["Issue ID", "Summary", "Issue Type", "Status", "Priority", "Assignee", "Reporter"] + ["Labels"] * max_labels
              + ["Description", "Due Date", "Story Points", "Sprint", "Component/s", "Created", "Blocks", "Duplicates", "Relates"])
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for i in issues:
        person = store.person(i["assignee"]) if i.get("assignee") else None
        creator = store.person(i.get("creator") or "") if i.get("creator") else None
        labels = list(i.get("labels") or []) + [""] * (max_labels - len(i.get("labels") or []))
        cyc = store.cycle(i["cycle"]) if i.get("cycle") else None
        prj = store.project(i["project"]) if i.get("project") else None
        rel = lambda kind: ",".join(r["id"] for r in i["relations"] if r["type"] == kind)  # noqa: E731
        w.writerow([i["id"], i["title"], JIRA_TYPE.get(i["type"], "Task"), JIRA_STATUS.get(i["status"], "To Do"), JIRA_PRIORITY.get(i["priority"], ""),
                    (person or {}).get("email") or (person or {}).get("name", ""), (creator or {}).get("email", "")] + labels
                   + [i.get("description", ""), i.get("due") or "", "" if i.get("estimate") is None else i["estimate"], (cyc or {}).get("name", ""),
                      (prj or {}).get("name", ""), (i.get("created") or "")[:10], rel("blocks"), rel("duplicates"), rel("relates")])
    return buf.getvalue()


def template_csv(store: Store, issues: List[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(TEMPLATE_COLUMNS)
    for i in issues:
        person = store.person(i["assignee"]) if i.get("assignee") else None
        cyc = store.cycle(i["cycle"]) if i.get("cycle") else None
        prj = store.project(i["project"]) if i.get("project") else None
        w.writerow([i["title"], i.get("description", ""), i["type"], STATUS_LABEL[i["status"]], PRIORITIES[i["priority"]], (person or {}).get("name", ""),
                    ",".join(i.get("labels") or []), (prj or {}).get("name", ""), (cyc or {}).get("name", ""),
                    "" if i.get("estimate") is None else i["estimate"], i.get("due") or ""])
    return buf.getvalue()


def write_export(store: Store, fmt: str, folder: Path, stamp: str, issues: List[dict]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if fmt == "jira_csv":
        path, blob = folder / f"velocity-jira-import-{stamp}.csv", jira_csv(store, issues).encode("utf-8")
    elif fmt == "csv":
        path, blob = folder / f"velocity-issues-{stamp}.csv", template_csv(store, issues).encode("utf-8")
    elif fmt == "json":
        data = dict(store.data)
        data["issues"] = issues
        path, blob = folder / f"velocity-workspace-{stamp}.json", json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    else:
        raise ValueError("format must be jira_csv, csv or json")
    path.write_bytes(blob)
    return path


def import_file(store: Store, name: str, text: str) -> Tuple[Dict[str, int], str]:
    """Picks the reader from the file name / content. Returns (counts, kind)."""
    from . import jira

    stripped = text.lstrip("﻿").lstrip()
    if name.lower().endswith(".json") or stripped.startswith(("{", "[")):
        data = json.loads(stripped)
        if isinstance(data, dict) and "workspace" in data and "issues" in data:
            recs = [{"key": i.get("id"), "title": i.get("title"), "description": i.get("description", ""), "status": i.get("status"),
                     "priority": i.get("priority", 0), "type": i.get("type", "feature"), "labels": i.get("labels", []),
                     "estimate": i.get("estimate"), "due": i.get("due")} for i in data["issues"]]
            return import_records(store, recs, "import"), "velocity-json"
        recs, _ = jira.from_export(stripped)
        return import_records(store, recs, "jira-import"), "jira-json"
    return import_records(store, records_from_csv(text), "csv-import"), "csv"
