"""Builds the living project wiki from the sources, in code. Every item keeps the source id and the exact text it came from.

Pages: overview (status computed from Jira, milestones, team), decisions log, risks, actions, open questions, people,
glossary, timeline, and the new-PM briefing. Claude (when a key is set) only writes the summary prose for the overview
and the briefing; the checks in ai.py make sure it cites real sources and quotes them word for word.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from .config import Project
from .sources import Source

DECIDE_RE = re.compile(r"\b(we decided|we agreed|agreed to|decision:|let'?s go with|signed off on|we'll go with|approved)\b", re.I)
RISK_RE = re.compile(r"\b(concern(ed)?|slipping|slipped|at risk|risk|worried|delay(ed|s)?|unacceptable|behind|escalat\w*|blocker|blocked)\b", re.I)
SEVERE_RE = re.compile(r"\b(go-live|unacceptable|escalat\w*|contract|second time|again)\b", re.I)
ACRONYM_RE = re.compile(r"\b([A-Z][A-Za-z ]{3,40}?) \(([A-Z]{2,6})\)")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def sentences(text: str) -> List[str]:
    text = re.sub(r"^\s*(?:[Hh]i|[Hh]ello|[Dd]ear)?\s*[A-Z][a-z]+,\s+", "", text or "")
    return [s.strip() for s in SENT_SPLIT.split(re.sub(r"\s+", " ", text or "")) if s.strip()]


def _strip_prefix(s: str, words: str) -> str:
    return re.sub(rf"^({words})\s*[:\-–]\s*", "", s, flags=re.I).strip()


def _date_in(s: str) -> str:
    m = re.search(r"(\d{4}-\d{2}-\d{2})", s)
    return m.group(1) if m else ""


def build(project: Project, sources: List[Source], now: datetime, flagged: Dict[str, List[str]]) -> dict:
    notes = [s for s in sources if s.kind == "notes"]
    msgs = [s for s in sources if s.kind in ("slack", "email")]
    tasks = [s for s in sources if s.kind == "jira"]
    client = project.client.name
    W: dict = {"decisions": [], "risks": [], "actions": [], "questions": [], "glossary": [], "milestones": []}

    def add(kind: str, item: dict) -> None:
        item["id"] = f"{kind[0].upper()}{len(W[kind]) + 1:02d}"
        W[kind].append(item)

    # meeting notes: the structured sections
    for n in notes:
        secs = n.meta.get("sections") or {}
        when = n.when.date().isoformat()
        for line in secs.get("decisions", []):
            add("decisions", {"text": _strip_prefix(line, "decision|agreed"), "when": when, "source_id": n.id, "quote": line, "where": n.title})
        for line in secs.get("risks", []):
            add("risks", {"text": _strip_prefix(line, "risk"), "when": when, "source_id": n.id, "quote": line, "where": n.title,
                          "severity": "high" if SEVERE_RE.search(line) else "medium", "kind": "noted"})
        for line in secs.get("actions", []):
            parts = [p.strip() for p in re.split(r"\s+[—–]\s+|\s+-\s+", _strip_prefix(line, "action"))]
            owner = parts[0] if len(parts) > 1 else ""
            task = parts[1] if len(parts) > 1 else parts[0]
            due = _date_in(line)
            add("actions", {"text": task, "owner": owner, "due": due, "when": when, "source_id": n.id, "quote": line,
                            "overdue": bool(due and due < now.date().isoformat())})
        for line in secs.get("open questions", []):
            add("questions", {"text": line, "when": when, "source_id": n.id, "quote": line})
        for line in secs.get("glossary", []):
            m = re.match(r"^([^:—–]{2,40})\s*[:—–]\s*(.+)$", line)
            if m:
                add("glossary", {"term": m.group(1).strip(), "definition": m.group(2).strip(), "source_id": n.id, "quote": line})
        for line in secs.get("milestones", []):
            d = _date_in(line)
            if d:
                add("milestones", {"text": re.sub(r"\s*[—–-]\s*\d{4}-\d{2}-\d{2}.*$", "", line).strip(), "date": d, "source_id": n.id, "quote": line})
    # messages: decisions and client concerns in plain prose
    for m in msgs:
        if m.id in flagged:
            continue
        for snt in sentences(m.text):
            if DECIDE_RE.search(snt) and len(snt) > 25:
                add("decisions", {"text": snt, "when": m.when.date().isoformat(), "source_id": m.id, "quote": snt, "where": f"{m.title} ({m.who})"})
            elif m.side == "client" and RISK_RE.search(snt) and len(snt) > 20:
                add("risks", {"text": f"{m.who}: {snt}", "when": m.when.date().isoformat(), "source_id": m.id, "quote": snt, "where": m.title,
                              "severity": "high" if SEVERE_RE.search(snt) else "medium", "kind": "client concern"})
    # Jira: blocked and overdue work
    today = now.date().isoformat()
    for t in tasks:
        meta = t.meta
        if meta.get("done"):
            continue
        if meta.get("blocked"):
            add("risks", {"text": f"{meta['key']} {meta['summary']} is blocked" + (f" ({meta['blocked_reason']})" if meta.get("blocked_reason") else "") + ".",
                          "when": t.when.date().isoformat(), "source_id": t.id, "quote": meta["summary"], "where": "Jira", "severity": "high", "kind": "blocked"})
        elif meta.get("due") and meta["due"] < today:
            add("risks", {"text": f"{meta['key']} {meta['summary']} is overdue (due {meta['due']}).", "when": t.when.date().isoformat(),
                          "source_id": t.id, "quote": meta["summary"], "where": "Jira", "severity": "medium", "kind": "overdue"})
    # glossary from "Long Name (ACR)" in any text
    known = {g["term"].lower() for g in W["glossary"]}
    for s in sources:
        if s.id in flagged:
            continue
        for long, short in ACRONYM_RE.findall(s.text):
            if short.lower() not in known and long.strip().lower() not in known:
                known.add(short.lower())
                add("glossary", {"term": short, "definition": long.strip(), "source_id": s.id, "quote": f"{long} ({short})"})
    W["glossary"].sort(key=lambda g: g["term"].lower())
    order = {"high": 0, "medium": 1}
    W["risks"].sort(key=lambda r: (order.get(r["severity"], 2), r["when"]), reverse=False)
    W["risks"] = sorted(W["risks"], key=lambda r: (order.get(r["severity"], 2), -int(r["when"].replace("-", ""))))
    W["decisions"].sort(key=lambda d: d["when"], reverse=True)
    W["people"] = people(project, sources)
    W["status"] = status(project, tasks, W, now)
    W["timeline"] = timeline(project, sources, W, now)
    W["new_this_week"] = [x for k in ("decisions", "risks", "actions", "questions") for x in W[k]
                          if x.get("when", "") >= (now - timedelta(days=7)).date().isoformat()]
    W["landmines"] = landmines(msgs, flagged)
    W["briefing"] = briefing(project, W, now)
    return W


def people(project: Project, sources: List[Source]) -> List[dict]:
    P: Dict[str, dict] = {}
    client = project.client.name

    def touch(name: str, side: str, when: datetime, sid: str, org: str = "", role: str = "") -> None:
        name = (name or "").strip()
        if not name or name.lower() in ("unknown",) or "@" in name:
            return
        p = P.setdefault(name, {"name": name, "side": side, "org": org, "role": role, "mentions": 0, "first_seen": when, "last_seen": when, "sources": []})
        p["mentions"] += 1
        p["first_seen"] = min(p["first_seen"], when)
        p["last_seen"] = max(p["last_seen"], when)
        if org and not p["org"]:
            p["org"] = org
        if role and not p["role"]:
            p["role"] = role
        if side == "client":
            p["side"] = "client"
        if sid not in p["sources"]:
            p["sources"].append(sid)

    for s in sources:
        if s.kind == "notes":
            for a in s.meta.get("attendees") or []:
                side = "client" if a["org"] and a["org"].lower() in client.lower() else "team"
                touch(a["name"], side, s.when, s.id, a["org"], a["role"])
        elif s.kind == "jira":
            touch(s.meta.get("assignee", ""), "team", s.when, s.id)
        else:
            touch(s.who, s.side or "team", s.when, s.id)
    out = []
    for p in P.values():
        out.append({**p, "first_seen": p["first_seen"].date().isoformat(), "last_seen": p["last_seen"].date().isoformat(),
                    "sources": p["sources"][-6:], "org": p["org"] or (client if p["side"] == "client" else "Your team")})
    out.sort(key=lambda p: (p["side"] != "client", -p["mentions"], p["name"]))
    return out


def status(project: Project, tasks: List[Source], W: dict, now: datetime) -> dict:
    total = len(tasks)
    done = sum(1 for t in tasks if t.meta.get("done"))
    blocked = sum(1 for t in tasks if t.meta.get("blocked") and not t.meta.get("done"))
    today = now.date().isoformat()
    overdue = sum(1 for t in tasks if not t.meta.get("done") and t.meta.get("due") and t.meta["due"] < today)
    pts_total = sum(float(t.meta.get("estimate") or 0) for t in tasks)
    pts_done = sum(float(t.meta.get("estimate") or 0) for t in tasks if t.meta.get("done"))
    pct = int(round(100 * pts_done / pts_total)) if pts_total else (int(round(100 * done / total)) if total else 0)
    days_left = (date.fromisoformat(project.go_live) - now.date()).days if project.go_live else None
    recent_escalation = any(r["kind"] == "client concern" and r["severity"] == "high" and r["when"] >= (now - timedelta(days=14)).date().isoformat()
                            for r in W["risks"])
    if blocked >= 2 or recent_escalation or (days_left is not None and days_left < 21 and pct < 70):
        rag = "Red"
    elif blocked or overdue or any(r["severity"] == "high" for r in W["risks"]):
        rag = "Amber"
    else:
        rag = "Green"
    reasons = []
    if blocked:
        reasons.append(f"{blocked} blocked ticket(s)")
    if overdue:
        reasons.append(f"{overdue} overdue ticket(s)")
    if recent_escalation:
        reasons.append("a client escalation in the last 14 days")
    if days_left is not None and days_left < 21 and pct < 70:
        reasons.append(f"{days_left} days to go-live at {pct}% done")
    return {"rag": rag, "reasons": reasons, "tickets": total, "done": done, "blocked": blocked, "overdue": overdue,
            "points_total": pts_total, "points_done": pts_done, "percent": pct, "go_live": project.go_live, "days_to_go_live": days_left,
            "open_actions": sum(1 for a in W["actions"] if not a.get("done")), "overdue_actions": sum(1 for a in W["actions"] if a["overdue"])}


def timeline(project: Project, sources: List[Source], W: dict, now: datetime) -> List[dict]:
    ev = []
    for s in sources:
        if s.kind == "notes":
            ev.append({"date": s.when.date().isoformat(), "kind": "meeting", "text": s.title, "source_id": s.id})
        elif s.kind == "jira" and s.meta.get("done") and s.meta.get("type") in ("epic", "story"):
            ev.append({"date": s.when.date().isoformat(), "kind": "delivered", "text": f"{s.meta['key']} {s.meta['summary']} done", "source_id": s.id})
    for d in W["decisions"]:
        ev.append({"date": d["when"], "kind": "decision", "text": d["text"], "source_id": d["source_id"]})
    for r in W["risks"]:
        if r["kind"] == "client concern" and r["severity"] == "high":
            ev.append({"date": r["when"], "kind": "escalation", "text": r["text"], "source_id": r["source_id"]})
    for m in W["milestones"]:
        ev.append({"date": m["date"], "kind": "milestone", "text": m["text"], "source_id": m["source_id"], "future": m["date"] > now.date().isoformat()})
    if project.go_live:
        ev.append({"date": project.go_live, "kind": "milestone", "text": "Go-live", "source_id": "", "future": project.go_live > now.date().isoformat()})
    ev.sort(key=lambda e: e["date"], reverse=True)
    return ev


NEG_RE = re.compile(r"\b(unacceptable|frustrat\w*|disappoint\w*|second time|again|concerned|not happy|escalat\w*|worried)\b", re.I)


def landmines(msgs: List[Source], flagged: Dict[str, List[str]]) -> List[dict]:
    out = []
    for m in sorted(msgs, key=lambda x: x.when, reverse=True):
        if m.side != "client" or m.id in flagged:
            continue
        for snt in sentences(m.text):
            if NEG_RE.search(snt):
                out.append({"who": m.who, "when": m.when.date().isoformat(), "quote": snt, "source_id": m.id})
                break
    return out[:5]


def briefing(project: Project, W: dict, now: datetime) -> dict:
    st = W["status"]
    client_people = [p for p in W["people"] if p["side"] == "client"]
    team_people = [p for p in W["people"] if p["side"] != "client"]
    soon = (now + timedelta(days=30)).date().isoformat()
    today = now.date().isoformat()
    upcoming = sorted([{"date": m["date"], "text": m["text"], "source_id": m["source_id"]} for m in W["milestones"] if today <= m["date"] <= soon]
                      + [{"date": a["due"], "text": f"{a['owner']}: {a['text']}" if a["owner"] else a["text"], "source_id": a["source_id"]}
                         for a in W["actions"] if a["due"] and today <= a["due"] <= soon], key=lambda x: x["date"])
    tldr = (f"{project.client.name} {project.name} is {st['rag']}: {st['percent']}% of planned points done"
            + (f", {st['days_to_go_live']} days to go-live on {st['go_live']}" if st["days_to_go_live"] is not None else "")
            + (f". Watch: {', '.join(st['reasons'])}." if st["reasons"] else "."))
    checklist = []
    if client_people:
        checklist.append(f"Meet {client_people[0]['name']} ({client_people[0]['role'] or client_people[0]['org']}) in your first two days.")
    for r in W["risks"][:2]:
        checklist.append(f"Get a plan for: {r['text']}")
    for q in W["questions"][:2]:
        checklist.append(f"Find the answer to: {q['text']}")
    if st["overdue_actions"]:
        checklist.append(f"Chase the {st['overdue_actions']} overdue action(s) from meetings.")
    return {"tldr": tldr, "top_risks": W["risks"][:4], "open_questions": W["questions"][:5], "recent_decisions": W["decisions"][:5],
            "meet_first": client_people[:3] + team_people[:3], "upcoming": upcoming[:8], "landmines": W["landmines"][:3],
            "checklist": checklist}
