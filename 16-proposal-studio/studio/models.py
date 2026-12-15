"""The deliverable library, past projects, rate card and proposals, plus their CSV/JSON loaders."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class Deliverable:
    id: str
    name: str
    phase: str
    tier: int  # 1 Essentials, 2 Plus, 3 Complete
    keywords: List[str]
    description: str = ""


@dataclass
class Role:
    name: str
    rate: float
    cost: Optional[float] = None
    people: int = 1


@dataclass
class PastProject:
    name: str
    client: str
    estimated: float
    items: Dict[str, Dict[str, float]] = field(default_factory=dict)  # deliverable id -> role -> actual days

    @property
    def actual(self) -> float:
        return sum(sum(r.values()) for r in self.items.values())


@dataclass
class Library:
    deliverables: List[Deliverable] = field(default_factory=list)
    roles: List[Role] = field(default_factory=list)
    past: List[PastProject] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def get(self, did: str) -> Optional[Deliverable]:
        return next((d for d in self.deliverables if d.id == did), None)


def read_csv_text(text: str) -> List[Dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        raise ValueError("Every CSV row must match its header columns")
    return [{k.strip().lower(): v.strip() for k, v in r.items()} for r in rows]


def num(v) -> float:
    s = re.sub(r"[^\d.\-]", "", str(v or ""))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def library_from_json(data: dict) -> Library:
    lib = Library()
    for d in data.get("deliverables", []):
        lib.deliverables.append(Deliverable(d["id"], d["name"], d.get("phase", "Build"), int(d.get("tier", 1)), list(d.get("keywords") or []),
                                            d.get("description", "")))
    for r in data.get("roles", []):
        lib.roles.append(Role(r["name"], num(r["rate"]), num(r["cost"]) if r.get("cost") not in (None, "") else None, int(r.get("people") or 1)))
    for p in data.get("past_projects", []):
        lib.past.append(PastProject(p["name"], p.get("client", ""), num(p["estimated"]), {k: {rk: float(rv) for rk, rv in v.items()} for k, v in p["items"].items()}))
    return lib


def library_from_folder(folder: Path) -> Library:
    """library.json, or deliverables.csv + rate_card.csv + past_items.csv + past_projects.csv (see templates/)."""
    folder = Path(folder)
    if (folder / "library.json").is_file():
        return library_from_json(json.loads((folder / "library.json").read_text(encoding="utf-8")))
    lib = Library()

    def rows(name):
        p = folder / name
        return read_csv_text(p.read_text(encoding="utf-8")) if p.is_file() else []

    for r in rows("deliverables.csv"):
        if r.get("id") and r.get("name"):
            lib.deliverables.append(Deliverable(r["id"], r["name"], r.get("phase") or "Build", int(num(r.get("tier")) or 1),
                                                [k.strip().lower() for k in r.get("keywords", "").split(";") if k.strip()], r.get("description", "")))
    for r in rows("rate_card.csv"):
        if r.get("role"):
            lib.roles.append(Role(r["role"], num(r.get("day_rate")), num(r["cost_per_day"]) if r.get("cost_per_day") else None, int(num(r.get("people")) or 1)))
    est = {r["project"]: num(r.get("estimated_days")) for r in rows("past_projects.csv") if r.get("project")}
    clients = {r["project"]: r.get("client", "") for r in rows("past_projects.csv") if r.get("project")}
    by: Dict[str, PastProject] = {}
    for n, r in enumerate(rows("past_items.csv"), start=2):
        if not r.get("project") or not r.get("deliverable_id"):
            continue
        if r["deliverable_id"] not in {d.id for d in lib.deliverables}:
            lib.notes.append(f"past_items.csv row {n}: deliverable '{r['deliverable_id']}' is not in deliverables.csv; skipped.")
            continue
        p = by.setdefault(r["project"], PastProject(r["project"], clients.get(r["project"], ""), est.get(r["project"], 0.0)))
        role = p.items.setdefault(r["deliverable_id"], {})
        role[r.get("role", "")] = role.get(r.get("role", ""), 0.0) + num(r.get("actual_days"))
    lib.past = list(by.values())
    return lib
