"""The local work OS: boards (columns, groups, items), RACI, and the automation rules engine.

Everything runs on your computer and is saved to one JSON file. Automations only change this file and add
local notifications: they never send email or touch another system.
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import ACTIONS, COLUMN_TYPES, TRIGGERS

MAX_DEPTH = 3
PALETTE = ["#9aa3b2", "#f2b33d", "#4cc38a", "#e5534b", "#5e9cf5", "#b07ee8", "#3cc4c4", "#e88f4f"]
DONE_WORDS = ("done", "complete", "completed", "launched", "live", "approved", "closed", "delivered", "signed off")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:40] or "col"


def parse_day(v: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def empty_workspace(name: str = "My workspace") -> dict:
    return {"workspace": {"name": name, "you": ""}, "people": [], "boards": [], "notifications": [], "log": []}


# ----------------------------------------------------------------------------- board specs (templates, generator, Claude)


def validate_spec(spec: dict, people: List[str]) -> List[str]:
    """Checks a board spec before it becomes a board. Used for templates, the rule-based generator and Claude's answers."""
    p: List[str] = []
    if not isinstance(spec, dict):
        return ["the board spec must be an object"]
    if not (spec.get("name") or "").strip():
        p.append("the board needs a name")
    cols = spec.get("columns") or []
    titles = [c.get("title", "") for c in cols]
    if not cols:
        p.append("the board needs at least one column")
    if len(set(t.lower() for t in titles)) != len(titles):
        p.append("column titles must be unique")
    by_title = {c.get("title", "").lower(): c for c in cols}
    for c in cols:
        if c.get("type") not in COLUMN_TYPES:
            p.append(f"column '{c.get('title')}' has unknown type '{c.get('type')}'")
        if c.get("type") in ("status", "dropdown") and not c.get("options"):
            p.append(f"column '{c.get('title')}' needs options")
    statuses = [c for c in cols if c.get("type") == "status"]
    if not statuses:
        p.append("the board needs a status column")
    elif not any(is_done(o) for o in statuses[0].get("options") or []):
        p.append(f"status column '{statuses[0].get('title')}' needs a finished option (for example Done)")
    groups = [g.get("title", "") for g in spec.get("groups") or []]
    if not 1 <= len(groups) <= 10:
        p.append("a board needs 1 to 10 groups")
    gl = {g.lower() for g in groups}

    def col_ok(title: str, types: Tuple[str, ...], where: str) -> Optional[dict]:
        c = by_title.get((title or "").lower())
        if c is None:
            p.append(f"{where}: column '{title}' does not exist")
            return None
        if c.get("type") not in types:
            p.append(f"{where}: column '{title}' is a {c.get('type')} column, not {' or '.join(types)}")
            return None
        return c

    for n, a in enumerate(spec.get("automations") or []):
        where = f"automation {n + 1}"
        w, t = a.get("when") or {}, a.get("then") or {}
        if w.get("type") not in TRIGGERS:
            p.append(f"{where}: unknown trigger '{w.get('type')}'")
        if t.get("type") not in ACTIONS:
            p.append(f"{where}: unknown action '{t.get('type')}'")
        if w.get("type") == "status_change":
            c = col_ok(w.get("column"), ("status",), where)
            if c and w.get("to") and w["to"] not in (c.get("options") or []):
                p.append(f"{where}: '{w['to']}' is not an option of '{c['title']}'")
        if w.get("type") == "date_arrived":
            col_ok(w.get("column"), ("date",), where)
        if w.get("type") == "person_assigned":
            col_ok(w.get("column"), ("person",), where)
        if w.get("type") == "item_created" and w.get("group") and w["group"].lower() not in gl:
            p.append(f"{where}: group '{w['group']}' does not exist")
        if t.get("type") == "set_status":
            c = col_ok(t.get("column"), ("status",), where)
            if c and t.get("value") not in (c.get("options") or []):
                p.append(f"{where}: '{t.get('value')}' is not an option of '{c['title']}'")
        if t.get("type") == "move_to_group" and (t.get("group") or "").lower() not in gl:
            p.append(f"{where}: group '{t.get('group')}' does not exist")
        if t.get("type") == "assign":
            col_ok(t.get("column"), ("person",), where)
            if t.get("person") not in people:
                p.append(f"{where}: '{t.get('person')}' is not on the team")
        if t.get("type") == "notify":
            if t.get("person") == "owner":
                col_ok(t.get("column"), ("person",), where)
            elif t.get("person") not in people:
                p.append(f"{where}: '{t.get('person')}' is not on the team")
            if not (t.get("message") or "").strip():
                p.append(f"{where}: a notification needs a message")
        if t.get("type") == "set_date":
            col_ok(t.get("column"), ("date",), where)
            if not isinstance(t.get("days"), int) or isinstance(t.get("days"), bool) or not -60 <= t["days"] <= 365:
                p.append(f"{where}: days must be a whole number from -60 to 365")
    for n, r in enumerate(spec.get("raci") or []):
        where = f"RACI row {n + 1} ({r.get('deliverable', '?')})"
        if not (r.get("deliverable") or "").strip():
            p.append(f"{where}: needs a deliverable")
        if r.get("A") not in people:
            p.append(f"{where}: exactly one Accountable person from the team is needed, not '{r.get('A')}'")
        if not r.get("R"):
            p.append(f"{where}: at least one Responsible person is needed")
        for role in ("R", "C", "I"):
            for x in r.get(role) or []:
                if x not in people:
                    p.append(f"{where}: '{x}' in {role} is not on the team")
    for n, it in enumerate(spec.get("items") or []):
        if "accountable" in it and it["accountable"] is not None and it["accountable"] not in people:
            p.append(f"item {n + 1}: Accountable must be a team member or null")
        if (it.get("group") or "").lower() not in gl:
            p.append(f"item {n + 1} '{it.get('name')}': group '{it.get('group')}' does not exist")
        for k, v in (it.get("values") or {}).items():
            c = by_title.get(k.lower())
            if c is None:
                p.append(f"item {n + 1}: column '{k}' does not exist")
            elif v not in (None, "") and check_value(c, v, people)[1]:
                p.append(f"item {n + 1}: {check_value(c, v, people)[1]}")
    return p


def is_done(label: str) -> bool:
    return (label or "").strip().lower() in DONE_WORDS


def check_value(col: dict, v: Any, people: List[str]) -> Tuple[Any, str]:
    t = col.get("type")
    if v in (None, ""):
        return None, ""
    if t in ("status", "dropdown"):
        opts = col.get("options") or []
        hit = next((o for o in opts if o.lower() == str(v).strip().lower()), None)
        return (hit, "") if hit else (None, f"'{v}' is not an option of '{col['title']}' ({', '.join(opts)})")
    if t == "person":
        return (v, "") if v in people else (None, f"'{v}' is not on the team")
    if t == "date":
        d = parse_day(v)
        return (d.isoformat(), "") if d else (None, f"'{v}' is not a date (YYYY-MM-DD)")
    if t == "number":
        try:
            f = float(str(v).replace(",", ""))
        except ValueError:
            return None, f"'{v}' is not a number"
        return (int(f) if f == int(f) else round(f, 2)), ""
    return str(v)[:2000], ""


# ----------------------------------------------------------------------------- store


class Store:
    def __init__(self, data: dict, path: Optional[Path] = None, now: Optional[Callable[[], datetime]] = None):
        self.data = data
        self.path = path
        self.lock = threading.RLock()
        self._now = now or (lambda: datetime.now().astimezone())
        for k, v in empty_workspace().items():
            self.data.setdefault(k, copy.deepcopy(v))

    @classmethod
    def open(cls, path: Path, now=None, name: str = "My workspace") -> "Store":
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

    def now_iso(self) -> str:
        return self._now().replace(microsecond=0).isoformat()

    def today(self) -> date:
        return self._now().date()

    def people_ids(self) -> List[str]:
        return [p["id"] for p in self.data["people"]]

    def board(self, bid: str) -> Optional[dict]:
        return next((b for b in self.data["boards"] if b["id"] == bid), None)

    def item(self, b: dict, iid: str) -> Optional[dict]:
        return next((i for i in b["items"] if i["id"] == iid), None)

    def col(self, b: dict, ref: str) -> Optional[dict]:
        r = (ref or "").lower()
        return next((c for c in b["columns"] if c["id"] == r or c["title"].lower() == r), None)

    def group(self, b: dict, ref: str) -> Optional[dict]:
        r = (ref or "").lower()
        return next((g for g in b["groups"] if g["id"] == r or g["title"].lower() == r), None)

    def status_col(self, b: dict) -> Optional[dict]:
        return next((c for c in b["columns"] if c["type"] == "status"), None)

    def owner_col(self, b: dict) -> Optional[dict]:
        return next((c for c in b["columns"] if c["type"] == "person"), None)

    def due_col(self, b: dict) -> Optional[dict]:
        return next((c for c in b["columns"] if c["type"] == "date"), None)

    # ----------------------------------------------------------------------------- creating boards

    def create_board(self, spec: dict, source: str = "template", save: bool = True) -> Tuple[Optional[dict], List[str]]:
        probs = validate_spec(spec, self.people_ids())
        if probs:
            return None, probs
        with self.lock:
            base, n = slug(spec["name"]), 2
            bid = base
            while self.board(bid):
                bid, n = f"{base}_{n}", n + 1
            b = {"id": bid, "name": spec["name"].strip()[:120], "client": spec.get("client", ""), "description": spec.get("description", ""),
                 "source": source, "created": self.now_iso(), "next_item": 1,
                 "columns": [], "groups": [], "items": [], "automations": [], "raci": copy.deepcopy(spec.get("raci") or [])}
            used = set()
            for c in spec["columns"]:
                cid = slug(c["title"])
                while cid in used or cid == "name":
                    cid += "_2"
                used.add(cid)
                col = {"id": cid, "title": c["title"].strip(), "type": c["type"]}
                if c.get("options"):
                    col["options"] = list(c["options"])
                    col["colors"] = c.get("colors") or {o: auto_color(o, k) for k, o in enumerate(c["options"])}
                b["columns"].append(col)
            for k, g in enumerate(spec["groups"]):
                b["groups"].append({"id": f"g{k + 1}", "title": g["title"].strip(), "color": g.get("color") or PALETTE[(k + 4) % len(PALETTE)]})
            for k, a in enumerate(spec.get("automations") or []):
                b["automations"].append({"id": f"r{k + 1}", "when": dict(a["when"]), "then": dict(a["then"]), "enabled": a.get("enabled", True),
                                         "runs": 0})
            self.data["boards"].append(b)
            for it in spec.get("items") or []:
                added, _ = self.add_item(b["id"], it["name"], it["group"], it.get("values") or {}, run_rules=False, save=False,
                              created=it.get("created"))
                if added is not None and "accountable" in it:
                    added["accountable"] = it["accountable"]
            if save:
                self.save()
        return b, []

    # ----------------------------------------------------------------------------- items

    def add_item(self, bid: str, name: str, group: str, values: Optional[dict] = None, run_rules: bool = True, save: bool = True,
                 created: Optional[str] = None) -> Tuple[Optional[dict], List[str]]:
        b = self.board(bid)
        if b is None:
            return None, [f"board {bid} does not exist"]
        name = re.sub(r"\s+", " ", name or "").strip()
        if not name:
            return None, ["an item needs a name"]
        g = self.group(b, group) if group else b["groups"][0]
        if g is None:
            return None, [f"group '{group}' does not exist"]
        clean, errs = {}, []
        for k, v in (values or {}).items():
            c = self.col(b, k)
            if c is None:
                errs.append(f"column '{k}' does not exist")
                continue
            val, e = check_value(c, v, self.people_ids())
            if e:
                errs.append(e)
            elif val is not None:
                clean[c["id"]] = val
        if errs:
            return None, errs
        with self.lock:
            it = {"id": f"i{b['next_item']}", "name": name[:300], "group": g["id"], "values": clean, "created": created or self.now_iso(),
                  "updated": created or self.now_iso(), "updates": []}
            b["next_item"] += 1
            sc = self.status_col(b)
            if sc and sc["id"] not in it["values"]:
                it["values"][sc["id"]] = sc["options"][0]
            b["items"].append(it)
            if run_rules:
                self.fire(b, it, {"type": "item_created", "group": g["title"]})
            if save:
                self.save()
        return it, []

    def set_value(self, bid: str, iid: str, col_ref: str, value: Any, who: str = "you", run_rules: bool = True, depth: int = 0,
                  save: bool = True) -> Tuple[Optional[dict], List[str]]:
        b = self.board(bid)
        it = self.item(b, iid) if b else None
        if it is None:
            return None, [f"item {iid} does not exist on board {bid}"]
        if col_ref == "name":
            if not str(value or "").strip():
                return None, ["an item needs a name"]
            it["name"] = str(value).strip()[:300]
            it["updated"] = self.now_iso()
            if save:
                self.save()
            return it, []
        c = self.col(b, col_ref)
        if c is None:
            return None, [f"column '{col_ref}' does not exist"]
        val, e = check_value(c, value, self.people_ids())
        if e:
            return None, [e]
        with self.lock:
            old = it["values"].get(c["id"])
            if old == val:
                return it, []
            if val is None:
                it["values"].pop(c["id"], None)
            else:
                it["values"][c["id"]] = val
            it["updated"] = self.now_iso()
            it.setdefault("updates", []).append({"at": self.now_iso(), "who": who, "column": c["title"], "from": old, "to": val})
            if run_rules and c["type"] == "status":
                self.fire(b, it, {"type": "status_change", "column": c["title"], "to": val}, depth)
            if run_rules and c["type"] == "person" and val:
                self.fire(b, it, {"type": "person_assigned", "column": c["title"]}, depth)
            if save:
                self.save()
        return it, []

    def move_item(self, bid: str, iid: str, group: str, who: str = "you", save: bool = True) -> List[str]:
        b = self.board(bid)
        it = self.item(b, iid) if b else None
        g = self.group(b, group) if b else None
        if it is None or g is None:
            return [f"item {iid} or group '{group}' does not exist"]
        if it["group"] != g["id"]:
            it.setdefault("updates", []).append({"at": self.now_iso(), "who": who, "column": "Group",
                                                 "from": self.group(b, it["group"])["title"], "to": g["title"]})
            it["group"] = g["id"]
            it["updated"] = self.now_iso()
        if save:
            self.save()
        return []

    def delete_item(self, bid: str, iid: str) -> List[str]:
        b = self.board(bid)
        it = self.item(b, iid) if b else None
        if it is None:
            return [f"item {iid} does not exist"]
        with self.lock:
            b["items"].remove(it)
            self.save()
        return []

    # ----------------------------------------------------------------------------- automations

    def fire(self, b: dict, it: dict, event: dict, depth: int = 0) -> List[dict]:
        """Runs every enabled rule whose trigger matches the event. Actions can trigger further rules, up to MAX_DEPTH."""
        if depth >= MAX_DEPTH:
            return []
        fired = []
        for r in b["automations"]:
            if not r.get("enabled", True) or not matches(r, event):
                continue
            result = self.act(b, it, r, depth)
            r["runs"] = r.get("runs", 0) + 1
            entry = {"at": self.now_iso(), "board": b["id"], "item": it["id"], "item_name": it["name"], "rule": r["id"],
                     "rule_text": describe_rule(r), "result": result}
            self.data["log"].append(entry)
            self.data["log"] = self.data["log"][-500:]
            fired.append(entry)
        return fired

    def act(self, b: dict, it: dict, r: dict, depth: int) -> str:
        t = r["then"]
        kind = t["type"]
        if kind == "set_status":
            self.set_value(b["id"], it["id"], t["column"], t["value"], who="automation", depth=depth + 1, save=False)
            return f"{t['column']} set to {t['value']}"
        if kind == "move_to_group":
            self.move_item(b["id"], it["id"], t["group"], who="automation", save=False)
            return f"moved to {t['group']}"
        if kind == "assign":
            self.set_value(b["id"], it["id"], t["column"], t["person"], who="automation", depth=depth + 1, save=False)
            return f"assigned to {self.person_name(t['person'])}"
        if kind == "set_date":
            day = (self.today() + timedelta(days=t["days"])).isoformat()
            self.set_value(b["id"], it["id"], t["column"], day, who="automation", run_rules=False, save=False)
            return f"{t['column']} set to {day}"
        if kind == "notify":
            if t.get("person") == "owner":
                c = self.col(b, t.get("column", ""))
                pid = it["values"].get(c["id"]) if c else None
            else:
                pid = t.get("person")
            if not pid:
                return "no one to notify (no owner set)"
            msg = (t.get("message") or "").replace("{item}", it["name"]).replace("{board}", b["name"])
            self.data["notifications"].append({"id": f"n{len(self.data['notifications']) + 1}", "at": self.now_iso(), "person": pid,
                                               "board": b["id"], "item": it["id"], "text": msg[:300], "read": False})
            return f"notified {self.person_name(pid)}"
        return "nothing done"

    def daily_check(self) -> List[dict]:
        """Fires the 'date arrived' rules for items whose date is today or past and are not finished."""
        fired = []
        today = self.today()
        with self.lock:
            for b in self.data["boards"]:
                for r in b["automations"]:
                    if not r.get("enabled", True) or r["when"]["type"] != "date_arrived":
                        continue
                    c = self.col(b, r["when"].get("column", ""))
                    if c is None:
                        continue
                    for it in list(b["items"]):
                        d = parse_day(it["values"].get(c["id"]))
                        if d and d <= today and not item_done(self, b, it) and r["id"] not in it.get("fired_dates", {}).get(d.isoformat(), []):
                            it.setdefault("fired_dates", {}).setdefault(d.isoformat(), []).append(r["id"])
                            fired += self.fire(b, it, {"type": "date_arrived", "column": c["title"], "rule": r["id"]})
            self.save()
        return fired

    def person_name(self, pid: str) -> str:
        p = next((x for x in self.data["people"] if x["id"] == pid), None)
        return p["name"] if p else str(pid)


def item_done(store: Store, b: dict, it: dict) -> bool:
    sc = store.status_col(b)
    return bool(sc) and is_done(it["values"].get(sc["id"], ""))


def matches(rule: dict, event: dict) -> bool:
    when = rule["when"]
    if when.get("type") != event.get("type"):
        return False
    if event["type"] == "status_change":
        return when.get("column", "").lower() == event["column"].lower() and (not when.get("to") or when["to"] == event["to"])
    if event["type"] == "item_created":
        return not when.get("group") or when["group"].lower() == event["group"].lower()
    if event["type"] == "person_assigned":
        return when.get("column", "").lower() == event["column"].lower()
    if event["type"] == "date_arrived":
        return event.get("rule") == rule["id"]
    return False


def auto_color(label: str, k: int) -> str:
    low = (label or "").lower()
    if is_done(label):
        return "#4cc38a"
    if any(w in low for w in ("stuck", "blocked", "changes", "at risk", "overdue", "rejected")):
        return "#e5534b"
    if any(w in low for w in ("working", "progress", "review", "qa", "build", "design", "waiting", "pending")):
        return "#f2b33d"
    return PALETTE[k % len(PALETTE)] if k else "#9aa3b2"


def describe_rule(r: dict, names: Optional[Dict[str, str]] = None) -> str:
    w, t = r["when"], r["then"]
    nm = lambda pid: (names or {}).get(pid, pid)  # noqa: E731
    when = {"status_change": lambda: f"When {w.get('column')} changes to {w['to']}" if w.get("to") else f"When {w.get('column')} changes",
            "item_created": lambda: f"When an item is created" + (f" in {w['group']}" if w.get("group") else ""),
            "date_arrived": lambda: f"When {w.get('column')} arrives and the item is not finished",
            "person_assigned": lambda: f"When someone is assigned in {w.get('column')}"}.get(w.get("type"), lambda: "When ?")()
    then = {"set_status": lambda: f"set {t.get('column')} to {t.get('value')}",
            "move_to_group": lambda: f"move the item to {t.get('group')}",
            "assign": lambda: f"assign {nm(t.get('person'))} in {t.get('column')}",
            "notify": lambda: (f"notify the {t.get('column')}" if t.get("person") == "owner" else f"notify {nm(t.get('person'))}") + f": “{t.get('message', '')}”",
            "set_date": lambda: f"set {t.get('column')} to today + {t.get('days')} days"}.get(t.get("type"), lambda: "do nothing")()
    return f"{when}, {then}."
