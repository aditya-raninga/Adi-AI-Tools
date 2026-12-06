"""Everything computed in code: cycle progress and forecast, and the grooming checks (duplicates, missing
acceptance criteria, unestimated, stale, blocked, overdue). Claude only explains and drafts on top of these."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from .config import OPEN_STATUSES
from .store import Store, parse_day

STOP = set("""a an the and or of to for in on at with from by is are be it this that as into via when after before our their your my
we they i not no can cannot should must need needs add new use using page issue fix update make get set""".split())
AC_MARKERS = ("acceptance criteria", "acceptance:", "ac:", "- [ ]", "- [x]", "given ", "done when", "definition of done")
BUG_MARKERS = ("expected", "steps to reproduce", "repro")
DUP_THRESHOLD = 0.4
STALE_DAYS = 5


def points(issue: dict) -> float:
    """Unestimated issues count as one point, so scope never looks smaller than it is."""
    e = issue.get("estimate")
    return float(e) if isinstance(e, (int, float)) else 1.0


def working_days(a: date, b: date) -> int:
    """Weekdays from a (inclusive) to b (inclusive)."""
    if b < a:
        return 0
    n, d = 0, a
    while d <= b:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return n


def _day(ts: Optional[str]) -> Optional[date]:
    return parse_day(ts) if ts else None


def cycle_stats(store: Store, today: date) -> List[dict]:
    """Per cycle: scope, done, started, a daily burn-up, and for the active cycle a forecast from past velocity."""
    cycles = sorted(store.data["cycles"], key=lambda c: c["start"])
    out = []
    for c in cycles:
        start, end = parse_day(c["start"]), parse_day(c["end"])
        items = [i for i in store.issues if i.get("cycle") == c["id"] and i["status"] != "canceled"]
        scope = sum(points(i) for i in items)
        done = [i for i in items if i["status"] == "done"]
        started = [i for i in items if i["status"] in ("in_progress", "in_review")]
        state = "completed" if end < today else ("active" if start <= today else "upcoming")
        series = []
        last = min(end, today)
        d = start
        while d <= last:
            series.append({"day": d.isoformat(), "done": sum(points(i) for i in done if (_day(i.get("completed")) or end) <= d),
                           "scope": sum(points(i) for i in items if (_day(i.get("added_to_cycle")) or start) <= d)})
            d += timedelta(days=1)
        out.append({"id": c["id"], "name": c["name"], "number": c.get("number"), "start": c["start"], "end": c["end"], "state": state,
                    "issues": len(items), "scope": scope, "done": sum(points(i) for i in done), "done_issues": len(done),
                    "started": sum(points(i) for i in started), "unestimated": sum(1 for i in items if i.get("estimate") is None),
                    "series": series})
    past = [x for x in out if x["state"] == "completed"][-3:]
    velocity = round(sum(x["done"] for x in past) / len(past), 1) if past else None
    for x in out:
        x["velocity"] = velocity
        if x["state"] != "active":
            continue
        start, end = parse_day(x["start"]), parse_day(x["end"])
        total_wd = working_days(start, end)
        left_wd = working_days(today, end)
        remaining = x["scope"] - x["done"]
        rate = (velocity / total_wd) if velocity and total_wd else None  # points per working day, from the last cycles
        expected = round(x["done"] + (rate or 0) * left_wd, 1)
        x["forecast"] = {
            "working_days_total": total_wd, "working_days_left": left_wd, "remaining": remaining,
            "points_per_day": round(rate, 2) if rate else None, "expected_done_at_end": min(expected, x["scope"]),
            "expected_pct": round(100 * min(expected, x["scope"]) / x["scope"]) if x["scope"] else 100,
            "spill_points": round(max(0.0, x["scope"] - expected), 1),
            "at_risk": bool(rate) and expected < x["scope"] - 0.01,
            "note": ("No past cycles yet, so there is no velocity to forecast from." if not rate else
                     f"At the last {len(past)} cycles' pace ({velocity:g} points per cycle), about {min(expected, x['scope']):g} of "
                     f"{x['scope']:g} points will be done by {end.strftime('%b')} {end.day}"
                     + (f"; roughly {round(x['scope'] - expected, 1):g} points will spill over." if expected < x["scope"] else ", so it should finish.")),
        }
    return out


def _tokens(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    out = []
    for w in words:
        if w in STOP or len(w) < 3 or w.isdigit():
            continue
        out.append(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def _vectors(issues: List[dict]) -> Dict[str, Dict[str, float]]:
    """TF-IDF vectors (title counted twice) so words every issue shares, like 'checkout', count for little."""
    docs = {i["id"]: _tokens(i["title"]) * 2 + _tokens((i.get("description") or "")[:400]) for i in issues}
    df: Dict[str, int] = {}
    for toks in docs.values():
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n = len(docs) or 1
    out = {}
    for iid, toks in docs.items():
        counts: Dict[str, int] = {}
        for t in toks:
            counts[t] = counts.get(t, 0) + 1
        v = {t: c * math.log(1 + n / df[t]) for t, c in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        out[iid] = {t: x / norm for t, x in v.items()}
    return out


def similarity(va: Dict[str, float], vb: Dict[str, float]) -> float:
    return round(sum(va.get(t, 0.0) * x for t, x in vb.items()), 3)


def has_acceptance(issue: dict) -> bool:
    text = (issue.get("description") or "").lower()
    if any(m in text for m in AC_MARKERS):
        return True
    return issue.get("type") == "bug" and any(m in text for m in BUG_MARKERS)


def grooming(store: Store, today: date, active: Optional[dict] = None) -> Dict[str, List[dict]]:
    open_issues = [i for i in store.issues if i["status"] in OPEN_STATUSES]
    by_id = {i["id"]: i for i in store.issues}
    dups = []
    vecs = _vectors(store.issues)
    for n, a in enumerate(open_issues):
        for b in open_issues[n + 1:]:
            if a.get("project") and b.get("project") and a["project"] != b["project"]:
                continue
            if any(r["id"] == b["id"] for r in a["relations"]):
                continue  # already linked (blocks, relates or duplicate): a person has looked at this pair
            s = similarity(vecs[a["id"]], vecs[b["id"]])
            if s >= DUP_THRESHOLD:
                older, newer = sorted([a, b], key=lambda i: (i["created"], i["number"]))
                dups.append({"keep": older["id"], "close": newer["id"], "score": s, "titles": [older["title"], newer["title"]]})
    dups.sort(key=lambda d: -d["score"])
    missing_ac = [{"id": i["id"], "title": i["title"], "type": i["type"], "status": i["status"]} for i in open_issues
                  if i["type"] in ("feature", "improvement", "bug") and i["status"] in ("triage", "backlog", "todo") and not has_acceptance(i)]
    planned = {c["id"] for c in store.data["cycles"] if parse_day(c["end"]) >= today}
    unestimated = [{"id": i["id"], "title": i["title"], "cycle": i.get("cycle")} for i in open_issues
                   if i.get("cycle") in planned and i.get("estimate") is None]
    stale = []
    for i in open_issues:
        upd = _day(i.get("updated"))
        if i["status"] in ("in_progress", "in_review") and upd and working_days(upd, today) - 1 >= STALE_DAYS:
            stale.append({"id": i["id"], "title": i["title"], "days": working_days(upd, today) - 1, "assignee": i.get("assignee")})
    blocked = []
    for i in open_issues:
        by = [r["id"] for r in i["relations"] if r["type"] == "blocked_by" and by_id.get(r["id"], {}).get("status") in OPEN_STATUSES]
        if by:
            blocked.append({"id": i["id"], "title": i["title"], "blocked_by": by})
    overdue = [{"id": i["id"], "title": i["title"], "due": i["due"], "days": (today - parse_day(i["due"])).days} for i in open_issues
               if i.get("due") and parse_day(i["due"]) < today]
    act = active["id"] if active else None
    unassigned = [{"id": i["id"], "title": i["title"], "priority": i["priority"]} for i in open_issues
                  if not i.get("assignee") and i["priority"] in (1, 2) and (i.get("cycle") == act or i["status"] == "triage")]
    return {"duplicates": dups, "missing_acceptance": missing_ac, "unestimated": unestimated, "stale": stale, "blocked": blocked,
            "overdue": sorted(overdue, key=lambda x: -x["days"]), "unassigned_high": unassigned}


def project_stats(store: Store, today: date) -> List[dict]:
    out = []
    for p in store.data["projects"]:
        items = [i for i in store.issues if i.get("project") == p["id"] and i["status"] != "canceled"]
        scope = sum(points(i) for i in items)
        done = sum(points(i) for i in items if i["status"] == "done")
        open_items = [i for i in items if i["status"] in OPEN_STATUSES]
        target = parse_day(p.get("target"))
        weeks_left = max(0.0, (target - today).days / 7.0) if target else None
        # Health in code: share done vs share of time used since the project's first issue.
        first = min((_day(i["created"]) for i in items), default=today)
        span = (target - first).days if target else 0
        used = ((today - first).days / span) if span > 0 else 0
        pct = done / scope if scope else 0
        health = "on_track"
        if target and today > target and open_items:
            health = "off_track"
        elif target and used - pct > 0.25:
            health = "off_track"
        elif target and used - pct > 0.1:
            health = "at_risk"
        out.append({"id": p["id"], "name": p["name"], "client": p.get("client", ""), "lead": p.get("lead"), "target": p.get("target"),
                    "issues": len(items), "open": len(open_items), "scope": scope, "done": done, "pct": round(100 * pct),
                    "time_used_pct": round(100 * min(1.0, max(0.0, used))), "weeks_left": round(weeks_left, 1) if weeks_left is not None else None,
                    "health": health, "urgent_open": sum(1 for i in open_items if i["priority"] == 1)})
    return out
