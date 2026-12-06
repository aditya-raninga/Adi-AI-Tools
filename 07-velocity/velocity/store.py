"""The local workspace: issues, projects, cycles and people in one JSON file. Every change is validated and logged.

Nothing here talks to another system. The file is written atomically (temp file + rename).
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

from .config import OPEN_STATUSES, PRIORITIES, RELATIONS, STATUSES, TYPES

FIELDS = ("title", "description", "status", "priority", "type", "assignee", "labels", "project", "cycle", "estimate", "due")
INVERSE = {"blocks": "blocked_by", "duplicates": "duplicated_by", "relates": "relates"}
MAX_TITLE = 200
MAX_DESC = 20000


def empty_workspace(name: str = "My workspace", prefix: str = "VEL") -> dict:
    return {"workspace": {"name": name, "prefix": prefix, "next_number": 1}, "people": [], "projects": [], "cycles": [],
            "labels": ["bug", "feature", "client-request", "design", "backend", "frontend", "infra", "content"], "issues": []}


def parse_day(value: Any) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


class Store:
    def __init__(self, data: dict, path: Optional[Path] = None, now: Optional[Callable[[], datetime]] = None):
        self.data = data
        self.path = path
        self.lock = threading.RLock()
        self._now = now or (lambda: datetime.now().astimezone())
        for key, val in empty_workspace().items():
            self.data.setdefault(key, copy.deepcopy(val))

    # ----------------------------------------------------------------------------- persistence

    @classmethod
    def open(cls, path: Path, now=None, name: str = "My workspace", prefix: str = "VEL") -> "Store":
        if path.is_file():
            return cls(json.loads(path.read_text(encoding="utf-8")), path, now)
        st = cls(empty_workspace(name, prefix), path, now)
        st.save()
        return st

    def save(self) -> None:
        if not self.path:
            return
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            blob = json.dumps(self.data, ensure_ascii=False, indent=1).encode("utf-8")
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".ws-", suffix=".json")
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
            os.replace(tmp, str(self.path))

    def now_iso(self) -> str:
        return self._now().replace(microsecond=0).isoformat()

    # ----------------------------------------------------------------------------- lookups

    @property
    def issues(self) -> List[dict]:
        return self.data["issues"]

    def issue(self, issue_id: str) -> Optional[dict]:
        key = (issue_id or "").strip().upper()
        return next((i for i in self.issues if i["id"].upper() == key or (i.get("external_key") or "").upper() == key), None)

    def person(self, ref: str) -> Optional[dict]:
        """By id, full name, first name or email (case-insensitive)."""
        r = (ref or "").strip().lower().lstrip("@")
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
            if r in (p["id"].lower(), p["name"].lower()):
                return p
        hits = [p for p in self.data["projects"] if r in p["name"].lower() or r in (p.get("client") or "").lower()]
        return hits[0] if len(hits) == 1 else None

    def cycle(self, ref: str, today: Optional[date] = None) -> Optional[dict]:
        r = (ref or "").strip().lower()
        if not r:
            return None
        if r in ("current", "active", "this cycle", "current cycle"):
            return self.active_cycle(today)
        if r in ("next", "next cycle", "upcoming"):
            t = today or self._now().date()
            later = sorted((c for c in self.data["cycles"] if parse_day(c["start"]) > t), key=lambda c: c["start"])
            return later[0] if later else None
        for c in self.data["cycles"]:
            if r in (c["id"].lower(), c["name"].lower(), str(c.get("number", ""))):
                return c
        return None

    def active_cycle(self, today: Optional[date] = None) -> Optional[dict]:
        t = today or self._now().date()
        return next((c for c in self.data["cycles"] if parse_day(c["start"]) <= t <= parse_day(c["end"])), None)

    # ----------------------------------------------------------------------------- validation

    def normalise_fields(self, fields: Dict[str, Any], today: Optional[date] = None) -> Tuple[Dict[str, Any], List[str]]:
        """Checks and canonicalises issue fields. Unknown people, projects, cycles, statuses are errors, never guessed."""
        out: Dict[str, Any] = {}
        errs: List[str] = []
        for k, v in fields.items():
            if k not in FIELDS:
                errs.append(f"unknown field '{k}'")
                continue
            if k == "title":
                v = re.sub(r"\s+", " ", str(v or "")).strip()
                if not v:
                    errs.append("title cannot be empty")
                    continue
                out[k] = v[:MAX_TITLE]
            elif k == "description":
                out[k] = str(v or "")[:MAX_DESC]
            elif k == "status":
                s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
                s = {"in_progress": "in_progress", "started": "in_progress", "doing": "in_progress", "review": "in_review",
                     "complete": "done", "completed": "done", "closed": "done", "cancelled": "canceled", "to_do": "todo"}.get(s, s)
                if s not in STATUSES:
                    errs.append(f"status '{v}' is not one of {', '.join(STATUSES)}")
                else:
                    out[k] = s
            elif k == "priority":
                p = v
                if isinstance(v, str):
                    names = {n.lower(): i for i, n in PRIORITIES.items()}
                    names.update({"none": 0, "no": 0, "highest": 1, "critical": 1, "normal": 3, "lowest": 4})
                    p = names.get(v.strip().lower(), int(v) if v.strip().isdigit() else -1)
                if not isinstance(p, int) or isinstance(p, bool) or p not in PRIORITIES:
                    errs.append(f"priority '{v}' must be 0-4 or Urgent/High/Medium/Low")
                else:
                    out[k] = p
            elif k == "type":
                t = str(v or "").strip().lower()
                if t not in TYPES:
                    errs.append(f"type '{v}' is not one of {', '.join(TYPES)}")
                else:
                    out[k] = t
            elif k == "assignee":
                if v in (None, "", "none", "unassigned"):
                    out[k] = None
                else:
                    p = self.person(str(v))
                    if p is None:
                        errs.append(f"nobody called '{v}' is in this workspace")
                    else:
                        out[k] = p["id"]
            elif k == "labels":
                labs = v if isinstance(v, list) else [x for x in str(v or "").split(",")]
                clean = []
                for lab in labs:
                    lab = re.sub(r"[^a-z0-9 _-]", "", str(lab).strip().lower()).strip().replace(" ", "-")
                    if lab and lab not in clean:
                        clean.append(lab[:40])
                out[k] = clean[:12]
            elif k == "project":
                if v in (None, "", "none"):
                    out[k] = None
                else:
                    p = self.project(str(v))
                    if p is None:
                        errs.append(f"no project matches '{v}'")
                    else:
                        out[k] = p["id"]
            elif k == "cycle":
                if v in (None, "", "none"):
                    out[k] = None
                else:
                    c = self.cycle(str(v), today)
                    if c is None:
                        errs.append(f"no cycle matches '{v}'")
                    else:
                        out[k] = c["id"]
            elif k == "estimate":
                if v in (None, ""):
                    out[k] = None
                else:
                    try:
                        e = float(v)
                    except (TypeError, ValueError):
                        errs.append(f"estimate '{v}' is not a number")
                        continue
                    if e < 0 or e > 100:
                        errs.append(f"estimate {v} must be between 0 and 100 points")
                    else:
                        out[k] = int(e) if e == int(e) else e
            elif k == "due":
                if v in (None, ""):
                    out[k] = None
                elif parse_day(v) is None:
                    errs.append(f"due date '{v}' must be YYYY-MM-DD")
                else:
                    out[k] = parse_day(v).isoformat()
        return out, errs

    # ----------------------------------------------------------------------------- changes

    def _log(self, issue: dict, who: str, field: str, old, new) -> None:
        issue.setdefault("history", []).append({"at": self.now_iso(), "who": who, "field": field, "from": old, "to": new})

    def create(self, fields: Dict[str, Any], who: str = "you", source: str = "app", save: bool = True) -> Tuple[Optional[dict], List[str]]:
        clean, errs = self.normalise_fields(fields)
        if "title" not in clean:
            errs.append("a new issue needs a title")
        if errs:
            return None, errs
        with self.lock:
            ws = self.data["workspace"]
            num = int(ws.get("next_number") or 1)
            ws["next_number"] = num + 1
            now = self.now_iso()
            issue = {"id": f"{ws['prefix']}-{num}", "number": num, "title": clean["title"], "description": clean.get("description", ""),
                     "status": clean.get("status", "triage" if source in ("intake", "import") else "backlog"),
                     "priority": clean.get("priority", 0), "type": clean.get("type", "feature"), "assignee": clean.get("assignee"),
                     "labels": clean.get("labels", []), "project": clean.get("project"), "cycle": clean.get("cycle"),
                     "estimate": clean.get("estimate"), "due": clean.get("due"), "created": now, "updated": now,
                     "completed": now if clean.get("status") == "done" else None, "creator": who, "source": source,
                     "added_to_cycle": now[:10] if clean.get("cycle") else None,
                     "relations": [], "comments": [], "history": []}
            self._log(issue, who, "created", None, issue["status"])
            self.issues.append(issue)
            if save:
                self.save()
        return issue, []

    def update(self, issue_id: str, fields: Dict[str, Any], who: str = "you", save: bool = True) -> Tuple[Optional[dict], List[str]]:
        issue = self.issue(issue_id)
        if issue is None:
            return None, [f"issue {issue_id} does not exist"]
        clean, errs = self.normalise_fields(fields)
        if errs:
            return None, errs
        with self.lock:
            for k, v in clean.items():
                if issue.get(k) != v:
                    self._log(issue, who, k, issue.get(k), v)
                    issue[k] = v
                    if k == "status":
                        issue["completed"] = self.now_iso() if v in ("done", "canceled") else None
                    if k == "cycle":
                        issue["added_to_cycle"] = self.now_iso()[:10] if v else None
            issue["updated"] = self.now_iso()
            if save:
                self.save()
        return issue, []

    def link(self, from_id: str, kind: str, to_id: str, who: str = "you", save: bool = True) -> List[str]:
        a, b = self.issue(from_id), self.issue(to_id)
        errs = []
        if a is None:
            errs.append(f"issue {from_id} does not exist")
        if b is None:
            errs.append(f"issue {to_id} does not exist")
        if kind not in RELATIONS:
            errs.append(f"relation '{kind}' is not one of {', '.join(RELATIONS)}")
        if not errs and a is b:
            errs.append("an issue cannot be linked to itself")
        if errs:
            return errs
        with self.lock:
            if not any(r["type"] == kind and r["id"] == b["id"] for r in a["relations"]):
                a["relations"].append({"type": kind, "id": b["id"]})
                b["relations"].append({"type": INVERSE[kind], "id": a["id"]})
                self._log(a, who, "relation", None, f"{kind} {b['id']}")
                if kind == "duplicates" and a["status"] in OPEN_STATUSES:
                    self._log(a, who, "status", a["status"], "canceled")
                    a["status"], a["completed"] = "canceled", self.now_iso()
                a["updated"] = b["updated"] = self.now_iso()
            if save:
                self.save()
        return []

    def comment(self, issue_id: str, body: str, who: str = "you", save: bool = True) -> Tuple[Optional[dict], List[str]]:
        issue = self.issue(issue_id)
        if issue is None:
            return None, [f"issue {issue_id} does not exist"]
        body = (body or "").strip()
        if not body:
            return None, ["a comment cannot be empty"]
        with self.lock:
            c = {"id": f"c{len(issue['comments']) + 1}", "author": who, "at": self.now_iso(), "body": body[:5000]}
            issue["comments"].append(c)
            issue["updated"] = self.now_iso()
            if save:
                self.save()
        return c, []

    # ----------------------------------------------------------------------------- operations (command bar plans)

    def check_op(self, op: dict, refs: Tuple[str, ...] = ()) -> List[str]:
        """Validates one planned operation without applying it. `refs` are names of issues created earlier in the same plan."""
        kind = op.get("op")
        if kind == "create":
            clean, errs = self.normalise_fields(op.get("fields") or {})
            if "title" not in clean:
                errs.append("a new issue needs a title")
            return errs
        if kind == "update":
            if self.issue(op.get("id", "")) is None:
                return [f"issue {op.get('id')} does not exist"]
            if not op.get("fields"):
                return ["an update needs at least one field"]
            return self.normalise_fields(op.get("fields") or {})[1]
        if kind == "link":
            errs = []
            for key in ("from", "to"):
                if op.get(key) not in refs and self.issue(op.get(key, "")) is None:
                    errs.append(f"issue {op.get(key)} does not exist")
            if op.get("type") not in RELATIONS:
                errs.append(f"relation '{op.get('type')}' is not one of {', '.join(RELATIONS)}")
            return errs
        if kind == "comment":
            if self.issue(op.get("id", "")) is None:
                return [f"issue {op.get('id')} does not exist"]
            return [] if (op.get("body") or "").strip() else ["a comment cannot be empty"]
        return [f"unknown operation '{kind}'"]

    def apply_ops(self, ops: List[dict], who: str = "you") -> Tuple[List[str], List[str]]:
        """Applies a confirmed plan. Every op is re-checked first; nothing is applied if any op is invalid."""
        problems = check_plan(self, ops)
        if problems:
            return [], problems
        touched: List[str] = []
        created: Dict[str, str] = {}
        with self.lock:
            for op in ops:
                if op["op"] == "create":
                    issue, _ = self.create(op["fields"], who=who, source=op.get("source", "command"), save=False)
                    touched.append(issue["id"])
                    if op.get("ref"):
                        created[op["ref"]] = issue["id"]
                elif op["op"] == "update":
                    issue, _ = self.update(op["id"], op["fields"], who=who, save=False)
                    touched.append(issue["id"])
                elif op["op"] == "link":
                    a, b = created.get(op["from"], op["from"]), created.get(op["to"], op["to"])
                    self.link(a, op["type"], b, who=who, save=False)
                    if self.issue(b)["id"] not in touched:
                        touched.append(self.issue(b)["id"])
                elif op["op"] == "comment":
                    self.comment(op["id"], op["body"], who=who, save=False)
                    touched.append(self.issue(op["id"])["id"])
            self.save()
        return list(dict.fromkeys(touched)), []


def check_plan(store: "Store", ops: List[dict]) -> List[str]:
    """Checks every step of a plan in order; links may name issues created by earlier steps (their "ref")."""
    refs: List[str] = []
    problems = []
    for n, op in enumerate(ops):
        if not isinstance(op, dict):
            problems.append(f"step {n + 1}: not an operation")
            continue
        problems += [f"step {n + 1}: {e}" for e in store.check_op(op, tuple(refs))]
        if op.get("op") == "create" and op.get("ref"):
            refs.append(op["ref"])
    return problems
