"""Claude's two jobs, their checks, and what happens without Claude.

1. Project suggestions: for activity no rule could match (a calendar event called "Sync", a commit in an unknown
   repo), Claude picks a project from the list and must quote the words in the event or message that justify it.
   Without Claude these stay as "needs a project" for you to choose.
2. Timesheet notes: one short, client-friendly line per drafted entry, written only from that entry's evidence.
   Every ticket key and number in a note must appear in the evidence. Without Claude the note is a plain list
   of the meetings, tickets and commits.

Hours are never set by Claude: code computes them from the evidence. Failed answers go back to Claude once
(the repair loop); anything still failing is dropped. Event titles, commit messages and ticket text are wrapped
as untrusted data and scanned for injected instructions.
"""
from __future__ import annotations

import re
from typing import Dict, List

from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .data import KEY_RE, Dataset, Signal

S = {"type": "string"}
NUM_RE = re.compile(r"(?<![A-Za-z\d.])\d[\d,]*(?:\.\d+)?")


def nrm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("’", "'")).strip().lower()


def numbers(t: str) -> List[str]:
    return [m.group(0).replace(",", "") for m in NUM_RE.finditer(t or "")]


# ----------------------------------------------------------------------------- 1. project suggestions

CLASSIFY_SYSTEM = """You assign work activity to client projects for an agency's timesheets.
For each activity item, choose the project it most likely belongs to, from the list given, or "none" if the item
does not say enough. reason_quote must be words copied exactly from the item's text or attendees that justify the choice.
Never guess from the time of day alone."""


def classify_schema(project_ids: List[str]) -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["assignments"], "properties": {"assignments": {
        "type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["item_id", "project_id", "reason_quote"],
                                   "properties": {"item_id": S, "project_id": {"type": "string", "enum": project_ids + ["none"]}, "reason_quote": S}}}}}


def classify_prompt(items: List[Signal], ds: Dataset, guard: GuardLog) -> str:
    projects = "\n".join(f"- {p.id}: {p.name} for {p.client}; keywords {', '.join(p.keywords) or '-'}; repos {', '.join(p.repos) or '-'}"
                         for p in ds.projects)
    lines = []
    for s in items:
        guard.scan(f"{s.person}: {s.kind} {s.ref or s.id}", s.text)
        lines.append(f"[{s.id}] {s.person} {s.start:%a %d %b %H:%M} {s.kind}: {s.text}" + (f" | repo {s.repo}" if s.repo else "")
                     + (f" | attendees {', '.join(s.attendees)}" if s.attendees else ""))
    return "PROJECTS:\n" + projects + "\n\nUNMATCHED ACTIVITY:\n" + untrusted("\n".join(lines), "calendar, commits and tickets")


def classify_problems(raw: dict, items: Dict[str, Signal], ds: Dataset) -> List[str]:
    out = []
    ids = {p.id for p in ds.projects}
    for a in raw.get("assignments") or []:
        s = items.get(a.get("item_id", ""))
        if s is None:
            out.append(f"item {a.get('item_id')} is not one of the unmatched items.")
            continue
        if a.get("project_id") == "none":
            continue
        if a.get("project_id") not in ids:
            out.append(f"{s.id}: project {a.get('project_id')} does not exist.")
        q = nrm(a.get("reason_quote", ""))
        hay = nrm(s.text + " " + " ".join(s.attendees) + " " + s.repo)
        if len(q) < 3 or q not in hay:
            out.append(f'{s.id}: reason_quote "{a.get("reason_quote", "")[:60]}" is not in the item\'s own text.')
    return out


def clean_assignments(raw: dict, items: Dict[str, Signal], ds: Dataset) -> Dict[str, dict]:
    out = {}
    for a in raw.get("assignments") or []:
        if a.get("project_id") == "none" or classify_problems({"assignments": [a]}, items, ds):
            continue
        out[a["item_id"]] = {"project": a["project_id"], "reason": a["reason_quote"]}
    return out


# ----------------------------------------------------------------------------- 2. timesheet notes

NOTES_SYSTEM = """You write timesheet notes for an agency's time entries, the way a client would like to read them on an invoice.
For each entry write one line (at most 140 characters) describing the work, using only the evidence listed for it.
Mention ticket keys only if they are in that entry's evidence. Do not add numbers that are not in the evidence. Do not mention hours."""
NOTES_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["notes"], "properties": {"notes": {
    "type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["draft_id", "note"],
                               "properties": {"draft_id": S, "note": S}}}}}


def evidence_text(d: dict, by_id: Dict[str, Signal]) -> str:
    return "\n".join(f"  [{s.id}] {s.kind} {s.start:%H:%M}: {s.text}" + (f" (repo {s.repo})" if s.repo else "")
                     for s in (by_id[i] for i in d["evidence"] if i in by_id))


def notes_prompt(drafts: List[dict], by_id: Dict[str, Signal], guard: GuardLog) -> str:
    blocks = []
    for d in drafts:
        for i in d["evidence"]:
            if i in by_id:
                guard.scan(f"{d['person']} {d['date']}: {by_id[i].kind} {by_id[i].ref or i}", by_id[i].text)
        blocks.append(f"ENTRY {d['id']}: {d['person']}, {d['date']}, project {d['project_name'] or 'unassigned'}\n" + evidence_text(d, by_id))
    return untrusted("\n\n".join(blocks), "activity evidence")


def notes_problems(raw: dict, drafts: Dict[str, dict], by_id: Dict[str, Signal]) -> List[str]:
    out = []
    for n in raw.get("notes") or []:
        d = drafts.get(n.get("draft_id", ""))
        if d is None:
            out.append(f"draft {n.get('draft_id')} does not exist.")
            continue
        note = n.get("note", "")
        ev = evidence_text(d, by_id)
        if len(note) > 160 or not note.strip():
            out.append(f"{d['id']}: the note must be one line of at most 140 characters.")
        bad_keys = [k for k in KEY_RE.findall(note) if k not in ev]
        if bad_keys:
            out.append(f"{d['id']}: ticket {', '.join(bad_keys)} is not in this entry's evidence.")
        bad_nums = [x for x in numbers(note) if x not in numbers(ev)]
        if bad_nums:
            out.append(f"{d['id']}: the number(s) {', '.join(bad_nums)} are not in the evidence.")
        if re.search(r"\b\d+(\.\d+)?\s*(h|hrs?|hours?)\b", note, re.I):
            out.append(f"{d['id']}: do not mention hours; the tool computes them.")
    return out


def clean_notes(raw: dict, drafts: Dict[str, dict], by_id: Dict[str, Signal]) -> Dict[str, str]:
    out = {}
    for n in raw.get("notes") or []:
        if not notes_problems({"notes": [n]}, drafts, by_id):
            out[n["draft_id"]] = n["note"].strip()
    return out


class Analyst:
    def __init__(self, engine: Engine):
        self.engine = engine

    def classify(self, items: List[Signal], ds: Dataset, guard: GuardLog) -> dict:
        by = {s.id: s for s in items}
        return self.engine.ask("project suggestions", system_blocks(CLASSIFY_SYSTEM), classify_prompt(items, ds, guard),
                               classify_schema([p.id for p in ds.projects]), effort="low", validate=lambda r: classify_problems(r, by, ds))

    def notes(self, drafts: List[dict], by_id: Dict[str, Signal], guard: GuardLog) -> dict:
        dmap = {d["id"]: d for d in drafts}
        return self.engine.ask("timesheet notes", system_blocks(NOTES_SYSTEM), notes_prompt(drafts, by_id, guard), NOTES_SCHEMA,
                               effort="low", validate=lambda r: notes_problems(r, dmap, by_id))
