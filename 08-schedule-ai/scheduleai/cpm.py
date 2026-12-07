"""The schedule maths. Plain code, no AI.

- Working-day calendar: Monday to Friday, minus the holidays in settings.ini or the plan file.
- Critical path method: forward pass (early start / early finish), backward pass (late start / late finish),
  total float and free float, for finish-to-start, start-to-start, finish-to-finish and start-to-finish links
  with lags in working days. Progress is respected: finished tasks keep their actual dates, tasks in progress
  finish their remaining work from the status date, and nothing unstarted can start before the status date.
- Monte Carlo: every unfinished task's duration is drawn from a PERT (beta) distribution over its
  optimistic / most likely / pessimistic estimates, and the whole network is re-run. Seeded, so the same plan
  always gives the same answer. Gives P50/P85/P95 dates for every milestone, the odds of hitting each
  milestone's target date, and each task's criticality index (the share of futures where it was critical).
- Suggestions: code tries crashing (shortening) each critical task and fast-tracking (overlapping) each
  critical link, and ranks them by how much they pull the finish in.
"""
from __future__ import annotations

import bisect
import copy
import math
import random
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

EPS = 1e-6
LINK_TYPES = ("FS", "SS", "FF", "SF")


# ----------------------------------------------------------------------------- model


@dataclass
class Link:
    pred: str
    type: str = "FS"
    lag: float = 0.0

    def to_dict(self) -> dict:
        return {"pred": self.pred, "type": self.type, "lag": self.lag}


@dataclass
class Task:
    id: str
    name: str
    phase: str = ""
    duration: float = 1.0  # most likely, working days
    optimistic: Optional[float] = None
    pessimistic: Optional[float] = None
    preds: List[Link] = field(default_factory=list)
    owner: str = ""
    milestone: bool = False
    done_pct: float = 0.0
    actual_start: Optional[date] = None
    actual_finish: Optional[date] = None
    target: Optional[date] = None  # a milestone's committed date
    baseline_finish: Optional[date] = None
    notes: str = ""
    basis: str = ""  # the words in the brief this task came from (plans made from a brief)

    @property
    def low(self) -> float:
        if self.milestone:
            return 0.0
        return max(0.0, self.optimistic if self.optimistic is not None else round(self.duration * 0.8, 1))

    @property
    def high(self) -> float:
        if self.milestone:
            return 0.0
        return max(self.duration, self.pessimistic if self.pessimistic is not None else round(self.duration * 1.5, 1))

    @property
    def done(self) -> bool:
        return self.done_pct >= 100

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "phase": self.phase, "duration": self.duration, "optimistic": self.low,
                "pessimistic": self.high, "preds": [l.to_dict() for l in self.preds], "owner": self.owner, "milestone": self.milestone,
                "done_pct": self.done_pct, "actual_start": iso(self.actual_start), "actual_finish": iso(self.actual_finish),
                "target": iso(self.target), "baseline_finish": iso(self.baseline_finish), "notes": self.notes, "basis": self.basis}


@dataclass
class Project:
    id: str
    name: str
    client: str = ""
    start: date = date(2026, 1, 5)
    status_date: Optional[date] = None
    tasks: List[Task] = field(default_factory=list)
    holidays: List[date] = field(default_factory=list)
    description: str = ""
    source: str = ""
    manager: str = ""

    def task(self, tid: str) -> Optional[Task]:
        return next((t for t in self.tasks if t.id == tid), None)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "client": self.client, "start": self.start.isoformat(),
                "status_date": iso(self.status_date), "holidays": [h.isoformat() for h in self.holidays],
                "description": self.description, "source": self.source, "manager": self.manager,
                "tasks": [t.to_dict() for t in self.tasks]}


def iso(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


def parse_date(v) -> Optional[date]:
    if not v:
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def _num(v, default: Optional[float] = None) -> Optional[float]:
    if v is None or v == "":
        return default
    try:
        result = float(v)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(result):
        raise ValueError("Schedule numbers must be finite.")
    return result


def project_from_dict(d: dict) -> Project:
    if not isinstance(d, dict) or not isinstance(d.get("tasks"), list):
        raise ValueError("A plan needs a tasks list.")
    tasks = []
    for t in d.get("tasks") or []:
        if not isinstance(t, dict) or not t.get("id"):
            raise ValueError("Each task needs an id.")
        links = []
        for l in t.get("preds") or []:
            if isinstance(l, str):
                links.append(Link(l))
            else:
                typ = str(l.get("type") or "FS").upper()
                links.append(Link(str(l.get("pred")), typ if typ in LINK_TYPES else "FS", _num(l.get("lag"), 0.0) or 0.0))
        ms = bool(t.get("milestone"))
        dur = 0.0 if ms else max(0.0, _num(t.get("duration"), 1.0) or 0.0)
        tasks.append(Task(id=str(t["id"]), name=str(t.get("name") or t["id"]), phase=str(t.get("phase") or ""), duration=dur,
                          optimistic=_num(t.get("optimistic")), pessimistic=_num(t.get("pessimistic")), preds=links,
                          owner=str(t.get("owner") or ""), milestone=ms, done_pct=max(0.0, min(100.0, _num(t.get("done_pct"), 0.0) or 0.0)),
                          actual_start=parse_date(t.get("actual_start")), actual_finish=parse_date(t.get("actual_finish")),
                          target=parse_date(t.get("target")), baseline_finish=parse_date(t.get("baseline_finish")),
                          notes=str(t.get("notes") or ""), basis=str(t.get("basis") or "")))
    return Project(id=str(d.get("id") or "plan"), name=str(d.get("name") or "Untitled plan"), client=str(d.get("client") or ""),
                   start=parse_date(d.get("start")) or date.today(), status_date=parse_date(d.get("status_date")), tasks=tasks,
                   holidays=[h for h in (parse_date(x) for x in d.get("holidays") or []) if h], description=str(d.get("description") or ""),
                   source=str(d.get("source") or ""), manager=str(d.get("manager") or ""))


# ----------------------------------------------------------------------------- calendar


class Calendar:
    """Working days from the project start. Day index 0 is the first working day on or after the start."""

    def __init__(self, start: date, holidays: Iterable[date] = (), horizon: int = 2600):
        hol = set(holidays)
        self.days: List[date] = []
        d = start
        while len(self.days) < horizon:
            if d.weekday() < 5 and d not in hol:
                self.days.append(d)
            d += timedelta(days=1)

    def date_at(self, idx: int) -> date:
        idx = max(0, idx)
        if idx < len(self.days):
            return self.days[idx]
        return self.days[-1] + timedelta(days=int((idx - len(self.days) + 1) * 7 / 5))

    def index_on_or_before(self, d: date) -> int:
        """Index of the last working day on or before d (-1 if d is before the start)."""
        return bisect.bisect_right(self.days, d) - 1

    def index_on_or_after(self, d: date) -> int:
        return bisect.bisect_left(self.days, d)

    def start_date(self, es: float) -> date:
        return self.date_at(int(math.floor(es + EPS)))

    def finish_date(self, es: float, ef: float) -> date:
        """The working day a task finishes on. A milestone sits on the day its predecessor finishes."""
        if ef - es > EPS:
            return self.date_at(int(math.ceil(ef - EPS)) - 1)
        return self.date_at(max(0, int(math.ceil(es - EPS)) - 1))

    def finish_index(self, es: float, ef: float) -> int:
        if ef - es > EPS:
            return int(math.ceil(ef - EPS)) - 1
        return max(0, int(math.ceil(es - EPS)) - 1)


# ----------------------------------------------------------------------------- network


class PlanError(ValueError):
    pass


def check_network(p: Project) -> List[str]:
    """Problems that stop the maths: duplicate ids, links to unknown tasks, loops."""
    out = []
    ids = [t.id for t in p.tasks]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        out.append("Duplicate task ids: " + ", ".join(dup))
    known = set(ids)
    for t in p.tasks:
        for l in t.preds:
            if l.pred not in known:
                out.append(f"{t.id} depends on {l.pred}, which is not in the plan.")
            if l.pred == t.id:
                out.append(f"{t.id} depends on itself.")
    if not out:
        try:
            topo_order(p)
        except PlanError as exc:
            out.append(str(exc))
    return out


def topo_order(p: Project) -> List[int]:
    idx = {t.id: i for i, t in enumerate(p.tasks)}
    indeg = [0] * len(p.tasks)
    succ: List[List[int]] = [[] for _ in p.tasks]
    for i, t in enumerate(p.tasks):
        for l in t.preds:
            if l.pred in idx:
                indeg[i] += 1
                succ[idx[l.pred]].append(i)
    ready = [i for i, n in enumerate(indeg) if n == 0]
    order: List[int] = []
    while ready:
        i = ready.pop(0)
        order.append(i)
        for j in succ[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
    if len(order) != len(p.tasks):
        stuck = [p.tasks[i].id for i, n in enumerate(indeg) if n > 0]
        raise PlanError("These tasks form a dependency loop: " + ", ".join(stuck[:12]))
    return order


class Network:
    """Pre-computed structure for fast repeated passes (the Monte Carlo runs thousands)."""

    def __init__(self, p: Project):
        self.p = p
        self.cal = Calendar(p.start, p.holidays)
        self.order = topo_order(p)
        idx = {t.id: i for i, t in enumerate(p.tasks)}
        self.idx = idx
        self.preds: List[List[Tuple[int, str, float]]] = [[(idx[l.pred], l.type, l.lag) for l in t.preds if l.pred in idx] for t in p.tasks]
        self.succs: List[List[Tuple[int, str, float]]] = [[] for _ in p.tasks]
        for j, pl in enumerate(self.preds):
            for i, typ, lag in pl:
                self.succs[i].append((j, typ, lag))
        self.status = 0.0
        if p.status_date:
            self.status = float(max(0, self.cal.index_on_or_after(p.status_date)))
        self.fixed: List[Optional[Tuple[float, float]]] = []
        self.started: List[Optional[float]] = []
        for t in p.tasks:
            st = float(self.cal.index_on_or_after(t.actual_start)) if t.actual_start else None
            if t.done:
                es = st if st is not None else None
                ef = float(self.cal.index_on_or_before(t.actual_finish) + 1) if t.actual_finish else None
                self.fixed.append((es, ef) if es is not None and ef is not None else None)
            else:
                self.fixed.append(None)
            self.started.append(st if (st is not None and not t.done) else None)

    def forward(self, dur: List[float]) -> Tuple[List[float], List[float]]:
        n = len(dur)
        es, ef = [0.0] * n, [0.0] * n
        tasks = self.p.tasks
        for j in self.order:
            fx = self.fixed[j]
            if fx is not None:
                es[j], ef[j] = fx
                continue
            d = dur[j]
            t = tasks[j]
            if t.done:  # finished without actual dates: plan it from its links, never later than today
                s = 0.0
                for i, typ, lag in self.preds[j]:
                    s = max(s, _constraint(typ, lag, es[i], ef[i], d))
                es[j], ef[j] = s, s + d
                continue
            if self.started[j] is not None:
                es[j] = self.started[j]
                ef[j] = max(self.status, es[j]) + d * (1 - t.done_pct / 100.0)
                continue
            s = self.status
            for i, typ, lag in self.preds[j]:
                v = _constraint(typ, lag, es[i], ef[i], d)
                if v > s:
                    s = v
            es[j], ef[j] = s, s + d
        return es, ef

    def backward(self, es: List[float], ef: List[float], finish: float) -> Tuple[List[float], List[float]]:
        n = len(es)
        ls, lf = [0.0] * n, [0.0] * n
        for i in reversed(self.order):
            span = ef[i] - es[i]
            best = finish
            for j, typ, lag in self.succs[i]:
                if typ == "FS":
                    v = ls[j] - lag
                elif typ == "SS":
                    v = ls[j] - lag + span
                elif typ == "FF":
                    v = lf[j] - lag
                else:  # SF
                    v = lf[j] - lag + span
                if v < best:
                    best = v
            lf[i] = best
            ls[i] = best - span
        return ls, lf


def _constraint(typ: str, lag: float, es_p: float, ef_p: float, d: float) -> float:
    if typ == "FS":
        return ef_p + lag
    if typ == "SS":
        return es_p + lag
    if typ == "FF":
        return ef_p + lag - d
    return es_p + lag - d  # SF


# ----------------------------------------------------------------------------- deterministic schedule


@dataclass
class Row:
    id: str
    es: float
    ef: float
    ls: float
    lf: float
    tf: float
    ff: float
    critical: bool
    start: date
    finish: date
    late_finish: date


@dataclass
class Schedule:
    project: Project
    rows: Dict[str, Row]
    finish: float
    finish_date: date
    critical_path: List[str]
    cal: Calendar


def compute(p: Project, net: Optional[Network] = None) -> Schedule:
    problems = check_network(p)
    if problems:
        raise PlanError(problems[0])
    net = net or Network(p)
    dur = [0.0 if t.milestone else t.duration for t in p.tasks]
    es, ef = net.forward(dur)
    finish = max(ef) if ef else 0.0
    ls, lf = net.backward(es, ef, finish)
    rows: Dict[str, Row] = {}
    for i, t in enumerate(p.tasks):
        tf = round(ls[i] - es[i], 3)
        ffs = [((es[j] if typ in ("FS", "SS") else ef[j]) - lag - (ef[i] if typ in ("FS", "FF") else es[i])) for j, typ, lag in net.succs[i]]
        ff = round(min(ffs) if ffs else finish - ef[i], 3)
        crit = (not t.done) and tf <= EPS
        rows[t.id] = Row(t.id, es[i], ef[i], ls[i], lf[i], max(0.0, tf), max(0.0, ff), crit, net.cal.start_date(es[i]),
                         net.cal.finish_date(es[i], ef[i]), net.cal.finish_date(ls[i], lf[i]))
    path = [t.id for t in sorted(p.tasks, key=lambda t: (rows[t.id].es, rows[t.id].ef)) if rows[t.id].critical]
    return Schedule(p, rows, finish, net.cal.finish_date(0.0 if not p.tasks else min(es), finish) if p.tasks else p.start, path, net.cal)


def working_days_between(cal: Calendar, a: date, b: date) -> int:
    """Signed working days from a to b (positive when b is later)."""
    return cal.index_on_or_before(b) - cal.index_on_or_before(a)


# ----------------------------------------------------------------------------- Monte Carlo


def pert(rnd: random.Random, a: float, m: float, b: float) -> float:
    if b - a <= EPS:
        return m
    m = min(max(m, a), b)
    alpha = 1 + 4 * (m - a) / (b - a)
    beta = 1 + 4 * (b - m) / (b - a)
    return a + (b - a) * rnd.betavariate(alpha, beta)


@dataclass
class Forecast:
    n: int
    finish_p50: date
    finish_p85: date
    finish_p95: date
    milestones: Dict[str, dict]
    criticality: Dict[str, float]
    histogram: List[Tuple[str, float]]
    finish_odds: Optional[float] = None


def seed_for(p: Project) -> int:
    return zlib.crc32(p.id.encode("utf-8"))


def _pct(sorted_vals: List[float], q: float) -> float:
    return sorted_vals[min(len(sorted_vals) - 1, int(q * len(sorted_vals)))]


def monte_carlo(p: Project, n: int = 2000, seed: Optional[int] = None, net: Optional[Network] = None) -> Forecast:
    net = net or Network(p)
    rnd = random.Random(seed_for(p) if seed is None else seed)
    tasks = p.tasks
    lows = [t.low for t in tasks]
    mids = [0.0 if t.milestone else t.duration for t in tasks]
    highs = [t.high for t in tasks]
    sample = [i for i, t in enumerate(tasks) if not t.done and not t.milestone]
    ms_idx = [i for i, t in enumerate(tasks) if t.milestone]
    finishes: List[float] = []
    ms_fin: Dict[int, List[float]] = {i: [] for i in ms_idx}
    crit_count = [0] * len(tasks)
    dur = list(mids)
    for _ in range(n):
        for i in sample:
            dur[i] = pert(rnd, lows[i], mids[i], highs[i])
        es, ef = net.forward(dur)
        fin = max(ef)
        finishes.append(fin)
        for i in ms_idx:
            ms_fin[i].append(ef[i])
        ls, _ = net.backward(es, ef, fin)
        for i in range(len(tasks)):
            if ls[i] - es[i] <= EPS and not tasks[i].done:
                crit_count[i] += 1
    cal = net.cal
    fs = sorted(finishes)

    def fdate(v: float) -> date:
        return cal.date_at(int(math.ceil(v - EPS)) - 1)

    milestones = {}
    for i in ms_idx:
        t = tasks[i]
        vals = sorted(ms_fin[i])
        tgt_odds = None
        if t.target:
            tgt = cal.index_on_or_before(t.target)
            tgt_odds = sum(1 for v in vals if v <= tgt + 1 + EPS) / len(vals)
        milestones[t.id] = {"p50": fdate(_pct(vals, 0.50)), "p85": fdate(_pct(vals, 0.85)), "p95": fdate(_pct(vals, 0.95)),
                            "odds": tgt_odds}
    hist: Dict[date, int] = {}
    for v in finishes:
        d = fdate(v)
        wk = d - timedelta(days=d.weekday())
        hist[wk] = hist.get(wk, 0) + 1
    histogram = [(k.isoformat(), c / n) for k, c in sorted(hist.items())]
    return Forecast(n, fdate(_pct(fs, 0.50)), fdate(_pct(fs, 0.85)), fdate(_pct(fs, 0.95)), milestones,
                    {t.id: crit_count[i] / n for i, t in enumerate(tasks)}, histogram)


# ----------------------------------------------------------------------------- what-ifs


EDIT_OPS = ("duration", "add_link", "remove_link", "link", "start", "progress", "add_task")


def apply_edits(p: Project, edits: List[dict]) -> Project:
    """A copy of the plan with the edits applied. Raises PlanError with a plain message on a bad edit."""
    q = copy.deepcopy(p)
    for e in edits:
        op = e.get("op")
        if op not in EDIT_OPS:
            raise PlanError(f"Unknown edit '{op}'.")
        if op == "start":
            d = parse_date(e.get("date"))
            if not d:
                raise PlanError("start needs a date like 2027-01-11.")
            q.start = d
            continue
        if op == "add_task":
            tid = str(e.get("id") or f"T{len(q.tasks) + 1}")
            if q.task(tid):
                raise PlanError(f"There is already a task {tid}.")
            dur = _num(e.get("duration"), 5.0) or 0.0
            q.tasks.append(Task(id=tid, name=str(e.get("name") or "New task")[:120], phase=str(e.get("phase") or ""), duration=dur,
                                preds=[Link(str(x)) for x in e.get("preds") or []], owner=str(e.get("owner") or ""), milestone=dur == 0))
            continue
        t = q.task(str(e.get("task") or ""))
        if t is None:
            raise PlanError(f"No task '{e.get('task')}' in this plan.")
        if op == "duration":
            v = _num(e.get("value"))
            if v is None or v < 0 or v > 1000:
                raise PlanError("Duration must be between 0 and 1000 working days.")
            if t.milestone and v > 0:
                raise PlanError(f"{t.id} is a milestone; it has no duration.")
            ratio = v / t.duration if t.duration else 1.0
            low, high = t.low, t.high
            t.duration = v
            t.optimistic = _num(e.get("optimistic"), round(low * ratio, 1))
            t.pessimistic = _num(e.get("pessimistic"), round(high * ratio, 1))
            if t.optimistic > v:
                t.optimistic = v
            if t.pessimistic < v:
                t.pessimistic = v
        elif op == "progress":
            v = _num(e.get("value"))
            if v is None or not 0 <= v <= 100:
                raise PlanError("Progress must be 0 to 100.")
            t.done_pct = v
        elif op in ("add_link", "link"):
            pred = str(e.get("pred") or "")
            if not q.task(pred):
                raise PlanError(f"No task '{pred}' in this plan.")
            typ = str(e.get("type") or "FS").upper()
            if typ not in LINK_TYPES:
                raise PlanError("Link type must be FS, SS, FF or SF.")
            lag = _num(e.get("lag"), 0.0) or 0.0
            existing = next((l for l in t.preds if l.pred == pred), None)
            if existing:
                existing.type, existing.lag = typ, lag
            else:
                t.preds.append(Link(pred, typ, lag))
        elif op == "remove_link":
            pred = str(e.get("pred") or "")
            before = len(t.preds)
            t.preds = [l for l in t.preds if l.pred != pred]
            if len(t.preds) == before:
                raise PlanError(f"{t.id} does not depend on {pred}.")
    problems = check_network(q)
    if problems:
        raise PlanError(problems[0])
    return q


def describe_edit(p: Project, e: dict) -> str:
    op = e.get("op")
    t = p.task(str(e.get("task") or ""))
    name = f"{t.id} {t.name}" if t else str(e.get("task"))
    if op == "duration":
        return f"{name}: {(t.duration if t else '?'):g} -> {float(e.get('value')):g} days"
    if op in ("add_link", "link"):
        lag = float(e.get("lag") or 0)
        return f"{name} now waits on {e.get('pred')} ({e.get('type', 'FS')}{'+' if lag >= 0 else ''}{lag:g}d)" if lag else f"{name} now waits on {e.get('pred')} ({e.get('type', 'FS')})"
    if op == "remove_link":
        return f"{name} no longer waits on {e.get('pred')}"
    if op == "start":
        return f"Project start moved to {e.get('date')}"
    if op == "progress":
        return f"{name}: progress set to {float(e.get('value')):g}%"
    if op == "add_task":
        return f"New task {e.get('id')}: {e.get('name')}"
    return str(op)


def suggestions(p: Project, sched: Schedule, n: int = 600, top: int = 6) -> List[dict]:
    """Code-generated recovery options on the critical path, ranked by working days saved, each Monte-Carlo checked."""
    cands: List[Tuple[float, dict]] = []
    base = sched.finish
    crit = [p.task(tid) for tid in sched.critical_path]
    crit = [t for t in crit if t and not t.milestone and not t.done]
    for t in crit:
        if t.duration >= 3 and t.high - t.low > EPS:  # fixed-length work (hypercare, a notice period) cannot be crashed
            new = max(1.0, round(t.duration * 0.75))
            edit = [{"op": "duration", "task": t.id, "value": new}]
            cands.append((0, {"id": f"crash-{t.id}", "kind": "crash", "title": f"Shorten {t.id} {t.name} from {t.duration:g} to {new:g} days",
                              "how": "Add a second person or cut that task's scope.", "edits": edit}))
    crit_ids = {t.id for t in crit}
    for t in crit:
        for l in t.preds:
            pt = p.task(l.pred)
            if l.type == "FS" and l.pred in crit_ids and pt and pt.duration >= 4 and not pt.milestone:
                lag = float(math.ceil(pt.duration / 2))
                edit = [{"op": "link", "task": t.id, "pred": l.pred, "type": "SS", "lag": lag}]
                cands.append((0, {"id": f"fast-{l.pred}-{t.id}", "kind": "fast_track",
                                  "title": f"Start {t.id} {t.name} when {l.pred} is half done", "how": f"Overlap the two: {t.id} starts {lag:g} days after {l.pred} starts, instead of after it finishes.",
                                  "edits": edit}))
    scored = []
    for _, c in cands:
        try:
            q = apply_edits(p, c["edits"])
            s2 = compute(q)
        except PlanError:
            continue
        saved = round(base - s2.finish, 1)
        if saved > EPS:
            c["days_saved"] = saved
            c["new_finish"] = s2.finish_date.isoformat()
            c["_plan"] = q
            scored.append(c)
    scored.sort(key=lambda c: (-c["days_saved"], c["id"]))
    out = []
    for c in scored[:top]:
        q = c.pop("_plan")
        fc = monte_carlo(q, n)
        c["p85"] = fc.finish_p85.isoformat()
        out.append(c)
    for c in scored[top:]:
        c.pop("_plan", None)
    return out
