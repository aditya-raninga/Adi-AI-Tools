"""Turns activity into drafted time entries, and confirmed entries into invoice drafts. Code only, no AI.

Matching a signal to a project (first rule that fits wins):
  1. a ticket key in the text (KES-142) whose prefix is a project's jira_key
  2. a commit in one of the project's repos
  3. a meeting with an attendee from one of the project's email domains
  4. a project keyword in the title or message
  otherwise it is left unassigned (Claude may suggest a project, quoting the words that justify it).
Hours:
  meetings count their calendar length. Commits and ticket actions are grouped into work sessions per project
  (signals less than 90 minutes apart), each credited from 30 minutes before its first signal to its last signal
  (at least 30 minutes), minus any time already spent in meetings. Totals are rounded to the nearest 15 minutes.
Confidence:
  high when two kinds of evidence agree (for example a meeting and commits) or a meeting has client attendees,
  medium for calendar time on a matched project or three or more signals of one kind, low otherwise.
Nothing is invented: a day with little activity shows a gap rather than made-up hours.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from .config import LEAD_IN_MIN, MIN_SESSION_MIN, ROUND_TO_MIN, SESSION_GAP_MIN
from .data import KEY_RE, Dataset, Project, Signal


def match(sig: Signal, ds: Dataset) -> Tuple[str, str]:
    """(project id, rule) or ("", "")."""
    keys = KEY_RE.findall(sig.text) + ([sig.ref] if sig.kind == "ticket" else [])
    for k in keys:
        p = next((p for p in ds.projects if p.jira_key and k.split("-")[0] == p.jira_key), None)
        if p:
            return p.id, f"ticket {k}"
    if sig.kind == "commit" and sig.repo:
        tail = sig.repo.split("/")[-1].lower()
        p = next((p for p in ds.projects if any(r.lower() in (sig.repo.lower(), tail) for r in p.repos)), None)
        if p:
            return p.id, f"repo {sig.repo}"
    if sig.kind == "meeting":
        for a in sig.attendees:
            dom = a.split("@")[-1]
            p = next((p for p in ds.projects if dom in p.domains), None)
            if p:
                return p.id, f"attendee {a}"
    low = sig.text.lower()
    for p in ds.projects:
        for kw in p.keywords:
            if kw and kw in low:
                return p.id, f'keyword "{kw}"'
    return "", ""


def draft_id(person: str, day: date, pid: str) -> str:
    return "D-" + hashlib.sha1(f"{person}|{day.isoformat()}|{pid}".encode("utf-8")).hexdigest()[:8]


def _overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float:
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds() / 60)


def _round(minutes: float) -> float:
    return round(minutes / ROUND_TO_MIN) * ROUND_TO_MIN / 60


def rule_note(sigs: List[Signal]) -> str:
    meets = [s.text for s in sigs if s.kind == "meeting"]
    keys: List[str] = []
    for s in sigs:
        for k in KEY_RE.findall(s.text) + ([s.ref] if s.kind == "ticket" else []):
            if k not in keys:
                keys.append(k)
    commits: Dict[str, int] = defaultdict(int)
    for s in sigs:
        if s.kind == "commit":
            commits[s.repo.split("/")[-1]] += 1
    parts = []
    if meets:
        parts.append("; ".join(dict.fromkeys(meets[:3])))
    if keys:
        parts.append("Tickets " + ", ".join(keys[:5]))
    for repo, n in commits.items():
        parts.append(f"{n} commit{'s' if n != 1 else ''} on {repo}")
    return ". ".join(parts)


def build(ds: Dataset, start: date, end: date, assignments: Dict[str, str], states: Dict[str, dict]) -> dict:
    """Drafts for every person and day from start to end (inclusive). Returns {drafts, days, unassigned}."""
    by_pd: Dict[Tuple[str, date], List[Signal]] = defaultdict(list)
    for s in ds.signals:
        if start <= s.start.date() <= end:
            by_pd[(s.person, s.start.date())].append(s)
    drafts: List[dict] = []
    days: List[dict] = []
    unassigned: List[dict] = []
    for person in ds.people:
        d = start
        while d <= end:
            sigs = sorted(by_pd.get((person.name, d), []), key=lambda s: s.start)
            meetings = [s for s in sigs if s.kind == "meeting"]
            groups: Dict[str, List[Signal]] = defaultdict(list)
            rules: Dict[str, str] = {}
            minutes: Dict[str, float] = defaultdict(float)
            for s in sigs:
                pid, rule = match(s, ds)
                if not pid and s.id in assignments:
                    pid, rule = assignments[s.id], "suggested by Claude"
                if not pid:
                    unassigned.append({"signal": s.to_json(), "person": person.name, "date": d.isoformat()})
                groups[pid].append(s)
                rules.setdefault(pid, rule)
            for m in meetings:
                pid = next(k for k, v in groups.items() if m in v)
                minutes[pid] += (m.end - m.start).total_seconds() / 60
            for pid, gs in groups.items():
                work = [s for s in gs if s.kind != "meeting"]
                session: List[Signal] = []
                for s in work + [None]:  # type: ignore[list-item]
                    if s is not None and (not session or (s.start - session[-1].start).total_seconds() / 60 <= SESSION_GAP_MIN):
                        session.append(s)
                        continue
                    if session:
                        a0 = session[0].start - timedelta(minutes=LEAD_IN_MIN)
                        a1 = max(session[-1].start, session[0].start + timedelta(minutes=MIN_SESSION_MIN - LEAD_IN_MIN))
                        span = (a1 - a0).total_seconds() / 60
                        span -= sum(_overlap(a0, a1, m.start, m.end) for m in meetings)
                        minutes[pid] += max(0.0, span)
                    session = [s] if s is not None else []
            total = 0.0
            for pid, gs in groups.items():
                hrs = _round(minutes[pid])
                if hrs <= 0:
                    continue
                kinds = sorted({s.kind for s in gs})
                proj = ds.project(pid)
                external = any(s.kind == "meeting" and s.attendees and any(not a.endswith("brightwork.example") for a in s.attendees) for s in gs)
                conf = "high" if len(kinds) >= 2 or (external and pid) else ("medium" if (kinds == ["meeting"] and pid) or len(gs) >= 3 else "low")
                did = draft_id(person.name, d, pid)
                st = states.get(did, {})
                proj_id = st.get("project", pid)
                proj_obj = ds.project(proj_id)
                entry = {"id": did, "person": person.name, "date": d.isoformat(), "project": proj_id, "auto_project": pid,
                         "project_name": proj_obj.name if proj_obj else "", "client": proj_obj.client if proj_obj else "",
                         "billable": bool(proj_obj.billable) if proj_obj else False, "hours": float(st.get("hours", hrs)), "auto_hours": hrs,
                         "rule": rules.get(pid, ""), "kinds": kinds, "evidence": [s.id for s in gs], "confidence": conf,
                         "note": st.get("note") or rule_note(gs), "rule_note": rule_note(gs), "note_by": "edited" if st.get("note") else "rules",
                         "status": st.get("status", "draft"), "needs_project": not proj_id}
                drafts.append(entry)
                if entry["status"] != "rejected":
                    total += entry["hours"]
            if d.weekday() < 5 or sigs:
                flags = []
                if d.weekday() < 5 and total < person.day_hours * 0.6:
                    flags.append(f"Only {total:g} h found: {person.day_hours - total:g} h of the day has no activity behind it.")
                if total > person.day_hours + 2:
                    flags.append(f"{total:g} h is a long day: check for overlap.")
                days.append({"person": person.name, "date": d.isoformat(), "total": round(total, 2), "capacity": person.day_hours,
                             "signals": len(sigs), "flags": flags})
            d += timedelta(days=1)
    return {"drafts": drafts, "days": days, "unassigned": unassigned}


def rate_for(entry: dict, ds: Dataset) -> float:
    p = ds.project(entry["project"])
    if p and p.rate:
        return p.rate
    person = ds.person_by(entry["person"])
    return person.bill_rate if person else 0.0


def invoices(drafts: List[dict], ds: Dataset, start: date, end: date, include_drafts: bool) -> List[dict]:
    """One invoice draft per client: billable entries in the period, grouped by project and person."""
    by_client: Dict[str, Dict[Tuple[str, str], dict]] = defaultdict(dict)
    for e in drafts:
        if e["status"] == "rejected" or not e["billable"] or not e["project"]:
            continue
        if e["status"] != "confirmed" and not include_drafts:
            continue
        if not (start.isoformat() <= e["date"] <= end.isoformat()):
            continue
        p: Optional[Project] = ds.project(e["project"])
        if p is None:
            continue
        k = (p.id, e["person"])
        line = by_client[p.client].setdefault(k, {"project": p.name, "project_id": p.id, "person": e["person"], "hours": 0.0,
                                                  "rate": rate_for(e, ds), "entries": [], "unconfirmed": 0})
        line["hours"] += e["hours"]
        line["entries"].append(e["id"])
        line["unconfirmed"] += e["status"] != "confirmed"
    out = []
    for client, lines in sorted(by_client.items()):
        rows = []
        for ln in sorted(lines.values(), key=lambda x: (x["project"], x["person"])):
            ln["hours"] = round(ln["hours"], 2)
            ln["amount"] = round(ln["hours"] * ln["rate"], 2)
            rows.append(ln)
        initials = "".join(w[0] for w in client.replace("&", " ").split() if w[:1].isalpha())[:4].upper()
        out.append({"client": client, "number": f"DRAFT-{initials}-{start:%Y%m%d}", "start": start.isoformat(), "end": end.isoformat(),
                    "lines": rows, "hours": round(sum(r["hours"] for r in rows), 2), "total": round(sum(r["amount"] for r in rows), 2),
                    "unconfirmed": sum(r["unconfirmed"] for r in rows)})
    return out
