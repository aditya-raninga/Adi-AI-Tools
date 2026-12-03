"""Claude's jobs in Minutes, and the checks every answer must pass.

1. Enhance: rough notes + transcript -> clean notes (your lines kept and marked), decisions, action items with owners and
   dates, RAID updates against your existing log, and a follow-up email draft. One structured call at medium effort.
2. Ask: questions across all your meetings, answered by an agent loop with read-only tools (search, read meeting).

Checks: every line ref (L12) must exist and its quote must be word for word on that line; a bullet marked as yours must
really come from your notes; owners must be attendees; dates must be YYYY-MM-DD; RAID updates must point at real log
ids; numbers and month-day dates must appear in the notes or the transcript. Failures go back to Claude once; if the
answer still fails, the rule-based enhance is used. Transcripts are third-party text: wrapped with untrusted() and
scanned with GuardLog.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .sources import RAID_TYPES
from .text import REF_RE, norm, overlap, parse_day, quote_in, ungrounded, words

S = {"type": "string"}


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


ENHANCE_SCHEMA = _obj({
    "sections": {"type": "array", "items": _obj({"heading": S, "bullets": {"type": "array", "items": _obj({
        "text": S, "source": {"type": "string", "enum": ["notes", "transcript"]}, "ref": S})}})},
    "decisions": {"type": "array", "items": _obj({"text": S, "quote": S, "ref": S})},
    "actions": {"type": "array", "items": _obj({"owner": S, "what": S, "due": S, "quote": S, "ref": S})},
    "raid": {"type": "array", "items": _obj({"op": {"type": "string", "enum": ["new", "update"]}, "type": {"type": "string", "enum": RAID_TYPES},
                                             "id": S, "title": S, "owner": S, "rating": {"type": "string", "enum": ["High", "Medium", "Low", ""]},
                                             "note": S, "quote": S, "ref": S})},
    "follow_up": _obj({"subject": S, "body": S}),
})
ASK_SCHEMA = _obj({"answer": S, "citations": {"type": "array", "items": S}})

ENHANCE_SYSTEM = """You turn a project lead's rough meeting notes and the meeting transcript into clean, useful notes.
- sections: keep the lead's own structure and headings. Every line the lead wrote stays, lightly tidied, with source "notes" and ref "". Add the important detail they missed from the transcript as extra bullets with source "transcript" and ref = the line ref (like L7). Short, plain sentences. If the lead wrote no notes, use 3-4 sensible headings.
- decisions: agreed choices only, each with the exact quote (word for word, at most 30 words) and its line ref.
- actions: every promise or agreed task. owner = the person who will do it (an attendee); what starts with a verb; due = YYYY-MM-DD worked out from the meeting date, or "" if no date was said; quote + ref.
- raid: risks, assumptions, issues and dependencies raised. If one matches an item already in the RAID log, use op "update" with that id and a short note on what changed; otherwise op "new" with id "". quote + ref.
- follow_up: a short email the lead could send to the attendees: decisions and actions with owners and dates. A draft only.
Use only names, numbers, dates and ids that appear in the notes, the transcript or the RAID log."""

ASK_SYSTEM = """You answer a project lead's question about their past meetings. Use the tools to search and read meetings.
Answer in 1-3 sentences and cite every meeting line you used as meeting_id:L<n> (for example kes-weekly-1110:L4). Use only what the tools returned."""


def transcript_text(lines: Sequence[dict]) -> str:
    return "\n".join(f"L{l['n']} {l['speaker']}: {l['text']}" for l in lines)


def enhance_problems(raw: dict, meeting: dict, raid: List[dict]) -> List[str]:
    p: List[str] = []
    lines = {f"L{l['n']}": l for l in meeting.get("transcript") or []}
    notes = meeting.get("notes", "")
    source = notes + "\n" + transcript_text(lines.values()) + "\n" + meeting.get("date", "")
    attendees = [norm(a) for a in meeting.get("attendees", [])]
    known = set(attendees) | {a.split(" ")[0] for a in attendees}
    ids = {r["ID"] for r in raid}

    def check_ref(where: str, ref: str, quote: str) -> None:
        line = lines.get(ref)
        if line is None:
            p.append(f"{where}: line {ref or '(none)'} does not exist in the transcript")
        elif quote and not quote_in(quote, line["text"]):
            p.append(f'{where}: the quote "{quote[:70]}" is not word for word on line {ref}')

    for si, sec in enumerate(raw.get("sections") or [], 1):
        for bi, b in enumerate(sec.get("bullets") or [], 1):
            where = f"section {si} bullet {bi}"
            if b.get("source") == "notes":
                if not notes.strip() or overlap(b.get("text", ""), notes) < 0.6:
                    p.append(f"{where}: marked as the lead's own note, but it is not in their notes")
            else:
                if b.get("ref") not in lines:
                    p.append(f"{where}: line {b.get('ref') or '(none)'} does not exist in the transcript")
                p += ungrounded(b.get("text", ""), source, where)
    for kind in ("decisions", "actions", "raid"):
        for n, item in enumerate(raw.get(kind) or [], 1):
            check_ref(f"{kind} #{n}", item.get("ref", ""), item.get("quote", ""))
            p += ungrounded(item.get("text", "") or item.get("what", "") or item.get("title", "") + " " + item.get("note", ""), source, f"{kind} #{n}")
    for n, a in enumerate(raw.get("actions") or [], 1):
        o = norm(a.get("owner", ""))
        if o not in known and o.split(" ")[0] not in known:
            p.append(f'actions #{n}: owner "{a.get("owner")}" is not an attendee')
        if a.get("due") and (not re.fullmatch(r"20\d\d-\d\d-\d\d", a["due"]) or not parse_day(a["due"])):
            p.append(f"actions #{n}: due must be YYYY-MM-DD or empty")
    for n, r in enumerate(raw.get("raid") or [], 1):
        if r.get("op") == "update" and r.get("id") not in ids:
            p.append(f"raid #{n}: {r.get('id') or '(no id)'} is not in the RAID log")
    fu = raw.get("follow_up") or {}
    p += ungrounded(fu.get("subject", "") + "\n" + fu.get("body", ""), source, "follow_up")
    for ref in REF_RE.findall(fu.get("body", "")):
        if ref not in ids and ref not in source:
            p.append(f"follow_up mentions {ref}, which is not in the notes, transcript or RAID log")
    return p


def enhance_live(engine: Engine, meeting: dict, raid: List[dict], guard: GuardLog) -> Optional[dict]:
    lines = meeting.get("transcript") or []
    guard.scan(f"meeting \"{meeting.get('title', '')}\"", transcript_text(lines))
    raid_block = "\n".join(f"{r['ID']} | {r['Type']} | {r['Title']} | owner {r['Owner'] or '-'} | {r['Status']} | {r['Rating']}" for r in raid)
    user = (f"Meeting: {meeting.get('title')} on {meeting.get('date')} ({meeting.get('template', 'client')} meeting). "
            f"Attendees: {', '.join(meeting.get('attendees', []))}.\n\nThe lead's rough notes:\n" +
            (untrusted(meeting.get("notes", ""), "lead's notes") if meeting.get("notes", "").strip() else "(none)") +
            "\n\nTranscript:\n" + untrusted(transcript_text(lines), "meeting transcript"))
    system = system_blocks(ENHANCE_SYSTEM, shared="Current RAID log:\n" + (raid_block or "(empty)"))
    raw = engine.ask("enhance", system, user, ENHANCE_SCHEMA, effort="medium", thinking=True,
                     validate=lambda r: enhance_problems(r, meeting, raid))
    return raw if not enhance_problems(raw, meeting, raid) else None


# ----------------------------------------------------------------------------- ask


def search_meetings(meetings: Sequence[dict], query: str, limit: int = 8) -> List[dict]:
    q = set(words(query))
    hits = []
    for m in meetings:
        title_bonus = len(q & set(words(m.get("title", "") + " " + m.get("account", ""))))
        for l in m.get("transcript") or []:
            s = len(q & set(words(l["text"]))) + 0.5 * title_bonus
            if s >= 1.5:
                hits.append((s, {"ref": f"{m['id']}:L{l['n']}", "meeting": m["title"], "date": m.get("date", ""), "text": f"{l['speaker']}: {l['text']}"}))
    hits.sort(key=lambda x: (-x[0], x[1]["date"]), reverse=False)
    return [h for _, h in hits[:limit]]


def ask_problems(raw: dict, meetings: Sequence[dict]) -> List[str]:
    refs = {f"{m['id']}:L{l['n']}" for m in meetings for l in m.get("transcript") or []}
    p = [f"citation {c} is not a meeting line" for c in raw.get("citations") or [] if c not in refs]
    if not raw.get("citations"):
        p.append("the answer cites nothing")
    source = "\n".join(transcript_text(m.get("transcript") or []) + "\n" + m.get("notes", "") for m in meetings)
    p += ungrounded(raw.get("answer", ""), source, "answer")
    return p


def ask_live(engine: Engine, meetings: Sequence[dict], question: str, guard: GuardLog) -> Optional[dict]:
    guard.scan("question", question)

    def search(query: str) -> list:
        return search_meetings(meetings, query)

    def read_meeting(meeting_id: str) -> dict:
        m = next((x for x in meetings if x["id"] == meeting_id), None)
        if m is None:
            raise ValueError(f"no meeting {meeting_id}")
        return {"id": m["id"], "title": m["title"], "date": m.get("date"), "attendees": m.get("attendees"),
                "transcript": untrusted(transcript_text(m.get("transcript") or []), "meeting transcript")}

    def list_meetings() -> list:
        return [{"id": m["id"], "title": m["title"], "date": m.get("date"), "account": m.get("account", "")} for m in meetings]

    tools = [Tool("search", "Keyword search across every meeting transcript. Returns refs like id:L4 with the line.", {"query": S}, search),
             Tool("read_meeting", "Read one meeting's full transcript by id.", {"meeting_id": S}, read_meeting),
             Tool("list_meetings", "List all meetings with ids, titles and dates.", {}, list_meetings)]
    raw, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), f"Question: {question}", tools, ASK_SCHEMA, effort="medium", max_turns=6)
    if ask_problems(raw, meetings):
        return None
    raw["trace"] = [t["tool"] for t in trace]
    return raw


def ask_offline(meetings: Sequence[dict], question: str) -> dict:
    hits = search_meetings(meetings, question, 4)
    if not hits:
        return {"answer": "Nothing in your meetings matches that. Try a name, a client or a topic.", "citations": [], "mode": "search"}
    return {"answer": " ".join(f"{h['meeting']} ({h['date']}): {h['text']}" for h in hits[:3]), "citations": [h["ref"] for h in hits[:3]],
            "mode": "search", "matches": hits}
