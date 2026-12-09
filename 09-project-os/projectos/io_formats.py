"""Export files (board CSV, Jira CSV, Asana CSV, JSON) and imports (CSV into a board, Jira issues as a new board).

Exports are files for you to upload yourself. Project OS never writes to another system.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

from .boards import Store, check_value, is_done, slug

FORMATS = {"board_csv": "Board CSV (spreadsheet / work-OS import)", "jira_csv": "Jira CSV importer", "asana_csv": "Asana CSV importer",
           "json": "Full board JSON"}


def _person(store: Store, pid: str, field: str = "name") -> str:
    p = next((x for x in store.data["people"] if x["id"] == pid), None)
    return (p or {}).get(field) or (p or {}).get("name", "") if pid else ""


def _cell(store: Store, col: dict, v) -> str:
    if v is None:
        return ""
    if col["type"] == "person":
        return _person(store, v)
    return str(v)


def board_rows(store: Store, b: dict) -> List[List[str]]:
    rows = [["Name", "Group"] + [c["title"] for c in b["columns"]]]
    for g in b["groups"]:
        for it in [i for i in b["items"] if i["group"] == g["id"]]:
            rows.append([it["name"], g["title"]] + [_cell(store, c, it["values"].get(c["id"])) for c in b["columns"]])
    return rows


def jira_rows(store: Store, b: dict) -> List[List[str]]:
    sc, oc, dc = store.status_col(b), store.owner_col(b), store.due_col(b)
    rows = [["Summary", "Issue Type", "Status", "Assignee", "Due Date", "Labels", "Description"]]
    for it in b["items"]:
        st = it["values"].get(sc["id"], "") if sc else ""
        jst = "Done" if is_done(st) else ("In Progress" if st and st != (sc or {}).get("options", [""])[0] else "To Do")
        others = [f"{c['title']}: {_cell(store, c, it['values'].get(c['id']))}" for c in b["columns"]
                  if c not in (sc, oc, dc) and it["values"].get(c["id"]) not in (None, "")]
        group = store.group(b, it["group"])["title"]
        rows.append([it["name"], "Task", jst, _person(store, it["values"].get(oc["id"]) if oc else "", "email"),
                     (it["values"].get(dc["id"]) or "") if dc else "", slug(group).replace("_", "-"),
                     "\n".join([f"Board: {b['name']}", f"Group: {group}", f"Status: {st}"] + others)])
    return rows


def asana_rows(store: Store, b: dict) -> List[List[str]]:
    sc, oc, dc = store.status_col(b), store.owner_col(b), store.due_col(b)
    rows = [["Name", "Section/Column", "Assignee", "Due Date", "Notes"]]
    for it in b["items"]:
        notes = [f"{c['title']}: {_cell(store, c, it['values'].get(c['id']))}" for c in b["columns"]
                 if c not in (oc, dc) and it["values"].get(c["id"]) not in (None, "")]
        rows.append([it["name"], store.group(b, it["group"])["title"], _person(store, it["values"].get(oc["id"]) if oc else "", "email"),
                     (it["values"].get(dc["id"]) or "") if dc else "", "\n".join(notes)])
    return rows


def to_csv(rows: List[List[str]]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue()


def write_export(store: Store, b: dict, fmt: str, folder: Path, stamp: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{slug(b['name']).replace('_', '-')}-{stamp}"
    if fmt == "board_csv":
        path, blob = folder / f"{base}-board.csv", to_csv(board_rows(store, b))
    elif fmt == "jira_csv":
        path, blob = folder / f"{base}-jira-import.csv", to_csv(jira_rows(store, b))
    elif fmt == "asana_csv":
        path, blob = folder / f"{base}-asana-import.csv", to_csv(asana_rows(store, b))
    elif fmt == "json":
        people = {p["id"]: p for p in store.data["people"]}
        used = {it["values"].get(c["id"]) for it in b["items"] for c in b["columns"] if c["type"] == "person"}
        used.update(it.get("accountable") for it in b["items"] if isinstance(it.get("accountable"), str))
        for row in b.get("raci", []):
            if isinstance(row.get("A"), str):
                used.add(row["A"])
            for role in ("R", "C", "I"):
                used.update(row.get(role, []))
        path, blob = folder / f"{base}.json", json.dumps({"board": b, "people": [people[x] for x in used if x in people]}, ensure_ascii=False, indent=1)
    else:
        raise ValueError("format must be one of " + ", ".join(FORMATS))
    path.write_bytes(blob.encode("utf-8"))
    return path


def import_csv(store: Store, bid: str, text: str) -> Dict[str, int]:
    """Adds rows to a board. Name/Item/Summary/Title is the item name; Group/Section is the group (created if new);
    other columns match by title, and unknown ones become text columns."""
    b = store.board(bid)
    if b is None:
        raise ValueError(f"board {bid} does not exist")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if len(rows) < 2:
        raise ValueError("the CSV needs a header row and at least one item")
    header = [h.strip() for h in rows[0]]
    low = [h.lower() for h in header]
    name_i = next((low.index(k) for k in ("name", "item", "summary", "title", "task") if k in low), None)
    if name_i is None:
        raise ValueError("the CSV needs a Name (or Item, Summary, Title) column")
    group_i = next((low.index(k) for k in ("group", "section", "section/column", "stage", "phase") if k in low), None)
    counts = {"items": 0, "groups_added": 0, "columns_added": 0, "skipped": 0}
    people = {p["name"].lower(): p["id"] for p in store.data["people"]} | {(p.get("email") or "").lower(): p["id"] for p in store.data["people"]}
    with store.lock:
        for k, h in enumerate(header):
            if k in (name_i, group_i) or not h or store.col(b, h):
                continue
            cid = slug(h)
            while any(c["id"] == cid for c in b["columns"]):
                cid += "_2"
            b["columns"].append({"id": cid, "title": h, "type": "text"})
            counts["columns_added"] += 1
        for r in rows[1:]:
            if not any(x.strip() for x in r) or name_i >= len(r) or not r[name_i].strip():
                continue
            gname = r[group_i].strip() if group_i is not None and group_i < len(r) and r[group_i].strip() else b["groups"][0]["title"]
            if not store.group(b, gname):
                b["groups"].append({"id": f"g{len(b['groups']) + 1}", "title": gname[:80], "color": "#5e9cf5"})
                counts["groups_added"] += 1
            values = {}
            for k, h in enumerate(header):
                if k in (name_i, group_i) or k >= len(r) or not r[k].strip():
                    continue
                c = store.col(b, h)
                v = r[k].strip()
                if c and c["type"] == "person":
                    v = people.get(v.lower(), "")
                    if not v:
                        continue
                values[h] = v
            it, errs = store.add_item(bid, r[name_i], gname, values, run_rules=False, save=False)
            if it is None:  # keep the item, drop only the cells that do not fit their column
                ok_values = {h: v for h, v in values.items() if not check_value(store.col(b, h), v, store.people_ids())[1]}
                it, errs = store.add_item(bid, r[name_i], gname, ok_values, run_rules=False, save=False)
            counts["items" if it else "skipped"] += 1
        store.save()
    return counts


def jira_spec(records: List[dict], name: str, store: Store) -> Tuple[dict, Dict[str, int]]:
    """Jira issues (normalised by jira.py) -> a board spec, adding the people it mentions to the team."""
    added = 0
    for r in records:
        nm = (r.get("assignee") or "").strip()
        if nm and not any(p["name"].lower() == nm.lower() for p in store.data["people"]):
            pid = slug(nm)
            store.data["people"].append({"id": pid, "name": nm, "email": r.get("assignee_email", ""), "role": "Imported from Jira"})
            added += 1
    pid_of = {p["name"].lower(): p["id"] for p in store.data["people"]}
    status_of = {"backlog": "To do", "todo": "To do", "triage": "To do", "in_progress": "In progress", "in_review": "In review",
                 "done": "Done", "canceled": "Done"}
    group_of = {"To do": "To do", "In progress": "In progress", "In review": "In progress", "Done": "Done"}
    prio = {1: "Highest", 2: "High", 3: "Medium", 4: "Low", 0: "None"}
    items = []
    for r in records:
        st = status_of.get(r.get("status", "backlog"), "To do")
        v = {"Status": st, "Jira key": r.get("key", ""), "Priority": prio.get(r.get("priority", 0), "None")}
        if r.get("assignee") and pid_of.get(r["assignee"].lower()):
            v["Owner"] = pid_of[r["assignee"].lower()]
        if r.get("due"):
            v["Due date"] = r["due"]
        if isinstance(r.get("estimate"), (int, float)):
            v["Points"] = r["estimate"]
        items.append({"name": r.get("title") or r.get("key"), "group": group_of[st], "values": v})
    spec = {"name": name, "description": "Imported from Jira (read-only copy).",
            "columns": [{"title": "Owner", "type": "person"}, {"title": "Status", "type": "status", "options": ["To do", "In progress", "In review", "Stuck", "Done"]},
                        {"title": "Due date", "type": "date"}, {"title": "Priority", "type": "dropdown", "options": ["Highest", "High", "Medium", "Low", "None"]},
                        {"title": "Points", "type": "number"}, {"title": "Jira key", "type": "text"}],
            "groups": [{"title": "To do"}, {"title": "In progress"}, {"title": "Done"}],
            "automations": [{"when": {"type": "date_arrived", "column": "Due date"}, "then": {"type": "set_status", "column": "Status", "value": "Stuck"}}],
            "raci": [], "items": items}
    return spec, {"people_added": added, "items": len(items)}
