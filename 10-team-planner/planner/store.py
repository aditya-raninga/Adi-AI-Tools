"""The local workspace: people (with working hours), tasks and calendar events, in one JSON file.

Every task change is validated. Nothing here talks to another system.
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import PRIORITIES

TASK_FIELDS = ("title", "assignee", "project", "priority", "estimate_min", "done_min", "deadline", "earliest", "status", "depends_on", "notes")
DEFAULT_SETTINGS = {"work_start": "09:00", "work_end": "17:30", "lunch_start": "12:30", "lunch_end": "13:15", "min_block": 30,
                    "max_block": 120, "horizon_days": 14, "buffer_min": 0}


def empty_workspace(name: str = "My team") -> dict:
    return {"workspace": {"name": name, "you": "", "timezone": ""}, "settings": dict(DEFAULT_SETTINGS), "people": [], "projects": [],
            "tasks": [], "events": [], "next_task": 1}


def parse_day(v: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def parse_dt(v: Any) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v)[:16])
    except ValueError:
        return None


class Store:
    def __init__(self, data: dict, path: Optional[Path] = None, now: Optional[Callable[[], datetime]] = None):
        self.data = data
        self.path = path
        self.lock = threading.RLock()
        self._now = now or (lambda: datetime.now().replace(second=0, microsecond=0))
        for k, v in empty_workspace().items():
            self.data.setdefault(k, copy.deepcopy(v))
        for k, v in DEFAULT_SETTINGS.items():
            self.data["settings"].setdefault(k, v)

    @classmethod
    def open(cls, path: Path, now=None, name: str = "My team") -> "Store":
        if path.is_file():
            return cls(json.loads(path.read_text(encoding="utf-8")), path, now)
        st = cls(empty_workspace(name), path, now)
        st.save()
        return st

    def save(self) -> None:
        if not self.path:
            return
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".ws-", suffix=".json")
            with os.fdopen(fd, "wb") as f:
                f.write(json.dumps(self.data, ensure_ascii=False, indent=1).encode("utf-8"))
            os.replace(tmp, str(self.path))

    def now(self) -> datetime:
        return self._now()

    @property
    def tasks(self) -> List[dict]:
        return self.data["tasks"]

    def task(self, tid: str) -> Optional[dict]:
        t = (tid or "").strip().upper()
        return next((x for x in self.tasks if x["id"].upper() == t), None)

    def person(self, ref: str) -> Optional[dict]:
        r = (ref or "").strip().lower()
        if not r:
            return None
        for p in self.data["people"]:
            if r in (p["id"].lower(), p["name"].lower(), (p.get("email") or "").lower()):
                return p
        hits = [p for p in self.data["people"] if p["name"].lower().split()[0] == r]
        return hits[0] if len(hits) == 1 else None

    def project(self, ref: str) -> Optional[dict]:
        r = (ref or "").strip().lower()
        if not r:
            return None
        for p in self.data["projects"]:
            if r in (p["id"].lower(), p["name"].lower()) or r == p["name"].lower().split()[0]:
                return p
        return None

    def clean(self, fields: Dict[str, Any], existing: Optional[dict] = None) -> Tuple[Dict[str, Any], List[str]]:
        out: Dict[str, Any] = {}
        errs: List[str] = []
        for k, v in fields.items():
            if k not in TASK_FIELDS:
                errs.append(f"unknown field '{k}'")
            elif k == "title":
                v = re.sub(r"\s+", " ", str(v or "")).strip()
                if not v:
                    errs.append("a task needs a title")
                else:
                    out[k] = v[:200]
            elif k == "assignee":
                p = self.person(str(v or ""))
                if p is None:
                    errs.append(f"nobody called '{v}' is on the team")
                else:
                    out[k] = p["id"]
            elif k == "project":
                if v in (None, ""):
                    out[k] = None
                else:
                    p = self.project(str(v))
                    if p is None:
                        errs.append(f"no project matches '{v}'")
                    else:
                        out[k] = p["id"]
            elif k == "priority":
                try:
                    p = int(v) if not isinstance(v, str) or v.strip().isdigit() else {n.lower(): i for i, n in PRIORITIES.items()}.get(v.strip().lower(), -1)
                except (TypeError, ValueError):
                    p = -1
                if p not in PRIORITIES:
                    errs.append(f"priority '{v}' must be 1 (ASAP) to 4 (Low)")
                else:
                    out[k] = p
            elif k in ("estimate_min", "done_min"):
                try:
                    m = int(round(float(v)))
                except (TypeError, ValueError, OverflowError):
                    errs.append(f"{k} '{v}' is not a number of minutes")
                    continue
                if not 0 <= m <= 80 * 60 or (k == "estimate_min" and m < 15):
                    errs.append(f"{k} {m} must be between 15 minutes and 80 hours")
                else:
                    out[k] = m
            elif k in ("deadline", "earliest"):
                if v in (None, ""):
                    out[k] = None
                elif parse_day(v) is None:
                    errs.append(f"{k} '{v}' must be a date (YYYY-MM-DD)")
                else:
                    out[k] = parse_day(v).isoformat()
            elif k == "status":
                if v not in ("open", "done"):
                    errs.append("status must be open or done")
                else:
                    out[k] = v
            elif k == "depends_on":
                ids = [str(x).upper() for x in (v or [])]
                bad = [x for x in ids if self.task(x) is None or (existing and x == existing["id"])]
                if bad:
                    errs.append(f"depends on unknown task(s) {', '.join(bad)}")
                else:
                    out[k] = ids
            elif k == "notes":
                out[k] = str(v or "")[:4000]
        return out, errs

    def add_task(self, fields: Dict[str, Any], save: bool = True) -> Tuple[Optional[dict], List[str]]:
        clean, errs = self.clean(fields)
        for need in ("title", "assignee", "estimate_min"):
            if need not in clean and not any(need in e or (need == "assignee" and "team" in e) for e in errs):
                errs.append(f"a new task needs {need.replace('_min', '')}")
        if errs:
            return None, errs
        with self.lock:
            t = {"id": f"T-{self.data['next_task']}", "title": clean["title"], "assignee": clean["assignee"], "project": clean.get("project"),
                 "priority": clean.get("priority", 3), "estimate_min": clean["estimate_min"], "done_min": clean.get("done_min", 0),
                 "deadline": clean.get("deadline"), "earliest": clean.get("earliest"), "status": "open", "depends_on": clean.get("depends_on", []),
                 "notes": clean.get("notes", ""), "created": self.now().isoformat(timespec="minutes")}
            self.data["next_task"] += 1
            self.tasks.append(t)
            if save:
                self.save()
        return t, []

    def update_task(self, tid: str, fields: Dict[str, Any], save: bool = True) -> Tuple[Optional[dict], List[str]]:
        t = self.task(tid)
        if t is None:
            return None, [f"task {tid} does not exist"]
        clean, errs = self.clean(fields, t)
        if errs:
            return None, errs
        with self.lock:
            t.update(clean)
            if t["done_min"] >= t["estimate_min"] and "estimate_min" not in clean and "done_min" in clean:
                t["estimate_min"] = t["done_min"] + 30  # logged more than estimated but not marked done: assume 30 more minutes
            if save:
                self.save()
        return t, []

    def add_event(self, person: str, title: str, start: str, end: str, source: str = "manual", busy: bool = True, save: bool = True,
                  ext: str = "") -> Tuple[Optional[dict], List[str]]:
        p = self.person(person)
        s, e = parse_dt(start), parse_dt(end)
        if p is None:
            return None, [f"nobody called '{person}' is on the team"]
        if s is None or e is None or e <= s:
            return None, ["an event needs a start and a later end (YYYY-MM-DDTHH:MM)"]
        with self.lock:
            if ext and any(x.get("ext") == ext and x["person"] == p["id"] for x in self.data["events"]):
                return None, ["already imported"]
            used = {x["id"] for x in self.data["events"]}
            event_n = 1
            while f"E-{event_n}" in used:
                event_n += 1
            ev = {"id": f"E-{event_n}", "person": p["id"], "title": (title or "Busy")[:200], "start": s.isoformat(timespec="minutes"),
                  "end": e.isoformat(timespec="minutes"), "source": source, "busy": busy, "ext": ext}
            self.data["events"].append(ev)
            if save:
                self.save()
        return ev, []
