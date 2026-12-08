"""The scheduler. All scheduling is done here, in code; Claude never places a block.

For each person: working hours minus lunch minus busy calendar events gives free time (15-minute grid). Tasks are
placed in priority order (ASAP first, then earliest deadline, then priority), respecting "not before" dates and
dependencies, in chunks between the minimum and maximum block length. A task whose last chunk ends after its
deadline is late; one that finishes with less than half a working day to spare is at risk; one that does not fit in
the planning horizon is unscheduled.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple

from .store import Store, parse_day, parse_dt

GRID = 15
Interval = List[datetime]  # [start, end]


def _t(hhmm: str) -> time:
    h, m = (hhmm or "09:00").split(":")
    return time(int(h), int(m))


def round_up(dt: datetime) -> datetime:
    extra = (-dt.minute) % GRID
    return (dt + timedelta(minutes=extra)).replace(second=0, microsecond=0)


def hours_of(store: Store, p: dict) -> Tuple[time, time, time, time, List[int]]:
    s = store.data["settings"]
    return (_t(p.get("work_start") or s["work_start"]), _t(p.get("work_end") or s["work_end"]), _t(s["lunch_start"]), _t(s["lunch_end"]),
            p.get("days") or [0, 1, 2, 3, 4])


def working_windows(store: Store, p: dict, start: datetime, days: int) -> List[Interval]:
    ws, we, ls, le, wd = hours_of(store, p)
    out: List[Interval] = []
    for n in range(days + 1):
        d = start.date() + timedelta(days=n)
        if d.weekday() not in wd:
            continue
        for a, b in ((ws, ls), (le, we)) if ws < ls < le < we else ((ws, we),):
            s, e = datetime.combine(d, a), datetime.combine(d, b)
            s = max(s, start)
            if e > s:
                out.append([s, e])
    return out


def subtract(free: List[Interval], busy: List[Tuple[datetime, datetime]]) -> List[Interval]:
    for bs, be in busy:
        nxt: List[Interval] = []
        for s, e in free:
            if be <= s or bs >= e:
                nxt.append([s, e])
                continue
            if bs > s:
                nxt.append([s, bs])
            if be < e:
                nxt.append([be, e])
        free = nxt
    return [iv for iv in free if (iv[1] - iv[0]).total_seconds() >= GRID * 60]


def busy_of(store: Store, pid: str) -> List[Tuple[datetime, datetime]]:
    out = []
    for ev in store.data["events"]:
        if ev["person"] == pid and ev.get("busy", True):
            s, e = parse_dt(ev["start"]), parse_dt(ev["end"])
            if s and e:
                out.append((s, e))
    return sorted(out)


def _wm(store: Store, p: dict, a: datetime, b: datetime) -> int:
    total = 0
    for s, e in working_windows(store, p, a, (b.date() - a.date()).days + 1):
        e2 = min(e, b)
        if e2 > s:
            total += int((e2 - s).total_seconds() // 60)
    return total


def deadline_end(store: Store, p: dict, deadline: Optional[str]) -> Optional[datetime]:
    d = parse_day(deadline)
    if d is None:
        return None
    return datetime.combine(d, hours_of(store, p)[1])


def order(store: Store, tasks: List[dict]) -> Tuple[List[dict], List[str]]:
    """Dependency-respecting order; among ready tasks: ASAP first, then earliest deadline, then priority."""
    by_id = {t["id"]: t for t in tasks}
    done = {t["id"] for t in store.tasks if t["status"] == "done"}
    placed: List[dict] = []
    seen = set()
    key = lambda t: (0 if t["priority"] == 1 else 1, t.get("deadline") or "9999-12-31", t["priority"], t.get("created", ""), t["id"])  # noqa: E731
    remaining = sorted(tasks, key=key)
    while remaining:
        ready = [t for t in remaining if all(d in done or d in seen or d not in by_id for d in t.get("depends_on", []))]
        if not ready:
            break
        nxt = ready[0]
        placed.append(nxt)
        seen.add(nxt["id"])
        remaining.remove(nxt)
    return placed + remaining, [t["id"] for t in remaining]


def plan(store: Store, now: Optional[datetime] = None) -> dict:
    now = round_up(now or store.now())
    s = store.data["settings"]
    horizon = int(s["horizon_days"])
    mn, mx = int(s["min_block"]), int(s["max_block"])
    people = {p["id"]: p for p in store.data["people"]}
    free: Dict[str, List[Interval]] = {pid: subtract(working_windows(store, p, now, horizon), busy_of(store, pid)) for pid, p in people.items()}
    capacity = {pid: sum(int((e - s_).total_seconds() // 60) for s_, e in iv) for pid, iv in free.items()}
    open_tasks = [t for t in store.tasks if t["status"] == "open" and t["assignee"] in people and t["estimate_min"] - t.get("done_min", 0) > 0]
    ordered, cyclic = order(store, open_tasks)
    open_ids = {t["id"] for t in open_tasks}
    blocks: List[dict] = []
    info: Dict[str, dict] = {}
    end_of: Dict[str, datetime] = {}
    for t in ordered:
        p = people[t["assignee"]]
        remaining = t["estimate_min"] - t.get("done_min", 0)
        not_before = now
        if parse_day(t.get("earliest")):
            not_before = max(not_before, datetime.combine(parse_day(t["earliest"]), time(0, 0)))
        for d in t.get("depends_on", []):
            if d in end_of:
                not_before = max(not_before, end_of[d])
        mine: List[Tuple[datetime, datetime]] = []
        blocked = any(d in open_ids and (d not in info or info[d]["unplaced_min"] > 0) for d in t.get("depends_on", []))
        ivs = [] if blocked else free[p["id"]]
        k = 0
        while remaining > 0 and k < len(ivs):
            a, b = ivs[k]
            st = max(a, not_before)
            avail = int((b - st).total_seconds() // 60) if b > st else 0
            if avail < min(mn, remaining):
                k += 1
                continue
            chunk = min(remaining, mx, avail)
            leftover = remaining - chunk
            if 0 < leftover < mn:  # never leave a sliver smaller than the minimum block
                if avail >= remaining and remaining <= mx + mn:
                    chunk = remaining
                elif chunk - (mn - leftover) >= mn:
                    chunk -= mn - leftover
            en = st + timedelta(minutes=chunk)
            mine.append((st, en))
            remaining -= chunk
            # cut the interval
            pieces = []
            if st > a:
                pieces.append([a, st])
            if en < b:
                pieces.append([en, b])
            ivs[k:k + 1] = pieces
            k += 1 if st > a else 0
        for a, b in mine:
            blocks.append({"task": t["id"], "person": p["id"], "start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes"),
                           "minutes": int((b - a).total_seconds() // 60)})
        dl = deadline_end(store, p, t.get("deadline"))
        end = mine[-1][1] if mine else None
        if end:
            end_of[t["id"]] = end
        if remaining > 0:
            status = "unscheduled"
        elif dl and end > dl:
            status = "late"
        elif dl and _wm(store, p, end, dl) < 240:
            status = "at_risk"
        else:
            status = "on_track"
        info[t["id"]] = {"status": status, "start": mine[0][0].isoformat(timespec="minutes") if mine else None,
                         "end": end.isoformat(timespec="minutes") if end else None, "blocks": len(mine), "unplaced_min": max(0, remaining),
                         "slack_min": (_wm(store, p, end, dl) if end <= dl else -_wm(store, p, dl, end)) if (dl and end) else None,
                         "dependency_loop": t["id"] in cyclic}
    week_end = datetime.combine(now.date() + timedelta(days=(4 - now.weekday()) % 7), time(23, 59))
    ppl = {}
    for pid, p in people.items():
        wk_cap = sum(int((min(e, week_end) - s_).total_seconds() // 60) for s_, e in subtract(working_windows(store, p, now, horizon), busy_of(store, pid))
                     if s_ < week_end and min(e, week_end) > s_)
        wk_tasks = sum(int((min(parse_dt(b["end"]), week_end) - parse_dt(b["start"])).total_seconds() // 60) for b in blocks
                       if b["person"] == pid and parse_dt(b["start"]) < week_end)
        meet = sum(int((min(e, week_end) - max(s_, now)).total_seconds() // 60) for s_, e in busy_of(store, pid) if s_ < week_end and e > now)
        ppl[pid] = {"id": pid, "name": p["name"], "week_free_before": wk_cap, "week_task_min": wk_tasks, "week_meeting_min": max(0, meet),
                    "week_load_pct": round(100 * wk_tasks / wk_cap) if wk_cap else 0, "horizon_capacity_min": capacity[pid],
                    "late": sum(1 for t in open_tasks if t["assignee"] == pid and info.get(t["id"], {}).get("status") in ("late", "unscheduled")),
                    "at_risk": sum(1 for t in open_tasks if t["assignee"] == pid and info.get(t["id"], {}).get("status") == "at_risk")}
    counts: Dict[str, int] = {}
    for v in info.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    return {"generated": now.isoformat(timespec="minutes"), "horizon_days": horizon, "blocks": sorted(blocks, key=lambda b: (b["start"], b["person"])),
            "tasks": info, "people": ppl, "counts": counts}


def diff(old: Optional[dict], new: dict) -> dict:
    """What a replan changed: tasks that moved, and status changes (newly at risk or back on track)."""
    if not old:
        return {"moved": [], "status_changes": []}
    moved, changes = [], []
    for tid, n in new["tasks"].items():
        o = old["tasks"].get(tid)
        if o is None:
            changes.append({"task": tid, "from": None, "to": n["status"]})
            continue
        if o.get("end") != n.get("end") or o.get("start") != n.get("start"):
            moved.append({"task": tid, "old_end": o.get("end"), "new_end": n.get("end")})
        if o["status"] != n["status"]:
            changes.append({"task": tid, "from": o["status"], "to": n["status"]})
    for tid in old["tasks"]:
        if tid not in new["tasks"]:
            changes.append({"task": tid, "from": old["tasks"][tid]["status"], "to": "done or removed"})
    return {"moved": moved, "status_changes": changes}
