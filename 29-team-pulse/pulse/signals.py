"""Support signals, computed in code from the work data. No Claude here: every number on screen comes from this file.

Per person and per week:
  open_points / capacity   how much work is on their plate (Jira)
  after_hours_share        share of their work messages sent before 08:00, from 19:00, or at weekends (Slack, counts only)
  blocked_days             working days their tickets sat in Blocked
  meeting_hours, pto_days  calendar load and time off
  projects_active          projects with open work (context switching)
  recognition              kudos and client praise received
  energy / workload        their own weekly check-in, only when they chose to share it

The load index (0-100) adds these up with fixed, documented weights. It is a conversation starter for a 1:1, never a
performance rating: it measures how much is landing on someone, not how well they do their job.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from .sources import Issue, Person, Sources, week_of

WEIGHTS = {"workload": 30, "after_hours": 25, "blocked": 15, "meetings": 15, "switching": 10, "no_break": 5}
COMPONENT_LABEL = {"workload": "Work on their plate", "after_hours": "After-hours load", "blocked": "Blocked time",
                   "meetings": "Meeting load", "switching": "Context switching", "no_break": "Time since a break"}


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def weeks_ending(now: datetime, n: int) -> List[str]:
    """The last n complete ISO weeks (Mondays), oldest first."""
    this_monday = now.date() - timedelta(days=now.weekday())
    return [(this_monday - timedelta(weeks=i)).isoformat() for i in range(n, 0, -1)]


def _day(s: str) -> date:
    return date.fromisoformat(s)


def _noon(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc)


def _end(week: str) -> datetime:
    d = _day(week) + timedelta(days=7)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _start(week: str) -> datetime:
    d = _day(week)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def week_metrics(p: Person, week: str, src: Sources, th) -> dict:
    start, end = _start(week), _end(week)
    mine = [i for i in src.issues if i.assignee == p.id]
    open_now = [i for i in mine if i.created and i.created < end and not (i.done and i.resolved and i.resolved < end)]
    open_points = round(sum(i.points for i in open_now), 1)
    done = [i for i in mine if i.done and i.resolved and start <= i.resolved < end]
    blocked_days = 0
    blocked_keys = []
    for d in range(5):
        noon = _noon(_day(week) + timedelta(days=d))
        hit = [i.key for i in mine for (a, b) in i.blocked_spans if a <= noon < b]
        if hit:
            blocked_days += 1
            blocked_keys += [k for k in hit if k not in blocked_keys]
    projects = sorted({i.project for i in open_now if i.points > 0})
    acts = [a.when for a in src.activity if a.person == p.id and start <= a.when < end]
    s_hour, e_hour = th("workday_start_hour"), th("workday_end_hour")
    after = [w for w in acts if w.weekday() >= 5 or w.hour < s_hour or w.hour >= e_hour]
    share = round(len(after) / len(acts), 3) if len(acts) >= 5 else 0.0
    weekend_days = len({w.date() for w in acts if w.weekday() >= 5})
    cal = src.calendar.get((p.id, week), {})
    chk = src.checkins.get((p.id, week))
    recs = [r for r in src.recognition if p.id in r.to and start <= r.when < end]
    return {
        "week": week, "open_points": open_points, "capacity": p.capacity_points,
        "workload_ratio": round(open_points / p.capacity_points, 2) if p.capacity_points else 0.0,
        "done_points": round(sum(i.points for i in done), 1), "done_keys": [i.key for i in done],
        "blocked_days": blocked_days, "blocked_keys": blocked_keys,
        "projects": projects, "projects_active": len(projects),
        "messages": len(acts), "after_hours": len(after), "after_hours_share": share, "weekend_days": weekend_days,
        "meeting_hours": round(float(cal.get("meeting_hours", 0.0)), 1), "pto_days": float(cal.get("pto_days", 0.0)),
        "recognition": len(recs),
        "energy": chk["energy"] if chk and chk.get("shared") and p.shares_checkins else None,
        "self_workload": chk["workload"] if chk and chk.get("shared") and p.shares_checkins else None,
    }


def last_break(p: Person, src: Sources, weeks: List[str]) -> Optional[date]:
    best: Optional[date] = None
    for w in weeks:
        cal = src.calendar.get((p.id, w), {})
        if cal.get("pto_days", 0) > 0:
            best = _day(w) + timedelta(days=int(min(5, cal["pto_days"])) - 1)
    hint = (src.one_on_ones.get(p.id) or {}).get("last_day_off")
    if hint:
        try:
            d = date.fromisoformat(hint)
            best = d if best is None or d > best else best
        except ValueError:
            pass
    return best


def load_index(m: dict, days_since_break: int) -> Dict[str, float]:
    parts = {
        "workload": clamp((m["workload_ratio"] - 0.8) / 0.7),
        "after_hours": clamp(m["after_hours_share"] / 0.35),
        "blocked": clamp(m["blocked_days"] / 5),
        "meetings": clamp((m["meeting_hours"] - 12) / 13),
        "switching": clamp((m["projects_active"] - 2) / 2),
        "no_break": clamp((days_since_break - 60) / 60),
    }
    pts = {k: round(WEIGHTS[k] * v, 1) for k, v in parts.items()}
    pts["total"] = int(round(sum(pts.values())))
    return pts


def band(index: int, th) -> str:
    if index >= th("overload_index"):
        return "Overloaded"
    if index >= th("stretched_index"):
        return "Stretched"
    return "Steady"


def pct(x: float) -> str:
    return f"{int(round(x * 100))}%"


# ----------------------------------------------------------------------------- the analysis


def analyse(src: Sources, now: datetime, th, n_weeks: int = 8) -> dict:
    weeks = weeks_ending(now, n_weeks)
    latest = weeks[-1]
    people_out = []
    flags: List[dict] = []
    for p in src.people:
        series = [week_metrics(p, w, src, th) for w in weeks]
        lb = last_break(p, src, weeks)
        for m in series:
            ref = _end(m["week"]).date()
            since = (ref - lb).days if lb else 120
            m["days_since_break"] = max(0, since)
            li = load_index(m, m["days_since_break"])
            m["load_index"] = li["total"]
            m["components"] = {k: v for k, v in li.items() if k != "total"}
        cur = series[-1]
        prev4 = series[-5:-1]
        trend = cur["load_index"] - (sum(x["load_index"] for x in prev4) / len(prev4) if prev4 else cur["load_index"])
        recog = [r for r in src.recognition if p.id in r.to]
        person = {
            "id": p.id, "name": p.name, "role": p.role, "initials": "".join(x[0] for x in p.name.split()[:2]).upper(),
            "capacity_points": p.capacity_points, "shares_checkins": p.shares_checkins, "next_one_on_one": p.next_one_on_one,
            "load_index": cur["load_index"], "band": band(cur["load_index"], th), "trend": int(round(trend)),
            "series": series, "current": cur, "last_break": lb.isoformat() if lb else "",
            "days_since_break": cur["days_since_break"],
            "recognition_total": len(recog),
            "last_recognised": recog[0].when.date().isoformat() if recog else "",
            "open_issues": [{"key": i.key, "title": i.title, "status": i.status, "points": i.points, "project": i.project,
                             "blocked": any(a <= now < b for a, b in i.blocked_spans)}
                            for i in src.issues if i.assignee == p.id and not i.done],
        }
        people_out.append(person)
        flags += person_flags(person, series, src, th, now)
    order = {"high": 0, "medium": 1, "celebrate": 2, "info": 3}
    flags.sort(key=lambda f: (order.get(f["severity"], 9), -next(x["load_index"] for x in people_out if x["id"] == f["person"])))
    for i, f in enumerate(flags):
        f["id"] = f"F{i + 1:02d}"
    people_out.sort(key=lambda x: -x["load_index"])
    return {"weeks": weeks, "latest_week": latest, "people": people_out, "flags": flags, "team": team_trends(people_out, weeks, src, th),
            "goals": growth(src), "recognition": [recognition_row(r, src) for r in src.recognition]}


def recognition_row(r, src: Sources) -> dict:
    return {"id": r.id, "when": r.when.date().isoformat(), "from": r.giver, "to": r.to,
            "to_names": [src.person(x).name for x in r.to if src.person(x)], "text": r.text, "source": r.source}


def person_flags(person: dict, series: List[dict], src: Sources, th, now: datetime) -> List[dict]:
    out = []
    pid, first = person["id"], person["name"].split()[0]
    cur = series[-1]
    last4 = series[-4:]

    def add(kind, severity, headline, detail, evidence, facts):
        out.append({"person": pid, "name": person["name"], "kind": kind, "severity": severity, "headline": headline,
                    "detail": detail, "evidence": evidence, "facts": facts})

    heavy = [m for m in last4 if m["after_hours_share"] > th("after_hours_share")]
    if len(heavy) >= th("after_hours_weeks"):
        add("after_hours", "high", f"{first} has carried after-hours load {len(heavy)} of the last 4 weeks",
            f"{pct(cur['after_hours_share'])} of {first}'s work messages last week were sent outside working hours "
            f"({cur['weekend_days']} weekend day(s) active).",
            [f"week {m['week']}: {pct(m['after_hours_share'])}" for m in heavy], [pct(m["after_hours_share"]) for m in heavy] + [str(cur["weekend_days"])])
    over = [m for m in series[-2:] if m["load_index"] >= th("overload_index")]
    if len(over) == 2:
        add("overload", "high", f"{first} has been overloaded two weeks running",
            f"{cur['open_points']:g} points open against a capacity of {cur['capacity']:g}; load index {cur['load_index']}.",
            [f"week {m['week']}: index {m['load_index']}" for m in over], [f"{cur['open_points']:g}", f"{cur['capacity']:g}", str(cur["load_index"])])
    elif cur["workload_ratio"] >= 1.5:
        add("overload", "medium", f"{first} has {cur['open_points']:g} points open, {cur['workload_ratio']:g}x capacity",
            f"Capacity is {cur['capacity']:g} points a week.", [], [f"{cur['open_points']:g}", f"{cur['capacity']:g}"])
    if cur["blocked_days"] >= th("blocked_days"):
        add("blocked", "high" if cur["blocked_days"] >= 5 else "medium", f"{first} was blocked {cur['blocked_days']} of 5 days last week",
            "Blocked on " + ", ".join(cur["blocked_keys"]) + ". Unblocking this is the most useful thing a lead can do.",
            cur["blocked_keys"], [str(cur["blocked_days"])] + cur["blocked_keys"])
    if person["days_since_break"] >= th("days_without_break"):
        add("no_break", "medium", f"{first} has not had a day off in {person['days_since_break']} days",
            "Suggest planning a break before the next crunch.", [person["last_break"]] if person["last_break"] else [],
            [str(person["days_since_break"])])
    energies = [m["energy"] for m in series[-5:-1] if m["energy"] is not None]
    if cur["energy"] is not None and energies:
        avg = sum(energies) / len(energies)
        if avg - cur["energy"] >= th("energy_drop"):
            add("energy", "medium", f"{first}'s own energy check-in dropped to {cur['energy']:g}/5",
                f"Their 4-week average was {avg:.1f}/5. {first} chose to share check-ins with you.", [], [f"{cur['energy']:g}", f"{avg:.1f}"])
    if cur["projects_active"] >= th("projects_active"):
        add("switching", "medium", f"{first} is split across {cur['projects_active']} projects",
            "Projects with open work: " + ", ".join(cur["projects"]) + ".", cur["projects"], [str(cur["projects_active"])] + cur["projects"])
    window = series[-int(th("unrecognised_weeks")):]
    delivered = sum(m["done_points"] for m in window)
    if sum(m["recognition"] for m in window) == 0 and delivered >= 10:
        add("unrecognised", "medium", f"{first} delivered {delivered:g} points with no recognition in {len(window)} weeks",
            "Quiet, steady delivery is easy to miss. Say thank you with specifics.", [], [f"{delivered:g}", str(len(window))])
    if cur["recognition"] > 0:
        add("celebrate", "celebrate", f"{first} was recognised {'once' if cur['recognition'] == 1 else str(cur['recognition']) + ' times'} last week",
            "Mention it in your 1:1 and in the team channel.", [], [str(cur["recognition"])])
    return out


def team_trends(people: List[dict], weeks: List[str], src: Sources, th) -> dict:
    rows = []
    for i, w in enumerate(weeks):
        ms = [p["series"][i] for p in people]
        n = len(ms) or 1
        energies = [m["energy"] for m in ms if m["energy"] is not None]
        enough = len(energies) >= th("min_group_size")
        rows.append({"week": w,
                     "avg_load": int(round(sum(m["load_index"] for m in ms) / n)),
                     "after_hours_share": round(sum(m["after_hours"] for m in ms) / max(1, sum(m["messages"] for m in ms)), 3),
                     "blocked_days": sum(m["blocked_days"] for m in ms),
                     "recognition": sum(m["recognition"] for m in ms),
                     "done_points": round(sum(m["done_points"] for m in ms), 1),
                     "meeting_hours": round(sum(m["meeting_hours"] for m in ms) / n, 1),
                     "overloaded": sum(1 for m in ms if m["load_index"] >= th("overload_index")),
                     "pulse_energy": round(sum(energies) / len(energies), 1) if enough else None,
                     "pulse_answers": len(energies)})
    cur, prev = rows[-1], rows[-2] if len(rows) > 1 else rows[-1]
    bands = {"Steady": 0, "Stretched": 0, "Overloaded": 0}
    for p in people:
        bands[p["band"]] += 1
    return {"weeks": rows, "bands": bands, "current": cur, "change_load": cur["avg_load"] - prev["avg_load"]}


def growth(src: Sources) -> List[dict]:
    out = []
    for g in src.goals:
        tags = {t.lower() for t in g.get("tags") or []}
        words = [w.lower() for w in g.get("keywords") or []]
        issues = [i for i in src.issues if i.assignee == g["person"] and i.done and tags & {x.lower() for x in i.labels}]
        recs = [r for r in src.recognition if g["person"] in r.to and any(w in r.text.lower() for w in words)]
        target = max(1, int(g.get("target_count") or 3))
        evidence = [{"type": "issue", "ref": i.key, "text": i.title} for i in issues] + \
                   [{"type": "recognition", "ref": r.id, "text": r.text} for r in recs]
        progress = min(1.0, len(evidence) / target)
        out.append({"id": g.get("id") or f"G-{g['person']}", "person": g["person"], "title": g.get("title", ""),
                    "area": g.get("area", ""), "target_date": g.get("target_date", ""), "target_count": target,
                    "progress": round(progress, 2), "evidence": evidence,
                    "status": "On track" if progress >= 0.6 else ("Started" if evidence else "Not started"),
                    "next_step": g.get("next_step", "")})
    return out
