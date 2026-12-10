"""The team, its bookings, and the people x weeks grid. Plain code, no AI.

A person's capacity in a week is their weekly hours x the share of that week's working days they are in
(weekends, public holidays and their own time off are out). An allocation books a fixed number of hours per
working day between two dates, like a resource scheduler; it still counts on days the person is off, so a
booking that runs through someone's holiday shows up as a conflict instead of silently disappearing.
"""
from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple


@dataclass
class Person:
    id: str
    name: str
    role: str
    weekly_hours: float = 40.0
    skills: List[str] = field(default_factory=list)  # other roles they can cover
    email: str = ""


@dataclass
class Project:
    id: str
    name: str
    client: str = ""
    color: str = "#64748b"
    priority: str = "normal"  # high, normal, low
    flexible: bool = False  # its work can move to a later week
    deadline: Optional[date] = None
    tentative: bool = False


@dataclass
class Allocation:
    id: str
    person: str
    project: str
    start: date
    end: date
    hours_per_day: float
    tentative: bool = False
    note: str = ""


@dataclass
class TimeOff:
    id: str
    person: str
    start: date
    end: date
    reason: str = "Leave"


@dataclass
class Team:
    people: List[Person]
    projects: List[Project]
    allocations: List[Allocation]
    time_off: List[TimeOff]
    holidays: List[date] = field(default_factory=list)
    name: str = "Team"

    def person(self, pid: str) -> Optional[Person]:
        return next((p for p in self.people if p.id == pid), None)

    def project(self, pid: str) -> Optional[Project]:
        return next((p for p in self.projects if p.id == pid), None)

    def find_person(self, text: str) -> Optional[Person]:
        t = (text or "").strip().lower()
        if not t:
            return None
        for p in self.people:
            if p.id == t or p.name.lower() == t:
                return p
        for p in self.people:
            if t in p.name.lower() or p.name.lower().split()[0] == t.split()[0]:
                return p
        return None

    def to_dict(self) -> dict:
        def d(x):
            out = asdict(x)
            for k, v in out.items():
                if isinstance(v, date):
                    out[k] = v.isoformat()
            return out
        return {"name": self.name, "holidays": [h.isoformat() for h in self.holidays], "people": [d(p) for p in self.people],
                "projects": [d(p) for p in self.projects], "allocations": [d(a) for a in self.allocations], "time_off": [d(t) for t in self.time_off]}


def pdate(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10]) if v else None
    except ValueError:
        return None


def team_from_dict(d: dict) -> Team:
    people = [Person(id=str(p["id"]), name=str(p["name"]), role=str(p.get("role") or "Unassigned"), weekly_hours=float(p.get("weekly_hours") or 40),
                     skills=[str(x) for x in p.get("skills") or []], email=str(p.get("email") or "")) for p in d.get("people") or []]
    projects = [Project(id=str(p["id"]), name=str(p["name"]), client=str(p.get("client") or ""), color=str(p.get("color") or "#64748b"),
                        priority=str(p.get("priority") or "normal"), flexible=bool(p.get("flexible")), deadline=pdate(p.get("deadline")),
                        tentative=bool(p.get("tentative"))) for p in d.get("projects") or []]
    allocs = []
    for i, a in enumerate(d.get("allocations") or []):
        s, e = pdate(a.get("start")), pdate(a.get("end"))
        if not s or not e:
            continue
        allocs.append(Allocation(id=str(a.get("id") or f"a{i + 1}"), person=str(a["person"]), project=str(a["project"]), start=s, end=max(s, e),
                                 hours_per_day=max(0.0, float(a.get("hours_per_day") or 0)), tentative=bool(a.get("tentative")), note=str(a.get("note") or "")))
    offs = []
    for i, t in enumerate(d.get("time_off") or []):
        s, e = pdate(t.get("start")), pdate(t.get("end"))
        if s:
            offs.append(TimeOff(id=str(t.get("id") or f"o{i + 1}"), person=str(t["person"]), start=s, end=e or s, reason=str(t.get("reason") or "Leave")))
    return Team(people, projects, allocs, offs, [h for h in (pdate(x) for x in d.get("holidays") or []) if h], str(d.get("name") or "Team"))


def check_team(t: Team) -> List[str]:
    out = []
    ids = [p.id for p in t.people]
    if len(ids) != len(set(ids)):
        out.append("Two people share an id.")
    pids = {p.id for p in t.projects}
    for a in t.allocations:
        if a.person not in ids:
            out.append(f"Allocation {a.id} is for an unknown person '{a.person}'.")
        if a.project not in pids:
            out.append(f"Allocation {a.id} is for an unknown project '{a.project}'.")
        if a.hours_per_day > 24:
            out.append(f"Allocation {a.id} books more than 24 hours a day.")
    for o in t.time_off:
        if o.person not in ids:
            out.append(f"Time off {o.id} is for an unknown person '{o.person}'.")
    return out


# ----------------------------------------------------------------------------- the grid


@dataclass
class Cell:
    capacity: float
    booked: float = 0.0
    tentative: float = 0.0
    by_project: Dict[str, float] = field(default_factory=dict)
    days_off: int = 0
    off_reasons: List[str] = field(default_factory=list)
    conflict_hours: float = 0.0  # booked on days the person is off

    @property
    def pct(self) -> Optional[float]:
        if self.capacity <= 0:
            return None if self.booked <= 0 else 999.0
        return round(self.booked / self.capacity * 100, 1)


@dataclass
class Grid:
    weeks: List[date]  # Mondays
    cells: Dict[str, List[Cell]]  # person id -> one cell per week


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_days(wk: date, holidays: set) -> List[date]:
    return [wk + timedelta(days=i) for i in range(5) if (wk + timedelta(days=i)) not in holidays]


def build_grid(t: Team, start: date, weeks: int, adjustments: Optional[List[dict]] = None) -> Grid:
    hol = set(t.holidays)
    wks = [monday(start) + timedelta(weeks=i) for i in range(weeks)]
    off: Dict[str, Dict[date, str]] = {}
    for o in t.time_off:
        d = o.start
        while d <= o.end:
            off.setdefault(o.person, {})[d] = o.reason
            d += timedelta(days=1)
    cells: Dict[str, List[Cell]] = {}
    for p in t.people:
        row = []
        for wk in wks:
            days = week_days(wk, hol)
            mine = off.get(p.id, {})
            out_days = [d for d in days if d in mine]
            cap = p.weekly_hours * (len(days) - len(out_days)) / 5
            c = Cell(capacity=round(cap, 2), days_off=len(out_days) + (5 - len(days)))
            c.off_reasons = sorted({mine[d] for d in out_days} | ({"Public holiday"} if len(days) < 5 else set()))
            row.append(c)
        cells[p.id] = row
    for a in t.allocations:
        if a.person not in cells:
            continue
        mine = off.get(a.person, {})
        for i, wk in enumerate(wks):
            days = [d for d in week_days(wk, hol) if a.start <= d <= a.end]
            if not days:
                continue
            hrs = a.hours_per_day * len(days)
            c = cells[a.person][i]
            c.booked += hrs
            if a.tentative:
                c.tentative += hrs
            c.by_project[a.project] = c.by_project.get(a.project, 0) + hrs
            c.conflict_hours += a.hours_per_day * sum(1 for d in days if d in mine)
    for adj in adjustments or []:
        try:
            i = wks.index(pdate(adj["week"]))
        except (ValueError, KeyError):
            continue
        c = cells.get(adj["person"], [None] * len(wks))[i]
        if c is None:
            continue
        c.booked = max(0.0, c.booked + adj["hours"])
        c.by_project[adj["project"]] = max(0.0, c.by_project.get(adj["project"], 0) + adj["hours"])
        if c.by_project[adj["project"]] <= 0.01:
            c.by_project.pop(adj["project"])
    for row in cells.values():
        for c in row:
            c.booked = round(c.booked, 2)
            c.by_project = {k: round(v, 2) for k, v in c.by_project.items() if v > 0.01}
    return Grid(wks, cells)


# ----------------------------------------------------------------------------- alerts


def alerts(t: Team, g: Grid, threshold: float, bench: float) -> List[dict]:
    out = []
    for p in t.people:
        row = g.cells[p.id]
        over = [i for i, c in enumerate(row) if c.capacity > 0 and c.booked > c.capacity * threshold / 100 + 0.5
                or (c.capacity <= 0 and c.booked > 0.5)]
        if over:
            worst = max(over, key=lambda i: row[i].booked - row[i].capacity * threshold / 100)
            excess = round(sum(row[i].booked - row[i].capacity * threshold / 100 for i in over))
            wc = row[worst]
            worst_txt = (f"worst {wc.pct:.0f}% in the week of {g.weeks[worst]:%b} {g.weeks[worst].day}" if wc.capacity > 0
                         else f"worst: {wc.booked:g} hours booked in the week of {g.weeks[worst]:%b} {g.weeks[worst].day}, when they are off")
            out.append({"kind": "overload", "person": p.id, "weeks": [g.weeks[i].isoformat() for i in over], "worst_week": g.weeks[worst].isoformat(),
                        "worst_pct": wc.pct if wc.capacity > 0 else None, "excess_hours": excess,
                        "text": f"{p.name} is over capacity in {len(over)} week{'s' if len(over) > 1 else ''} ({excess} hours too many); {worst_txt}."})
        conflict = [i for i, c in enumerate(row) if c.conflict_hours >= 1]
        if conflict:
            hrs = round(sum(row[i].conflict_hours for i in conflict))
            out.append({"kind": "time_off", "person": p.id, "weeks": [g.weeks[i].isoformat() for i in conflict], "excess_hours": hrs,
                        "text": f"{p.name} is booked for {hrs} hours on days off (week of {g.weeks[conflict[0]]:%b} {g.weeks[conflict[0]].day})."})
        near = [i for i in range(min(4, len(row))) if row[i].capacity > 0 and row[i].booked < row[i].capacity * bench / 100]
        if len(near) >= 2:
            spare = round(sum(row[i].capacity - row[i].booked for i in near))
            out.append({"kind": "bench", "person": p.id, "weeks": [g.weeks[i].isoformat() for i in near], "excess_hours": spare,
                        "text": f"{p.name} has {spare} spare hours over the next four weeks."})
    order = {"overload": 0, "time_off": 1, "bench": 2}
    return sorted(out, key=lambda a: (order[a["kind"]], -a["excess_hours"]))


# ----------------------------------------------------------------------------- edits


def next_id(items, prefix: str) -> str:
    n = max([int(m.group(1)) for x in items for m in [re.fullmatch(prefix + r"(\d+)", x.id)] if m] + [0])
    return f"{prefix}{n + 1}"


def apply_adjustment(t: Team, person: str, project: str, week: date, hours: float) -> None:
    """Turns a +/- hours change for one person, project and week into allocation changes (Float-style: split, then re-book)."""
    hol = set(t.holidays)
    days = week_days(week, hol)
    if not days or abs(hours) < 0.01:
        return
    if hours > 0:
        available = [d for d in days if not any(o.person == person and o.start <= d <= o.end for o in t.time_off)]
        if not available:
            raise ValueError("No working days available for this move.")
        # Book only days present. Distribute hundredths exactly so applied totals match the preview.
        cents = round(hours * 100)
        base, extra = divmod(cents, len(available))
        for i, day in enumerate(available):
            t.allocations.append(Allocation(next_id(t.allocations, "a"), person, project, day, day,
                                            (base + (1 if i < extra else 0)) / 100, note="From the rebalance"))
        return
    remove = -hours
    for a in [x for x in t.allocations if x.person == person and x.project == project and x.start <= days[-1] and x.end >= days[0]]:
        inside = [d for d in days if a.start <= d <= a.end]
        have = a.hours_per_day * len(inside)
        take = min(have, remove)
        if take <= 0:
            continue
        pieces = []
        if a.start < inside[0]:
            pieces.append(Allocation(next_id(t.allocations + pieces, "a"), a.person, a.project, a.start, inside[0] - timedelta(days=1), a.hours_per_day, a.tentative, a.note))
        if a.end > inside[-1]:
            pieces.append(Allocation(next_id(t.allocations + pieces, "a"), a.person, a.project, inside[-1] + timedelta(days=1), a.end, a.hours_per_day, a.tentative, a.note))
        left = have - take
        if left > 0.01:
            a.start, a.end, a.hours_per_day = inside[0], inside[-1], round(left / len(inside), 2)
        else:
            t.allocations.remove(a)
        t.allocations.extend(pieces)
        remove -= take
        if remove <= 0.01:
            break


def clone(t: Team) -> Team:
    return copy.deepcopy(t)
