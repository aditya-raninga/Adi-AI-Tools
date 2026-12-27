"""Boards, templates and everything computed in code: layout, votes, cluster ranking, the rule-based clustering and actions,
imports and exports.

- A board has frames (the template's columns or quadrants), sticky notes, clusters and actions.
- Votes are counted here: each participant has a fixed number of dots; cluster scores are the sum of their notes' votes.
- Priority clusters (the ones that must get an action) are ranked in code: the top three clusters by votes in the template's
  problem frames, ties broken by size.
- "Tidy" lays out each frame in code: clusters first (most votes first), each starting a new row, then loose notes.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

NOTE_W, NOTE_H, GAP, PAD, HEAD = 170, 112, 12, 16, 64
FRAME_W = PAD * 2 + NOTE_W * 3 + GAP * 2
COLORS = ["yellow", "pink", "blue", "green", "purple", "orange"]

TEMPLATES: Dict[str, dict] = {
    "kickoff": {"name": "Project kick-off", "layout": "row", "problem": ["F4"], "stages": [
        ["Goals and scope", 10, "Everyone writes what success looks like and what is in and out."],
        ["Risks and questions", 10, "What could stop us, and what we need to ask the client."],
        ["Group and vote", 6, "Cluster similar notes; everyone places their dots on the biggest risks."],
        ["Owners and dates", 10, "Every top risk leaves the room with an owner and a date."]],
        "frames": [["Goals", "yellow", "What does success look like?"], ["In scope", "green", "What we will deliver"],
                   ["Out of scope", "blue", "What we will not do (yet)"], ["Risks and unknowns", "pink", "What could stop us?"],
                   ["Questions for the client", "purple", "What do we need to find out?"]]},
    "premortem": {"name": "Pre-mortem", "layout": "row", "problem": ["F1"], "stages": [
        ["Imagine it failed", 8, "It is six months from now and the project failed. Write down why, one reason per note."],
        ["Warning signs", 6, "What would we see early if it were going wrong?"],
        ["Group and vote", 6, "Cluster the causes; dot-vote the most likely ones."],
        ["Prevent it", 10, "Turn the top causes into actions with owners."]],
        "frames": [["It failed because...", "pink", "One reason per note"], ["Early warning signs", "orange", "What we would see first"],
                   ["What we will do now", "green", "Preventive actions"]]},
    "retro": {"name": "Retrospective", "layout": "row", "problem": ["F2"], "stages": [
        ["Silent writing", 5, "Everyone writes notes on their own first."],
        ["Group", 5, "Cluster similar notes and name each cluster."],
        ["Dot vote", 3, "Each person places their dots on what matters most."],
        ["Decide actions", 10, "The top-voted problems become actions with an owner and a date."]],
        "frames": [["Went well", "green", "Keep doing"], ["Didn't go well", "pink", "What hurt"], ["Ideas", "blue", "Try next time"],
                   ["Actions", "yellow", "Owner and date on every one"]]},
    "stakeholder": {"name": "Stakeholder map", "layout": "grid", "problem": ["F1", "F2"], "stages": [
        ["Name people", 8, "One note per person or group: name, role, what they care about."],
        ["Place them", 6, "Drag each person to the quadrant for their influence and interest."],
        ["Prioritise", 4, "Dot-vote who most needs attention."],
        ["Engagement plan", 10, "One concrete next step per key person, with an owner and a date."]],
        "frames": [["Manage closely", "pink", "High influence, high interest"], ["Keep satisfied", "orange", "High influence, lower interest"],
                   ["Keep informed", "blue", "Lower influence, high interest"], ["Monitor", "green", "Lower influence, lower interest"]]},
}

STOP = set("""a an the and or but for with that this from have has were will into about after again their they them still what when
which would could should there here your ours our you are was its not can just also very more most some any all each every only
need needs want wants like make made use using used get gets per one two nobody went took kept never first last week weeks team day days time late early""".split())


def words(text: str) -> List[str]:
    return [w.rstrip("s") for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in STOP]


def by_id(items: List[dict]) -> Dict[str, dict]:
    return {x["id"]: x for x in items}


def next_id(items: List[dict], prefix: str) -> str:
    nums = [int(m.group(1)) for x in items for m in [re.match(rf"{prefix}(\d+)$", x.get("id", ""))] if m]
    return f"{prefix}{(max(nums) + 1 if nums else 1)}"


def frames_for(template: str) -> List[dict]:
    t = TEMPLATES[template]
    out = []
    for n, (title, color, hint) in enumerate(t["frames"]):
        if t["layout"] == "grid":
            w, hgt = FRAME_W + NOTE_W + GAP, 560
            x, y = 40 + (n % 2) * (w + 40), 40 + (n // 2) * (hgt + 40)
        else:
            per_row = 2 if len(t["frames"]) == 4 else 3
            w, hgt = FRAME_W, 560
            x, y = 40 + (n % per_row) * (FRAME_W + 40), 40 + (n // per_row) * (hgt + 40)
        out.append({"id": f"F{n + 1}", "title": title, "color": color, "hint": hint, "x": x, "y": y, "w": w, "h": hgt})
    return out


def new_board(bid: str, title: str, template: str, client: str, day: str, participants: List[dict]) -> dict:
    if template not in TEMPLATES:
        raise ValueError(f"template must be one of {', '.join(TEMPLATES)}")
    return {"id": bid, "title": title.strip()[:120] or TEMPLATES[template]["name"], "template": template, "client": client.strip()[:80],
            "date": day or date.today().isoformat(), "participants": participants, "frames": frames_for(template), "notes": [],
            "clusters": [], "actions": [], "facilitation": None, "stage": 0}


def frame_at(board: dict, x: float, y: float) -> str:
    cx, cy = x + NOTE_W / 2, y + NOTE_H / 2
    for f in board["frames"]:
        if f["x"] <= cx <= f["x"] + f["w"] and f["y"] <= cy <= f["y"] + f["h"]:
            return f["id"]
    return ""


def free_spot(board: dict, frame_id: str) -> Tuple[float, float]:
    f = by_id(board["frames"]).get(frame_id) or board["frames"][0]
    cols = max(1, int((f["w"] - 2 * PAD + GAP) // (NOTE_W + GAP)))
    taken = {(round(n["x"]), round(n["y"])) for n in board["notes"]}
    for k in range(200):
        x = f["x"] + PAD + (k % cols) * (NOTE_W + GAP)
        y = f["y"] + HEAD + (k // cols) * (NOTE_H + GAP)
        if (round(x), round(y)) not in taken:
            return x, y
    return f["x"] + PAD, f["y"] + HEAD


def add_note(board: dict, text: str, author: str, frame_id: str = "", x: Optional[float] = None, y: Optional[float] = None,
             color: str = "") -> dict:
    if x is None or y is None:
        frame_id = frame_id if frame_id in by_id(board["frames"]) else board["frames"][0]["id"]
        x, y = free_spot(board, frame_id)
    else:
        frame_id = frame_at(board, x, y)
    fr = by_id(board["frames"]).get(frame_id)
    note = {"id": next_id(board["notes"], "n"), "text": text.strip()[:280], "author": author.strip()[:60], "x": round(x), "y": round(y),
            "frame": frame_id, "color": color if color in COLORS else (fr["color"] if fr else "yellow"), "votes": {}}
    board["notes"].append(note)
    return note


def note_votes(n: dict) -> int:
    return sum(int(v) for v in (n.get("votes") or {}).values())


def votes_used(board: dict, voter: str) -> int:
    return sum(int((n.get("votes") or {}).get(voter, 0)) for n in board["notes"])


def vote(board: dict, note_id: str, voter: str, delta: int, per_person: int) -> Tuple[bool, str]:
    n = by_id(board["notes"]).get(note_id)
    if n is None:
        return False, f"unknown note {note_id}"
    if voter not in [p["name"] for p in board["participants"]]:
        return False, f"{voter} is not a participant on this board"
    cur = int(n["votes"].get(voter, 0))
    if delta > 0 and votes_used(board, voter) >= per_person:
        return False, f"{voter} has used all {per_person} votes"
    new = max(0, cur + (1 if delta > 0 else -1))
    if new:
        n["votes"][voter] = new
    else:
        n["votes"].pop(voter, None)
    return True, ""


def ranked_clusters(board: dict) -> List[dict]:
    notes = by_id(board["notes"])
    out = []
    for c in board["clusters"]:
        members = [notes[i] for i in c["note_ids"] if i in notes]
        frame = members[0]["frame"] if members else ""
        out.append({**c, "votes": sum(note_votes(m) for m in members), "size": len(members), "frame": frame})
    out.sort(key=lambda c: (-c["votes"], -c["size"], c["id"]))
    for n, c in enumerate(out, 1):
        c["rank"] = n
    return out


def priority_clusters(board: dict, top: int = 3) -> List[dict]:
    problem = TEMPLATES[board["template"]]["problem"]
    return [c for c in ranked_clusters(board) if c["frame"] in problem][:top]


def layout(board: dict) -> None:
    """Tidies every frame: clusters (most votes first, each from a new row), then loose notes."""
    notes = by_id(board["notes"])
    clustered = {i for c in board["clusters"] for i in c["note_ids"]}
    for f in board["frames"]:
        cols = max(1, int((f["w"] - 2 * PAD + GAP) // (NOTE_W + GAP)))
        groups = [[notes[i] for i in c["note_ids"] if i in notes and notes[i]["frame"] == f["id"]] for c in ranked_clusters(board)]
        groups = [sorted(g, key=lambda n: -note_votes(n)) for g in groups if g]
        loose = [n for n in board["notes"] if n["frame"] == f["id"] and n["id"] not in clustered]
        row = 0
        for g in groups + ([loose] if loose else []):
            for k, n in enumerate(g):
                n["x"] = f["x"] + PAD + (k % cols) * (NOTE_W + GAP)
                n["y"] = f["y"] + HEAD + 18 + (row + k // cols) * (NOTE_H + GAP + 26)
            row += (len(g) + cols - 1) // cols
        need = HEAD + 30 + row * (NOTE_H + GAP + 26)
        f["h"] = max(560, need)
    # frames in a row share one height; rows below move down so frames never overlap
    rows: Dict[float, List[dict]] = {}
    for f in board["frames"]:
        rows.setdefault(f.get("y0", f["y"]), []).append(f)
    y = 40.0
    for y0 in sorted(rows):
        hgt = max(f["h"] for f in rows[y0])
        for f in rows[y0]:
            f["y0"] = y0
            dy = y - f["y"]
            if dy:
                for n in board["notes"]:
                    if n["frame"] == f["id"]:
                        n["y"] += dy
            f["y"], f["h"] = y, hgt
        y += hgt + 40


def apply_clusters(board: dict, raw: dict, by: str) -> List[dict]:
    board["clusters"] = [{"id": f"c{n + 1}", "label": c["label"].strip()[:60], "summary": (c.get("summary") or "").strip()[:240],
                          "note_ids": list(dict.fromkeys(c["note_ids"])), "by": by} for n, c in enumerate(raw.get("clusters") or [])]
    layout(board)
    return board["clusters"]


# ----------------------------------------------------------------------------- rule-based fallbacks


def rule_clusters(board: dict) -> dict:
    """Groups notes in the same frame that share a meaningful word; the shared words become the label."""
    out = []
    for f in board["frames"]:
        notes = [n for n in board["notes"] if n["frame"] == f["id"]]
        ws = {n["id"]: set(words(n["text"])) for n in notes}
        used = set()
        for a in notes:
            if a["id"] in used:
                continue
            group = [a]
            for b in notes:
                if b["id"] != a["id"] and b["id"] not in used and ws[a["id"]] & ws[b["id"]]:
                    group.append(b)
            if len(group) >= 2:
                common: Dict[str, int] = {}
                for n in group:
                    for w in ws[n["id"]]:
                        common[w] = common.get(w, 0) + 1
                top = sorted(common.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
                label = " and ".join(w for w, _ in top).capitalize()
                out.append({"label": label, "summary": f"{len(group)} notes mention {top[0][0]}.", "note_ids": [n["id"] for n in group]})
                used |= {n["id"] for n in group}
    return {"clusters": out}


def rule_actions(board: dict) -> dict:
    owners = [p["name"] for p in board["participants"]]
    due = (date.fromisoformat(board["date"]) + timedelta(days=14)).isoformat()
    notes = by_id(board["notes"])
    acts = []
    for n, c in enumerate(priority_clusters(board)):
        top = max((notes[i] for i in c["note_ids"] if i in notes), key=note_votes)
        acts.append({"title": f"Address: {c['label']}", "owner": "to be agreed", "due": due, "note_ids": c["note_ids"][:4],
                     "acceptance": f"A plan for \"{top['text'][:90]}\" is agreed and shared."})
    return {"actions": acts, "_owners": owners}


# ----------------------------------------------------------------------------- import / export


def parse_notes(fmt: str, text: str) -> Tuple[List[dict], List[str]]:
    errors: List[str] = []
    if fmt == "json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            return [], [f"Not valid JSON: {exc}"]
        rows = data.get("notes", []) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return [], ["JSON must be a list of notes (or {\"notes\": [...]})."]
        rows = [r for r in rows if isinstance(r, dict)]
    else:
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        if "text" not in [c.strip().lower() for c in (reader.fieldnames or [])]:
            return [], ["The CSV needs a 'text' column. Use templates/notes_template.csv."]
        rows = []
        for n, row in enumerate(reader, 1):
            if None in row:
                errors.append(f"Row {n}: too many CSV fields, skipped. Quote text containing commas.")
                continue
            rows.append({k.strip().lower(): (v or "").strip() for k, v in row.items()})
    out = []
    for n, r in enumerate(rows, 1):
        t = str(r.get("text") or "").strip()
        if not t:
            errors.append(f"Row {n}: no text, skipped.")
            continue
        out.append({"text": t[:280], "author": str(r.get("author") or "").strip()[:60], "frame": str(r.get("frame") or "").strip()})
    return out, errors


def _csv(rows: List[List[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def export(board: dict, kind: str) -> Tuple[str, str, str]:
    notes = by_id(board["notes"])
    slug = re.sub(r"[^a-z0-9]+", "-", board["title"].lower()).strip("-")[:40] or "board"
    if kind == "backlog.csv":
        rows = [["Summary", "Issue Type", "Assignee", "Due date", "Labels", "Description"]]
        for a in board["actions"]:
            src = "\n".join(f'- "{notes[i]["text"]}" ({notes[i]["author"]})' for i in a["note_ids"] if i in notes)
            rows.append([a["title"], "Task", "" if a["owner"] == "to be agreed" else a["owner"], a["due"], "workshop," + board["template"],
                         f"{a.get('acceptance', '')}\n\nFrom the {TEMPLATES[board['template']]['name'].lower()} \"{board['title']}\" on {board['date']}.\n{src}"])
        return f"{slug}-backlog.csv", "text/csv", _csv(rows)
    if kind == "backlog.json":
        items = [{"summary": a["title"], "type": "Task", "assignee": a["owner"], "due": a["due"], "acceptance": a.get("acceptance", ""),
                  "source_notes": [notes[i]["text"] for i in a["note_ids"] if i in notes]} for a in board["actions"]]
        return f"{slug}-backlog.json", "application/json", json.dumps({"board": board["title"], "items": items}, indent=1, ensure_ascii=False)
    if kind == "summary.md":
        lines = [f"# {board['title']}", "", f"{TEMPLATES[board['template']]['name']} · {board['client']} · {board['date']}",
                 "", "Participants: " + ", ".join(p["name"] for p in board["participants"]), ""]
        for f in board["frames"]:
            lines += [f"## {f['title']}", ""]
            for c in [c for c in ranked_clusters(board) if c["frame"] == f["id"]]:
                lines.append(f"- **{c['label']}** ({c['votes']} votes): " + "; ".join(notes[i]["text"] for i in c["note_ids"] if i in notes))
            clustered = {i for c in board["clusters"] for i in c["note_ids"]}
            lines += [f"- {n['text']}" for n in board["notes"] if n["frame"] == f["id"] and n["id"] not in clustered]
            lines.append("")
        if board["actions"]:
            lines += ["## Actions", ""] + [f"- [ ] {a['title']} ({a['owner']}, by {a['due']})" for a in board["actions"]]
        return f"{slug}.md", "text/markdown", "\n".join(lines) + "\n"
    if kind == "board.json":
        return f"{slug}.json", "application/json", json.dumps(board, indent=1, ensure_ascii=False)
    raise ValueError("kind must be backlog.csv, backlog.json, summary.md or board.json")
