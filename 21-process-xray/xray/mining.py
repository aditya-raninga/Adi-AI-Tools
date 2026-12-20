"""Process mining, computed in code. Standard library only.

Input: an event log (case id, activity, timestamp, resource, case attributes). For ticket systems an event is
"the ticket entered this status", so the time an activity takes is the time until the case's next event.

Output (analyse()):
- summary         cases, events, median and P90 throughput, rework and conformance rates
- activities      frequency, median/P90 time spent, share of all time (the bottleneck view)
- edges           the directly-follows graph: a->b counts, median/P90 transition time, backward (rework) flag
- variants        distinct paths through the process, how many cases follow each, how long they take
- rework          loops (backward transitions) and how many cases repeat a step
- conformance     each case checked against the intended flow: fitness and every deviation type with examples
- drivers         which client / type / priority is over-represented in slow, rework or non-conforming cases
- cases           one row per case for the case explorer
"""
from __future__ import annotations

import csv
import io
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

START, END = "__start__", "__end__"
ATTRS = ("client", "type", "priority", "team")


@dataclass
class Event:
    case: str
    activity: str
    ts: datetime
    resource: str = ""


@dataclass
class Case:
    id: str
    events: List[Event] = field(default_factory=list)
    attrs: Dict[str, str] = field(default_factory=dict)
    summary: str = ""

    @property
    def trace(self) -> List[str]:
        return [e.activity for e in self.events]


@dataclass
class EventLog:
    cases: Dict[str, Case] = field(default_factory=dict)
    source: str = ""

    def add(self, case: str, activity: str, ts: datetime, resource: str = "", attrs: Optional[Dict[str, str]] = None,
            summary: str = "") -> None:
        c = self.cases.get(case)
        if c is None:
            c = self.cases[case] = Case(case)
        c.events.append(Event(case, activity, ts, resource))
        for k, v in (attrs or {}).items():
            if v and not c.attrs.get(k):
                c.attrs[k] = v
        if summary and not c.summary:
            c.summary = summary

    def finish(self) -> "EventLog":
        for c in self.cases.values():
            c.events.sort(key=lambda e: e.ts)
            # collapse immediate repeats (a status "changed" to itself)
            out: List[Event] = []
            for e in c.events:
                if out and out[-1].activity == e.activity:
                    continue
                out.append(e)
            c.events = out
        self.cases = {k: v for k, v in sorted(self.cases.items()) if v.events}
        return self

    @property
    def n_events(self) -> int:
        return sum(len(c.events) for c in self.cases.values())


# ----------------------------------------------------------------------------- loading


def parse_ts(value: str) -> Optional[datetime]:
    v = (value or "").strip()
    if not v:
        return None
    v = v.replace("Z", "+00:00")
    if len(v) >= 5 and v[-5] in "+-" and v[-3] != ":" and v[-4:].isdigit():  # Jira style +0000
        v = v[:-2] + ":" + v[-2:]
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M"):
        try:
            dt = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
        except ValueError:
            continue
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


CSV_ALIASES = {
    "case": ("case_id", "case", "caseid", "ticket", "issue", "issue_key", "key", "id"),
    "activity": ("activity", "status", "step", "event", "to_status"),
    "ts": ("timestamp", "time", "date", "changed_at", "created", "when"),
    "resource": ("resource", "user", "assignee", "who", "author"),
    "summary": ("summary", "title", "name_of_ticket"),
}


def from_csv(text: str, source: str = "csv") -> Tuple[EventLog, List[str]]:
    """CSV with a header row. Needs a case id, an activity and a timestamp column; other columns become case attributes."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    headers = {h.strip().lower(): h for h in (reader.fieldnames or [])}
    cols = {}
    for role, names in CSV_ALIASES.items():
        cols[role] = next((headers[n] for n in names if n in headers), None)
    missing = [r for r in ("case", "activity", "ts") if not cols[r]]
    if missing:
        raise ValueError("The CSV needs columns for " + ", ".join({"case": "case_id", "activity": "activity", "ts": "timestamp"}[m] for m in missing)
                         + ". Download the template to see the format.")
    used = {v for v in cols.values() if v}
    extra = [h for h in (reader.fieldnames or []) if h not in used]
    log, skipped = EventLog(source=source), []
    for i, row in enumerate(reader, start=2):
        ts = parse_ts(row.get(cols["ts"]) or "")
        case, act = (row.get(cols["case"]) or "").strip(), (row.get(cols["activity"]) or "").strip()
        if not case or not act or ts is None:
            skipped.append(f"row {i}")
            continue
        attrs = {h.strip().lower(): (row.get(h) or "").strip() for h in extra}
        log.add(case[:80], act[:60], ts, (row.get(cols["resource"]) or "").strip()[:60] if cols["resource"] else "",
                attrs, (row.get(cols["summary"]) or "").strip()[:300] if cols["summary"] else "")
    if not log.cases:
        raise ValueError("No usable rows: every row needs a case id, an activity and a timestamp.")
    return log.finish(), skipped


# ----------------------------------------------------------------------------- statistics helpers


def hours(a: datetime, b: datetime) -> float:
    return max(0.0, (b - a).total_seconds() / 3600.0)


def med(xs: Sequence[float]) -> float:
    return round(statistics.median(xs), 1) if xs else 0.0


def pct(xs: Sequence[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def days(h: float) -> float:
    return round(h / 24.0, 1)


def rate(n: int, d: int) -> float:
    return round(100.0 * n / d, 1) if d else 0.0


# ----------------------------------------------------------------------------- conformance


@dataclass
class Model:
    flow: List[str]
    optional: List[str] = field(default_factory=list)
    side: List[str] = field(default_factory=list)  # may happen anywhere (e.g. Blocked); ignored for ordering

    @property
    def end(self) -> str:
        return self.flow[-1] if self.flow else ""

    def required(self) -> List[str]:
        return [a for a in self.flow if a not in self.optional]

    def api(self) -> dict:
        return {"flow": self.flow, "optional": self.optional, "side": self.side}


def check_case(trace: List[str], model: Model) -> List[Tuple[str, str]]:
    """Deviations of one case from the intended flow, as (type, detail). Empty = conforming.
    Open cases (not yet at the end step) are judged only on what has happened so far."""
    pos = {a: i for i, a in enumerate(model.flow)}
    out: List[Tuple[str, str]] = []
    seq = [a for a in trace if a not in model.side]
    for a in seq:
        if a not in pos:
            out.append(("unexpected", f"Unexpected step: {a}"))
    seq = [a for a in seq if a in pos]
    if not seq:
        return out
    req = set(model.required())
    if seq[0] != model.flow[0]:
        first_req = next((a for a in model.flow if a in req), model.flow[0])
        if pos[seq[0]] > pos[first_req] and seq[0] != first_req:
            out.append(("wrong_start", f"Started at {seq[0]}"))
    for a, b in zip(seq, seq[1:]):
        if pos[b] < pos[a]:
            out.append(("rework", f"Sent back: {a} -> {b}"))
        elif pos[b] > pos[a] + 1:
            skipped = [x for x in model.flow[pos[a] + 1:pos[b]] if x in req]
            for x in skipped:
                out.append(("skipped", f"Skipped {x}"))
    seen = []
    for d in out:  # one entry per distinct deviation per case
        if d not in seen:
            seen.append(d)
    return seen


# ----------------------------------------------------------------------------- analysis


def filter_log(log: EventLog, filters: Optional[Dict[str, str]] = None) -> EventLog:
    f = {k: v for k, v in (filters or {}).items() if v and v != "all"}
    if not f:
        return log
    out = EventLog(source=log.source)
    for cid, c in log.cases.items():
        ok = True
        for k, v in f.items():
            if k == "since":
                ok = ok and c.events[0].ts.date().isoformat() >= v
            elif k == "until":
                ok = ok and c.events[0].ts.date().isoformat() <= v
            elif k == "variant":
                continue
            else:
                ok = ok and c.attrs.get(k, "") == v
        if ok:
            out.cases[cid] = c
    return out


def time_in_step(c: Case, now: datetime) -> List[Tuple[str, float, bool]]:
    """(activity, hours spent, finished?) for each event; the last open step runs until `now`."""
    out = []
    for i, e in enumerate(c.events):
        if i + 1 < len(c.events):
            out.append((e.activity, hours(e.ts, c.events[i + 1].ts), True))
        else:
            out.append((e.activity, hours(e.ts, now), False))
    return out


def analyse(log: EventLog, model: Model, now: datetime, filters: Optional[Dict[str, str]] = None) -> dict:
    base = filter_log(log, filters)
    variant_filter = (filters or {}).get("variant") or ""
    cases = list(base.cases.values())
    end = model.end

    # variants (computed before a variant filter, so the list stays stable)
    by_trace: Dict[Tuple[str, ...], List[Case]] = defaultdict(list)
    for c in cases:
        by_trace[tuple(c.trace)].append(c)
    ordered = sorted(by_trace.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    variant_of: Dict[str, str] = {}
    variants = []
    for i, (trace, cs) in enumerate(ordered, start=1):
        vid = f"V{i}"
        closed = [c for c in cs if c.events[-1].activity == end]
        for c in cs:
            variant_of[c.id] = vid
        dev = check_case(list(trace), model)
        variants.append({"id": vid, "steps": list(trace), "cases": len(cs), "share": rate(len(cs), len(cases)),
                         "median_days": days(med([hours(c.events[0].ts, c.events[-1].ts) for c in closed])) if closed else None,
                         "closed": len(closed), "conforming": not dev, "deviations": [d[1] for d in dev][:4],
                         "example_cases": [c.id for c in cs[:5]]})
    if variant_filter:
        cases = [c for c in cases if variant_of.get(c.id) == variant_filter]

    # activities and time in step
    act_hours: Dict[str, List[float]] = defaultdict(list)
    act_events: Counter = Counter()
    act_cases: Dict[str, set] = defaultdict(set)
    act_repeat: Dict[str, set] = defaultdict(set)
    act_open: Counter = Counter()
    act_slowest: Dict[str, List[Tuple[float, str]]] = defaultdict(list)
    for c in cases:
        counts = Counter(c.trace)
        for a, n in counts.items():
            act_cases[a].add(c.id)
            if n > 1:
                act_repeat[a].add(c.id)
        for a, h, finished in time_in_step(c, now):
            act_events[a] += 1
            if a == end:
                continue
            if finished:
                act_hours[a].append(h)
                act_slowest[a].append((h, c.id))
            else:
                act_open[a] += 1
    total_hours = sum(sum(v) for v in act_hours.values()) or 1.0
    activities = []
    for a in sorted(act_events, key=lambda x: (model.flow.index(x) if x in model.flow else 99, x)):
        hs = act_hours.get(a, [])
        activities.append({
            "name": a, "events": act_events[a], "cases": len(act_cases[a]), "in_model": a in model.flow or a in model.side,
            "median_hours": med(hs), "median_days": days(med(hs)), "p90_hours": pct(hs, 0.9), "p90_days": days(pct(hs, 0.9)),
            "total_days": days(sum(hs)), "share_of_time": rate(int(round(sum(hs))), int(round(total_hours))) if hs else 0.0,
            "repeat_cases": len(act_repeat.get(a, ())), "repeat_rate": rate(len(act_repeat.get(a, ())), len(act_cases[a])),
            "open_now": act_open[a],
            "slowest_cases": [cid for _, cid in sorted(act_slowest.get(a, []), reverse=True)[:5]],
        })

    # directly-follows graph
    pos = {a: i for i, a in enumerate(model.flow)}
    edge_hours: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    edge_count: Counter = Counter()
    edge_cases: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for c in cases:
        ev = c.events
        pairs = [(START, ev[0].activity, None)] + [(a.activity, b.activity, hours(a.ts, b.ts)) for a, b in zip(ev, ev[1:])]
        if ev[-1].activity == end:
            pairs.append((ev[-1].activity, END, None))
        for a, b, h in pairs:
            edge_count[(a, b)] += 1
            if c.id not in edge_cases[(a, b)]:
                edge_cases[(a, b)].append(c.id)
            if h is not None:
                edge_hours[(a, b)].append(h)
    edges = []
    for (a, b), n in sorted(edge_count.items(), key=lambda kv: (-kv[1], kv[0])):
        hs = edge_hours.get((a, b), [])
        backward = a in pos and b in pos and pos[b] < pos[a]
        ex = _spread(edge_cases[(a, b)], {c.id: c.attrs for c in cases}) if backward else edge_cases[(a, b)]
        edges.append({"from": a, "to": b, "count": n, "cases": len(edge_cases[(a, b)]), "median_hours": med(hs), "median_days": days(med(hs)),
                      "p90_hours": pct(hs, 0.9), "backward": backward, "example_cases": ex[:5]})

    # throughput
    closed = [c for c in cases if c.events[-1].activity == end]
    tp = [hours(c.events[0].ts, c.events[-1].ts) for c in closed]

    # conformance and rework
    case_rows = []
    dev_counter: Counter = Counter()
    dev_type: Dict[str, str] = {}
    dev_cases: Dict[str, List[str]] = defaultdict(list)
    rework_cases = 0
    conforming = 0
    for c in cases:
        dev = check_case(c.trace, model)
        core = [a for a in c.trace if a not in model.side]
        core = [a for i, a in enumerate(core) if i == 0 or core[i - 1] != a]  # Blocked -> back to the same step is not rework
        reworked = any(t == "rework" for t, _ in dev) or len(set(core)) < len(core)
        rework_cases += reworked
        conforming += not dev
        for t, d in dev:
            dev_counter[d] += 1
            dev_type[d] = t
            dev_cases[d].append(c.id)
        is_closed = c.events[-1].activity == end
        case_rows.append({"id": c.id, "client": c.attrs.get("client", ""), "type": c.attrs.get("type", ""),
                          "priority": c.attrs.get("priority", ""), "variant": variant_of.get(c.id, ""), "steps": len(c.events),
                          "start": c.events[0].ts.date().isoformat(), "end": c.events[-1].ts.date().isoformat() if is_closed else "",
                          "days": days(hours(c.events[0].ts, c.events[-1].ts if is_closed else now)), "closed": is_closed,
                          "current": c.events[-1].activity, "conforming": not dev, "rework": reworked,
                          "deviations": [d for _, d in dev]})
    attrs_of = {c.id: c.attrs for c in cases}

    def top_client(ids: List[str]) -> dict:
        cnt = Counter(attrs_of[i].get("client", "") for i in ids if attrs_of[i].get("client"))
        if not cnt:
            return {}
        v, n = cnt.most_common(1)[0]
        return {"client": v, "cases": n, "share": rate(n, len(ids))}

    deviations = [{"detail": d, "type": dev_type[d], "cases": n, "rate": rate(n, len(cases)), "top_client": top_client(dev_cases[d]),
                   "example_cases": _spread(dev_cases[d], attrs_of)[:6]}
                  for d, n in sorted(dev_counter.items(), key=lambda kv: (-kv[1], kv[0]))]
    loops = [{"from": e["from"], "to": e["to"], "count": e["count"], "cases": e["cases"], "rate": rate(e["cases"], len(cases)),
              "median_days": e["median_days"], "example_cases": e["example_cases"]} for e in edges if e["backward"]]

    # slow cases = throughput above the overall P75
    p75 = pct(tp, 0.75)
    slow_ids = {c.id for c in closed if hours(c.events[0].ts, c.events[-1].ts) > p75} if closed else set()
    drivers = _drivers(cases, case_rows, slow_ids, closed)

    # median days per step for each client and type (the heat table)
    matrix = {}
    for attr in ("client", "type"):
        groups: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
        for c in cases:
            v = c.attrs.get(attr, "")
            if not v:
                continue
            for a, h, finished in time_in_step(c, now):
                if finished and a != end:
                    groups[v][a].append(h)
        matrix[attr] = [{"value": v, "cases": sum(1 for c in cases if c.attrs.get(attr) == v),
                         "steps": {a: days(med(hs)) for a, hs in sorted(st.items())}} for v, st in sorted(groups.items())]

    bottlenecks = sorted([a for a in activities if a["median_hours"] > 0], key=lambda a: -a["total_days"])[:6]
    summary = {
        "cases": len(cases), "events": sum(len(c.events) for c in cases), "activities": len(activities),
        "variants": len({variant_of[c.id] for c in cases}), "closed_cases": len(closed), "open_cases": len(cases) - len(closed),
        "median_throughput_days": days(med(tp)), "p90_throughput_days": days(pct(tp, 0.9)), "mean_throughput_days": days(sum(tp) / len(tp)) if tp else 0.0,
        "rework_cases": rework_cases, "rework_rate": rate(rework_cases, len(cases)),
        "conforming_cases": conforming, "conformance_rate": rate(conforming, len(cases)),
        "top_variant_share": variants[0]["share"] if variants else 0.0,
        "first_event": min((c.events[0].ts for c in cases), default=now).date().isoformat(),
        "last_event": max((c.events[-1].ts for c in cases), default=now).date().isoformat(),
    }
    return {"summary": summary, "model": model.api(), "activities": activities, "edges": edges, "variants": variants,
            "loops": loops, "deviations": deviations, "bottlenecks": [b["name"] for b in bottlenecks], "drivers": drivers,
            "step_matrix": matrix, "cases": case_rows, "filters": {k: v for k, v in (filters or {}).items() if v},
            "attributes": {a: sorted({c.attrs.get(a, "") for c in base.cases.values()} - {""}) for a in ATTRS}}


def _spread(ids: List[str], attrs_of: Dict[str, Dict[str, str]]) -> List[str]:
    """Example cases led by the most affected client, so examples show the pattern rather than key order."""
    cnt = Counter(attrs_of[i].get("client", "") for i in ids)
    return sorted(ids, key=lambda i: (-cnt[attrs_of[i].get("client", "")], i))


def _drivers(cases: List[Case], rows: List[dict], slow_ids: set, closed: List[Case]) -> List[dict]:
    """For each attribute value: how much more often its cases are slow, reworked or non-conforming than overall."""
    out = []
    n = len(cases)
    if not n:
        return out
    by_id = {r["id"]: r for r in rows}
    overall = {"rework": rate(sum(r["rework"] for r in rows), n), "nonconforming": rate(sum(not r["conforming"] for r in rows), n),
               "slow": rate(len(slow_ids), len(closed))}
    for attr in ATTRS:
        groups: Dict[str, List[Case]] = defaultdict(list)
        for c in cases:
            v = c.attrs.get(attr, "")
            if v:
                groups[v].append(c)
        for value, cs in groups.items():
            if len(cs) < 8:
                continue
            closed_cs = [c for c in cs if c.id in {x.id for x in closed}]
            vals = {"rework": rate(sum(by_id[c.id]["rework"] for c in cs), len(cs)),
                    "nonconforming": rate(sum(not by_id[c.id]["conforming"] for c in cs), len(cs)),
                    "slow": rate(sum(c.id in slow_ids for c in closed_cs), len(closed_cs))}
            for metric, v in vals.items():
                base = overall[metric]
                if base > 0 and v >= base * 1.5 and v - base >= 10:
                    out.append({"attribute": attr, "value": value, "metric": metric, "rate": v, "overall": base,
                                "lift": round(v / base, 1), "cases": len(cs)})
    out.sort(key=lambda d: (-d["lift"], -d["cases"]))
    return out[:12]


def case_detail(log: EventLog, case_id: str, model: Model, now: datetime) -> Optional[dict]:
    c = log.cases.get(case_id)
    if c is None:
        return None
    steps = []
    for (a, h, finished), e in zip(time_in_step(c, now), c.events):
        steps.append({"activity": a, "at": e.ts.isoformat(timespec="minutes"), "resource": e.resource,
                      "days": days(h) if a != model.end else 0.0, "open": not finished and a != model.end})
    return {"id": c.id, "attrs": c.attrs, "summary": c.summary, "steps": steps, "deviations": [d for _, d in check_case(c.trace, model)]}


def template_csv(log: EventLog, limit: int = 40) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["case_id", "activity", "timestamp", "resource", "client", "type", "priority", "summary"])
    n = 0
    for c in log.cases.values():
        for e in c.events:
            w.writerow([c.id, e.activity, e.ts.isoformat(timespec="minutes"), e.resource, c.attrs.get("client", ""),
                        c.attrs.get("type", ""), c.attrs.get("priority", ""), c.summary])
            n += 1
        if n >= limit:
            break
    return buf.getvalue()


def iter_events(log: EventLog) -> Iterable[Event]:
    for c in log.cases.values():
        yield from c.events
