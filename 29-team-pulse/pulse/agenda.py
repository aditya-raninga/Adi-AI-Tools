"""1:1 prep agendas, recognition drafts and the keyword answers for Ask, built in code from the signals.

Claude (when a key is set) rewrites the talking points and drafts in a warmer voice, but only from these facts;
the checks in ai.py reject anything it adds that is not here.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional


def _first(name: str) -> str:
    return (name or "").split()[0] if name else ""


def build_agenda(person: dict, flags: List[dict], goals: List[dict], recognition: List[dict], one_on_one: dict) -> List[dict]:
    pid, first = person["id"], _first(person["name"])
    cur = person["current"]
    items: List[dict] = []

    def add(section: str, text: str, why: str = "", refs: Optional[List[str]] = None) -> None:
        items.append({"id": f"{pid}-{len(items) + 1}", "section": section, "text": text, "why": why, "refs": refs or []})

    mine = [f for f in flags if f["person"] == pid]
    kinds = {f["kind"] for f in mine}
    # 1. Check-in: always open, never a score.
    if "energy" in kinds:
        f = next(f for f in mine if f["kind"] == "energy")
        add("Check-in", f"You shared that your energy was {cur['energy']:g}/5 last week. How are you doing, honestly?", f["detail"], [f["id"]])
    else:
        add("Check-in", f"How are you doing, {first}? Anything on your mind before we get into work?", "Open every 1:1 with the person, not the work.")
    # 2. Workload
    if "overload" in kinds or "after_hours" in kinds:
        refs = [f["id"] for f in mine if f["kind"] in ("overload", "after_hours")]
        add("Workload", f"You have {cur['open_points']:g} points open against a capacity of {cur['capacity']:g}. "
                        "What could we move, drop or push back on?", "; ".join(f["headline"] for f in mine if f["id"] in refs), refs)
        if "after_hours" in kinds:
            add("Workload", f"{int(round(cur['after_hours_share'] * 100))}% of your work messages last week were outside working hours. "
                            "What is pulling you into evenings and weekends?", next(f["detail"] for f in mine if f["kind"] == "after_hours"),
                [f["id"] for f in mine if f["kind"] == "after_hours"])
    else:
        add("Workload", f"Your plate looks manageable: {cur['open_points']:g} points open, capacity {cur['capacity']:g}. Does that match how it feels?",
            "Signals look steady; check the numbers match reality.")
    if "switching" in kinds:
        f = next(f for f in mine if f["kind"] == "switching")
        add("Workload", f"You are working across {cur['projects_active']} projects ({', '.join(cur['projects'])}). Which one could someone else own?",
            f["detail"], [f["id"]])
    # 3. Unblock
    blocked = [i for i in person["open_issues"] if i["blocked"]]
    if blocked:
        keys = ", ".join(i["key"] for i in blocked)
        add("Unblock", f"{keys} {'is' if len(blocked) == 1 else 'are'} blocked. What do you need from me to unblock it, and who should I chase?",
            next((f["detail"] for f in mine if f["kind"] == "blocked"), "Blocked tickets in Jira."), [i["key"] for i in blocked])
    # 4. Recognition
    recs = [r for r in recognition if pid in r["to"]][:2]
    for r in recs:
        add("Recognition", f"Say thanks: {r['from']} wrote “{r['text'][:160]}” ({r['source']}, {r['when']}).", "Specific praise, said out loud.", [r["id"]])
    if "unrecognised" in kinds:
        f = next(f for f in mine if f["kind"] == "unrecognised")
        add("Recognition", f"Thank {first} for steady delivery: {f['facts'][0]} points done with no recognition in {f['facts'][1]} weeks.",
            f["detail"], [f["id"]])
    # 5. Growth
    for g in [g for g in goals if g["person"] == pid]:
        ev = len(g["evidence"])
        add("Growth", f"Goal: {g['title']}. {ev} piece(s) of evidence so far ({int(g['progress'] * 100)}% of the way). "
                      + (g["next_step"] or "What would be a good next stretch?"), g["status"], [e["ref"] for e in g["evidence"]][:4] + [g["id"]])
    # 6. Break
    if "no_break" in kinds:
        add("Wellbeing", f"It has been {person['days_since_break']} days since your last day off. Shall we pencil some time in?",
            next(f["detail"] for f in mine if f["kind"] == "no_break"), [f["id"] for f in mine if f["kind"] == "no_break"])
    # 7. Follow-ups from last time
    for a in (one_on_one or {}).get("carry_over") or []:
        if not a.get("done"):
            add("Follow-ups", f"From {one_on_one.get('last_date', 'last time')}: {a.get('text', '')}", "Open action from the previous 1:1.", [])
    return items


def recognition_draft(person: dict, recognition: List[dict]) -> str:
    first = _first(person["name"])
    done = [k for m in person["series"][-4:] for k in m["done_keys"]]
    recs = [r for r in recognition if person["id"] in r["to"]]
    parts = [f"Shout-out to {first}!"]
    if done:
        parts.append(f"Over the last four weeks {first} closed {', '.join(done[:4])}" + (" and more." if len(done) > 4 else "."))
    if recs:
        parts.append(f"As {recs[0]['from']} put it: “{recs[0]['text'][:140]}”")
    parts.append("Thank you for the care you put into it.")
    return " ".join(parts)


def answer(question: str, analysis: dict) -> dict:
    """Keyword answers (used without Claude). Every line cites a flag or a person."""
    q = (question or "").lower()
    people = analysis["people"]
    flags = analysis["flags"]
    named = [p for p in people if p["name"].split()[0].lower() in q or p["name"].lower() in q]
    cites: List[dict] = []
    lines: List[str] = []

    def cite_flag(f: dict) -> str:
        cites.append({"id": f["id"], "label": f["name"], "detail": f["headline"]})
        return f"[{f['id']}]"

    if named:
        for p in named:
            fl = [f for f in flags if f["person"] == p["id"]]
            lines.append(f"{p['name']} ({p['role']}): load index {p['load_index']} ({p['band']}), "
                         f"{p['current']['open_points']:g} points open, {p['current']['blocked_days']} blocked day(s) last week.")
            lines += [f"- {f['headline']} {cite_flag(f)}" for f in fl]
    elif re.search(r"support|overload|burn|stretch|struggl|help|who needs|attention", q):
        hi = [f for f in flags if f["severity"] in ("high", "medium") and f["kind"] in ("overload", "after_hours", "blocked", "energy")]
        lines.append("These people would most benefit from support this week:" if hi else "Nobody shows strong load signals this week.")
        lines += [f"- {f['headline']} {cite_flag(f)}" for f in hi[:6]]
    elif re.search(r"after.?hours|late|evening|weekend|night", q):
        rows = sorted(people, key=lambda p: -p["current"]["after_hours_share"])[:4]
        lines.append("After-hours share of work messages last week (counts only, never content):")
        lines += [f"- {p['name']}: {int(round(p['current']['after_hours_share'] * 100))}%" for p in rows]
        cites += [{"id": p["id"], "label": p["name"], "detail": "after-hours share"} for p in rows]
    elif re.search(r"block", q):
        bl = [f for f in flags if f["kind"] == "blocked"]
        lines.append("Blocked work last week:" if bl else "Nobody was blocked for long last week.")
        lines += [f"- {f['headline']}: {', '.join(f['evidence'])} {cite_flag(f)}" for f in bl]
    elif re.search(r"recogni|kudos|thank|praise|appreciat", q):
        un = [f for f in flags if f["kind"] == "unrecognised"]
        lines.append("Who to thank this week:")
        lines += [f"- {f['headline']} {cite_flag(f)}" for f in un]
        for r in analysis["recognition"][:3]:
            lines.append(f"- Recent: {r['from']} to {', '.join(r['to_names'])}: “{r['text'][:100]}” [{r['id']}]")
            cites.append({"id": r["id"], "label": r["from"], "detail": r["text"][:120]})
    elif re.search(r"trend|team|overall|health|pulse", q):
        t = analysis["team"]
        cur = t["current"]
        lines.append(f"Team average load index is {cur['avg_load']} ({'+' if t['change_load'] >= 0 else ''}{t['change_load']} on the week before). "
                     f"{t['bands']['Overloaded']} overloaded, {t['bands']['Stretched']} stretched, {t['bands']['Steady']} steady.")
        if cur["pulse_energy"] is not None:
            lines.append(f"Shared check-ins average {cur['pulse_energy']}/5 energy from {cur['pulse_answers']} people.")
    if not lines:
        return {"answer": "I can answer questions about who needs support, after-hours load, blocked work, recognition, team trends, "
                          "or a named person. Try “Who needs support this week?”", "citations": [], "mode": "search"}
    return {"answer": "\n".join(lines), "citations": cites, "mode": "search"}


def agenda_markdown(person: dict, items: List[dict], done: Dict[str, bool], note: str, date_label: str) -> str:
    out = [f"# 1:1 with {person['name']}", "", f"Prepared {date_label}. Load index {person['load_index']} ({person['band']}).", ""]
    section = ""
    for it in items:
        if it["section"] != section:
            section = it["section"]
            out += ["", f"## {section}", ""]
        out.append(f"- [{'x' if done.get(it['id']) else ' '}] {it['text']}")
    if note.strip():
        out += ["", "## My notes", "", note.strip()]
    out += ["", "_Team Pulse signals are conversation starters, not performance ratings._", ""]
    return "\n".join(out)
