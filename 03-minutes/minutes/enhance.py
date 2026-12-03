"""Enhance, without Claude: your rough notes + the transcript -> clean notes, decisions, actions, RAID updates.

Your own lines are kept word for word (marked "notes"); lines added from the transcript are marked "transcript" with
the line they came from. Decisions, promises and RAID signals are found with plain-English patterns. Jira tickets
are built in code from the action items, whichever way the enhance was done.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Dict, List

from .sources import RAID_TYPES
from .text import due_from, fmt_day, overlap, parse_day, words

DECISION = re.compile(r"\b(?:let's (?:go|move|keep|park|freeze|hold|stick|meet|add|drop)|going forward|we'll go with|we've decided|we have decided|"
                      r"agreed (?:to|that|on)\b|the decision is|we're going (?:with|to)|going forward,? we)", re.I)
PROMISE = re.compile(r"\b(?:i'll|i will|we'll|we will|i'm going to|let me)\s+(?:\w+\s+){0,3}?"
                     r"(send|have|get|chase|check|confirm|share|book|schedule|draft|deliver|ship|fix|scope|update|follow up|call|"
                     r"review|sort|raise|put together|write up|prepare|own|run|set up|move|brief)\b", re.I)
RAID_PATTERNS = {
    "Issue": re.compile(r"\bbug\b|charged twice|broken|outage|failing|double[- ]charg|an error|errors|is down|crash", re.I),
    "Dependency": re.compile(r"waiting on|depends on|blocked on|until we get|need(?:s)? [\w ]{0,30} from", re.I),
    "Risk": re.compile(r"\brisk\b|worried|concern|might slip|may slip|could slip|could delay|at risk|nervous|tight", re.I),
    "Assumption": re.compile(r"\bassum|we expect|should be fine|taking it as given", re.I),
}
HIGH = re.compile(r"renewal|critical|serious|blocked|can't|cannot|customers|refund|go-live|deadline", re.I)
TEMPLATES = {
    "client": ["Where things stand", "Concerns raised", "Next steps"],
    "internal": ["Updates", "Decisions and trade-offs", "Next steps"],
    "sprint": ["What shipped", "Problems found", "Next sprint"],
    "steerco": ["Status", "Risks and issues", "Decisions needed"],
}


def parse_notes(notes: str) -> List[dict]:
    """Your rough notes -> sections. A heading is a line ending in ':' or starting with '#'; other lines are bullets."""
    sections: List[dict] = []
    for raw in (notes or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#") or (s.endswith(":") and len(s) < 60):
            sections.append({"heading": s.strip("#: ").strip() or "Notes", "bullets": []})
            continue
        if not sections:
            sections.append({"heading": "Notes", "bullets": []})
        sections[-1]["bullets"].append({"text": re.sub(r"^[-*•]\s*", "", s), "source": "notes", "ref": ""})
    return sections


def _informative(text: str) -> bool:
    return bool(re.search(r"\d|\b(?:by|due|because|decid|agree|risk|worried|waiting|blocked|budget|cost|launch|ship|delay)", text, re.I))


def enhance_rules(meeting: dict, raid: List[dict], side_of: Callable[[str], str]) -> dict:
    lines = meeting.get("transcript") or []
    on = parse_day(meeting.get("date")) or date.today()
    sections = parse_notes(meeting.get("notes", ""))
    if not sections:
        sections = [{"heading": h, "bullets": []} for h in TEMPLATES.get(meeting.get("template", "client"), TEMPLATES["client"])]
    used = set()
    for sec in sections:
        basis = sec["heading"] + " " + " ".join(b["text"] for b in sec["bullets"])
        scored = sorted(((len(set(words(basis)) & set(words(l["text"]))), l) for l in lines if l["n"] not in used), key=lambda x: (-x[0], x[1]["n"]))
        for score, l in scored[:2]:
            if score >= 2 or (not sec["bullets"] and _informative(l["text"]) and score >= 1):
                used.add(l["n"])
                sec["bullets"].append({"text": f"{l['speaker']}: {l['text']}", "source": "transcript", "ref": f"L{l['n']}"})
    if not any(b for s in sections for b in s["bullets"]):  # no notes and nothing matched: the most informative lines
        for l in [x for x in lines if _informative(x["text"])][:6]:
            sections[0]["bullets"].append({"text": f"{l['speaker']}: {l['text']}", "source": "transcript", "ref": f"L{l['n']}"})
    decisions, actions, raid_out = [], [], []
    for l in lines:
        text, ref = l["text"], f"L{l['n']}"
        if DECISION.search(text):
            decisions.append({"text": text, "quote": text, "ref": ref})
        m = PROMISE.search(text)
        if m:
            due, _ = due_from(text[m.start():], on)
            actions.append({"owner": l["speaker"], "what": text, "due": due.isoformat() if due else "", "quote": text, "ref": ref})
        for kind in ("Issue", "Dependency", "Risk", "Assumption"):
            if RAID_PATTERNS[kind].search(text):
                match = max(raid, key=lambda r: overlap(r["Title"] + " " + r["Description"], text), default=None)
                if match is not None and overlap(match["Title"], text) >= 0.4:
                    raid_out.append({"op": "update", "type": match["Type"], "id": match["ID"], "title": match["Title"], "owner": match["Owner"],
                                     "rating": match["Rating"], "note": text, "quote": text, "ref": ref})
                else:
                    raid_out.append({"op": "new", "type": kind, "id": "", "title": text[:90], "owner": l["speaker"],
                                     "rating": "High" if HIGH.search(text) else "Medium", "note": "", "quote": text, "ref": ref})
                break
    who = ", ".join(a.split(" ")[0] for a in meeting.get("attendees", []) if side_of(a) == "them") or "all"
    body = [f"Hi {who},", "", f"Thanks for today. Notes from {meeting.get('title', 'the meeting')}:"]
    if decisions:
        body += ["", "Decisions"] + [f"- {d['text']}" for d in decisions]
    if actions:
        body += ["", "Actions"] + [f"- {a['owner']}: {a['what']}" for a in actions]
    body += ["", "Thanks"]
    return {"sections": sections, "decisions": decisions, "actions": actions, "raid": raid_out,
            "follow_up": {"subject": f"Notes: {meeting.get('title', '')} ({fmt_day(on)})", "body": "\n".join(body)}}


def jira_tickets(meeting: dict, enhanced: dict, project: str, side_of: Callable[[str], str]) -> List[dict]:
    """Draft Jira tickets for our side's action items. Built in code; never sent to Jira."""
    out = []
    label = re.sub(r"[^a-z0-9]+", "-", (meeting.get("account") or "internal").lower()).strip("-")
    for n, a in enumerate(enhanced.get("actions", [])):
        if side_of(a.get("owner", "")) != "us":
            continue
        is_bug = bool(re.search(r"\bbug\b|fix|broken|double[- ]charg|error", a.get("what", ""), re.I))
        out.append({"key": f"DRAFT-{n + 1}", "action": n, "project": project, "issue_type": "Bug" if is_bug else "Task",
                    "summary": re.sub(r"^(?:i'll|i will|we'll|we will)\s+", "", a.get("what", ""), flags=re.I)[:120].rstrip(".").capitalize(),
                    "description": f"From \"{meeting.get('title', '')}\" on {meeting.get('date', '')}.\n\nSaid in the meeting: \"{a.get('quote', '')}\"",
                    "assignee": a.get("owner", ""), "due": a.get("due", ""), "labels": ["from-minutes", label], "accepted": True})
    return out


def apply_raid(rows: List[dict], updates: List[dict], meeting: dict) -> List[dict]:
    """The RAID log with the accepted updates applied: notes appended to existing items, new items added."""
    from .sources import next_raid_id

    out = [dict(r) for r in rows]
    day = meeting.get("date", "")
    for u in updates:
        if not u.get("accepted", True):
            continue
        if u["op"] == "update":
            row = next((r for r in out if r["ID"] == u["id"]), None)
            if row is not None:
                note = f"{day}: {u.get('note') or u.get('quote')}"
                row["Notes"] = (row["Notes"] + " | " if row["Notes"] else "") + note
                row["Last updated"] = day
        elif u.get("type") in RAID_TYPES:
            out.append({"ID": next_raid_id(out, u["type"]), "Type": u["type"], "Title": u["title"], "Description": f"Raised in {meeting.get('title', '')}: \"{u.get('quote', '')}\"",
                        "Owner": u.get("owner", ""), "Status": "Open", "Rating": u.get("rating", ""), "Raised": day, "Due": "", "Last updated": day, "Notes": ""})
    return out


def ensure_ids(enhanced: Dict) -> Dict:
    for kind in ("decisions", "actions", "raid"):
        for n, item in enumerate(enhanced.get(kind) or []):
            item.setdefault("accepted", True)
            item["uid"] = f"{kind[0]}{n}"
    return enhanced
