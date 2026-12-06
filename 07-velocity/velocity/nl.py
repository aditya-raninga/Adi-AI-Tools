"""The command bar without Claude: a rule-based reader for the common commands, plus plain-English search.

It turns text like "file a bug for Kestrel: driver map blank on Safari, urgent, assign Priya" into the same
planned operations Claude's agent produces (create / update / link / comment). Plans are always shown for
confirmation before anything changes, and every operation is validated by the store.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .config import OPEN_STATUSES, PRIORITIES, STATUS_LABEL
from .store import Store

ID_RE = re.compile(r"\b([A-Za-z]{2,6}-\d{1,6})\b")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
CREATE_RE = re.compile(r"^\s*(please\s+)?(create|new|add|file|log|open|raise|make)\b(?!\s+[A-Za-z]{2,6}-\d)", re.I)
QUESTION_RE = re.compile(r"^\s*(what|which|who|how|show|find|list|search|where|any|is|are)\b|\?\s*$", re.I)
STATUS_WORDS = [
    (r"\b(in[ -]?progress|start(ed)?|doing|working on)\b", "in_progress"),
    (r"\b(in[ -]?review|review|ready for review)\b", "in_review"),
    (r"\b(done|complete[d]?|finished|close[d]?|resolve[d]?|ship(ped)?)\b", "done"),
    (r"\b(cancel(l?ed)?|won'?t do|wontfix|drop(ped)?)\b", "canceled"),
    (r"\b(to ?do|todo|ready)\b", "todo"),
    (r"\b(backlog)\b", "backlog"),
    (r"\b(triage)\b", "triage"),
]
PRIORITY_WORDS = [(r"\b(urgent|p0|p1|asap|critical)\b", 1), (r"\b(high|p2)\b(?! level)", 2), (r"\b(medium|normal|p3)\b", 3),
                  (r"\b(low|p4)\b", 4), (r"\bno priority\b", 0)]
TYPE_WORDS = [(r"\bbugs?\b", "bug"), (r"\b(features?|stor(y|ies))\b", "feature"), (r"\bchores?\b", "chore"), (r"\bimprovements?\b", "improvement")]


def parse_when(text: str, today: date) -> Optional[str]:
    t = text.lower()
    m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", t)
    if m:
        return m.group(1)
    if re.search(r"\btomorrow\b", t):
        return (today + timedelta(days=1)).isoformat()
    if re.search(r"\btoday\b|\beod\b", t):
        return today.isoformat()
    if re.search(r"\bnext week\b", t):
        return (today + timedelta(days=7 - today.weekday())).isoformat()
    if re.search(r"\bend of (the )?month\b", t):
        nxt = (today.replace(day=28) + timedelta(days=4))
        return (nxt - timedelta(days=nxt.day)).isoformat()
    for n, wd in enumerate(WEEKDAYS):
        m = re.search(rf"\b(next\s+)?{wd[:3]}({wd[3:]})?\b", t)
        if m:
            ahead = (n - today.weekday()) % 7 or 7
            if m.group(1):
                ahead += 7 if ahead < 7 else 0
            return (today + timedelta(days=ahead)).isoformat()
    m = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")[a-z]*\b|\b(" + "|".join(MONTHS) + r")[a-z]*\s+(\d{1,2})\b", t)
    if m:
        day = int(m.group(1) or m.group(4))
        mon = MONTHS.index((m.group(2) or m.group(3))[:3]) + 1
        try:
            d = date(today.year, mon, day)
        except ValueError:
            return None
        if d < today - timedelta(days=60):
            d = date(today.year + 1, mon, day)
        return d.isoformat()
    return None


def _person_in(text: str, store: Store) -> Optional[dict]:
    t = text.lower()
    m = re.search(r"(?:assign(?:ed)?(?:\s+it)?(?:\s+to)?|owner|give(?:\s+it)?\s+to|@)\s*([a-z][a-z'-]+(?:\s+[a-z][a-z'-]+)?)", t)
    if m:
        for cand in (m.group(1), m.group(1).split()[0]):
            p = store.person(cand)
            if p:
                return p
    return None


def _project_in(text: str, store: Store) -> Optional[dict]:
    t = text.lower()
    for p in store.data["projects"]:
        client = (p.get("client") or "").lower()
        first = client.split()[0] if client else ""
        if p["name"].lower() in t or (client and client in t) or (first and re.search(rf"\b{re.escape(first)}\b", t)):
            return p
    return None


def _fields_from(text: str, store: Store, today: date, allow_status: bool = True) -> Dict[str, object]:
    t = text.lower()
    f: Dict[str, object] = {}
    for pat, val in PRIORITY_WORDS:
        if re.search(pat + r"(\s+priority)?", t):
            f["priority"] = val
            break
    if allow_status:
        for pat, val in STATUS_WORDS:
            if re.search(pat, t):
                f["status"] = val
                break
    who = _person_in(text, store)
    if who:
        f["assignee"] = who["id"]
    if re.search(r"\bunassign\b", t):
        f["assignee"] = None
    m = re.search(r"\b(\d+(?:\.\d)?)\s*(points?|pts?|pt)\b", t) or re.search(r"\bestimate[ds]?\s+(?:it\s+)?(?:at|to|as)?\s*(\d+(?:\.\d)?)\b", t)
    if m:
        f["estimate"] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))
    m = re.search(r"\b(due|by|deadline)\b(.{0,30})", t)
    if m:
        when = parse_when(m.group(2), today)
        if when:
            f["due"] = when
    if re.search(r"\b(this|current|active) cycle\b", t):
        f["cycle"] = "current"
    elif re.search(r"\bnext cycle\b", t):
        f["cycle"] = "next"
    m = re.search(r"\bcycle\s+(\d+)\b", t)
    if m and "cycle" not in f:
        f["cycle"] = m.group(1)
    labels = re.findall(r"#([a-z0-9][a-z0-9_-]{1,30})", t)
    if labels:
        f["labels"] = labels
    return f


def describe(op: dict, store: Store) -> str:
    """One plain sentence per planned operation, for the confirmation preview."""
    def fdesc(fields: dict) -> str:
        bits = []
        for k, v in fields.items():
            if k in ("title", "description"):
                continue
            if k == "priority":
                bits.append(f"priority {PRIORITIES.get(v, v)}")
            elif k == "status":
                bits.append(f"status {STATUS_LABEL.get(v, v)}")
            elif k == "assignee":
                p = store.person(v) if v else None
                bits.append(f"assignee {p['name'] if p else 'nobody'}")
            elif k == "project":
                p = store.project(v) if v else None
                bits.append(f"project {p['name'] if p else 'none'}")
            elif k == "cycle":
                c = store.cycle(str(v)) if v else None
                bits.append(f"cycle {c['name'] if c else 'none'}")
            elif k == "estimate":
                bits.append(f"estimate {v} pts")
            elif k == "labels":
                bits.append("labels " + ", ".join(v))
            else:
                bits.append(f"{k} {v}")
        return ", ".join(bits)
    kind = op.get("op")
    if kind == "create":
        f = op.get("fields") or {}
        extra = fdesc(f)
        return f"Create {f.get('type', 'issue')} “{f.get('title', '')}”" + (f" ({extra})" if extra else "")
    if kind == "update":
        return f"Update {op.get('id')}: {fdesc(op.get('fields') or {})}"
    if kind == "link":
        word = {"blocks": "blocks", "duplicates": "is a duplicate of (and is closed)", "relates": "relates to"}.get(op.get("type"), op.get("type"))
        name = lambda x: "the new issue" if str(x).startswith("new-") else x  # noqa: E731
        return f"Link {name(op.get('from'))} {word} {name(op.get('to'))}"
    if kind == "comment":
        return f"Comment on {op.get('id')}: “{(op.get('body') or '')[:80]}”"
    return str(op)


def search(store: Store, text: str, today: date, limit: int = 25) -> List[dict]:
    """Plain-English search: words, people, projects, priorities, statuses and 'overdue'/'unassigned'/'blocked'."""
    t = text.lower()
    who = None
    for p in store.data["people"]:
        if re.search(rf"\b{re.escape(p['name'].split()[0].lower())}('s)?\b", t):
            who = p
    proj = _project_in(text, store)
    pri = next((v for pat, v in PRIORITY_WORDS if re.search(pat, t)), None)
    status = next((v for pat, v in STATUS_WORDS if re.search(pat, t)), None)
    typ = next((v for pat, v in TYPE_WORDS if re.search(pat, t)), None)
    words = [w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 2 and w not in {
        "what", "which", "who", "how", "show", "find", "list", "search", "where", "any", "are", "the", "for", "with", "all", "open",
        "issues", "issue", "tickets", "ticket", "me", "about", "has", "have", "this", "that", "cycle", "current", "is", "and", "on", "in",
        "urgent", "high", "medium", "low", "priority", "bug", "bugs", "feature", "features", "overdue", "unassigned", "blocked",
        "assigned", "working", "doing", "progress", "review", "done", "todo", "triage", "backlog", "there", "our", "project", "projects"}]
    if who:
        words = [w for w in words if w not in who["name"].lower().split() and w != who["name"].split()[0].lower() + "s"]
    if proj:
        drop = set((proj.get("client") or "").lower().split()) | set(proj["name"].lower().split())
        words = [w for w in words if w not in drop]
    active = store.active_cycle(today)
    hits = []
    for i in store.issues:
        if status is None and i["status"] not in OPEN_STATUSES:
            continue
        if status and i["status"] != status:
            continue
        if who and i.get("assignee") != who["id"]:
            continue
        if proj and i.get("project") != proj["id"]:
            continue
        if pri is not None and i["priority"] != pri:
            continue
        if typ and i["type"] != typ:
            continue
        if "overdue" in t and not (i.get("due") and i["due"] < today.isoformat()):
            continue
        if "unassigned" in t and i.get("assignee"):
            continue
        if "blocked" in t and not any(r["type"] == "blocked_by" for r in i["relations"]):
            continue
        if re.search(r"\b(this|current|active) cycle\b", t) and (not active or i.get("cycle") != active["id"]):
            continue
        hay = (i["id"] + " " + i["title"] + " " + i.get("description", "") + " " + " ".join(i.get("labels", []))).lower()
        score = sum(1 for w in words if w in hay)
        if words and score == 0:
            continue
        hits.append((score, -i["priority"] if i["priority"] else -9, i))
    hits.sort(key=lambda x: (-x[0], x[1]), reverse=False)
    return [{"id": i["id"], "title": i["title"], "status": i["status"], "priority": i["priority"], "assignee": i.get("assignee")}
            for _, _, i in hits[:limit]]


def parse(text: str, store: Store, today: date) -> dict:
    """Returns {"kind": "plan"|"search"|"unknown", "ops": [...], "reply": str, "results": [...]}."""
    raw = (text or "").strip()
    if not raw:
        return {"kind": "unknown", "ops": [], "reply": "Type a command or a question.", "results": []}
    ids = [m.upper() for m in ID_RE.findall(raw)]
    known = [i for i in ids if store.issue(i)]
    missing = [i for i in ids if not store.issue(i)]
    low = raw.lower()

    if CREATE_RE.search(raw) and not known:
        body = raw
        title = ""
        if ":" in body:
            head, title = body.split(":", 1)
            title = re.split(r",|\s+-\s+|;", title.strip())[0]
            ctx = head + " " + body.split(":", 1)[1][len(title):]
        else:
            ctx = body
            title = re.sub(r"^\s*(please\s+)?(create|new|add|file|log|open|raise|make)\s+(an?\s+)?(new\s+)?(urgent\s+|high\s+|low\s+)?"
                           r"(bug|feature|chore|improvement|issue|ticket|task)?\s*(for\s+\w+\s*)?(to\s+|about\s+|that\s+)?", "", body, flags=re.I)
            title = re.split(r",|;|\s+(?:assign(?:ed)?|due|by|in (?:this|the next|next) cycle|priority)\b", title, flags=re.I)[0]
        fields: Dict[str, object] = {"title": title.strip(" .")}
        fields.update(_fields_from(ctx, store, today, allow_status=False))
        typ = next((v for pat, v in TYPE_WORDS if re.search(pat, ctx.lower())), None)
        if typ:
            fields["type"] = typ
        proj = _project_in(ctx, store)
        if proj:
            fields["project"] = proj["id"]
        fields.setdefault("status", "todo" if fields.get("cycle") else "backlog")
        if fields.get("type") == "bug":
            fields.setdefault("labels", ["bug"])
        op = {"op": "create", "fields": fields}
        errs = store.check_op(op)
        if not fields["title"]:
            return {"kind": "unknown", "ops": [], "reply": "What should the new issue be called? Try: new bug: <title>, urgent, assign Priya", "results": []}
        return {"kind": "plan", "ops": [op], "reply": describe(op, store) + ".", "problems": errs, "results": []}

    if QUESTION_RE.search(raw) and not re.search(r"\b(assign|move|mark|set|link|close|cancel|start|comment)\b", low):
        res = search(store, raw, today)
        return {"kind": "search", "ops": [], "reply": f"{len(res)} matching issue(s).", "results": res}

    if missing and not known:
        return {"kind": "unknown", "ops": [], "reply": f"I can't find {', '.join(missing)} in this workspace.", "results": [], "problems": [f"issue {m} does not exist" for m in missing]}

    ops: List[dict] = []
    if known:
        m = re.search(r"([A-Za-z]{2,6}-\d+)\s+(?:is\s+(?:a\s+)?)?(duplicates?|dupe of|duplicate of|blocks|is blocked by|blocked by|relates to|related to)\s+([A-Za-z]{2,6}-\d+)", raw, re.I)
        m2 = re.search(r"(?:mark|close)\s+([A-Za-z]{2,6}-\d+)\s+as\s+(?:a\s+)?(?:duplicate|dupe)\s+of\s+([A-Za-z]{2,6}-\d+)", raw, re.I)
        m3 = re.search(r"link\s+([A-Za-z]{2,6}-\d+)\s+(?:to|and|with)\s+([A-Za-z]{2,6}-\d+)", raw, re.I)
        if m2:
            ops.append({"op": "link", "from": m2.group(1).upper(), "type": "duplicates", "to": m2.group(2).upper()})
        elif m:
            rel = m.group(2).lower()
            a, b = m.group(1).upper(), m.group(3).upper()
            if "blocked" in rel:
                ops.append({"op": "link", "from": b, "type": "blocks", "to": a})
            elif "block" in rel:
                ops.append({"op": "link", "from": a, "type": "blocks", "to": b})
            elif "dup" in rel:
                ops.append({"op": "link", "from": a, "type": "duplicates", "to": b})
            else:
                ops.append({"op": "link", "from": a, "type": "relates", "to": b})
        elif m3:
            ops.append({"op": "link", "from": m3.group(1).upper(), "type": "relates", "to": m3.group(2).upper()})
        cm = re.search(r"comment(?:\s+on)?\s+([A-Za-z]{2,6}-\d+)\s*[:,-]\s*(.+)$", raw, re.I | re.S)
        if cm:
            ops.append({"op": "comment", "id": cm.group(1).upper(), "body": cm.group(2).strip()})
        if not ops:
            rest = ID_RE.sub(" ", raw)
            fields = _fields_from(rest, store, today)
            if re.search(r"\bunassign\b", low):
                fields["assignee"] = None
            proj = _project_in(rest, store) if re.search(r"\bproject\b", low) else None
            if proj:
                fields["project"] = proj["id"]
            if fields:
                for iid in known:
                    ops.append({"op": "update", "id": store.issue(iid)["id"], "fields": dict(fields)})
    if not ops:
        res = search(store, raw, today)
        if res:
            return {"kind": "search", "ops": [], "reply": f"{len(res)} matching issue(s).", "results": res}
        return {"kind": "unknown", "ops": [], "reply": "I didn't understand that. Try “assign BW-112 to Marcus”, “new bug: …, urgent” "
                "or “what is blocked this cycle?”. With a Claude key, any phrasing works.", "results": []}
    problems = [e for op in ops for e in store.check_op(op)]
    return {"kind": "plan", "ops": ops, "reply": " ".join(describe(op, store) + "." for op in ops), "problems": problems, "results": []}
