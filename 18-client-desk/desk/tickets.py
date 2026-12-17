"""Tickets: loading (JSON, CSV, .mbox, Gmail read-only), rule-based triage, scope-creep checks against the SOW, and SLA timers.

All of this is plain code: the SLA clocks, scope verdicts and the rule-based triage give the same answer every time.
Claude (ai.py) adds a summary and its own triage on top, which must pass the checks before it is used.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .claude_engine import scan_injection
from .mail import Mail
from .scope import NOT_WORK, REQUEST_HINT, Account, _dom_match, _domain, _scope_flag, load_accounts, sentences  # noqa: F401

TYPES = ["incident", "bug", "question", "access", "billing", "change request", "content", "spam"]
PRIORITIES = ["P1", "P2", "P3", "P4"]
STATUSES = ["new", "open", "pending", "solved"]
TEAMS_DEFAULT = {"Engineering": "", "Design": "", "Support": "", "Account management": "", "Billing": ""}
SLA_DEFAULT = {"P1": {"first_response_hours": 1, "resolution_hours": 8}, "P2": {"first_response_hours": 4, "resolution_hours": 16},
               "P3": {"first_response_hours": 8, "resolution_hours": 24}, "P4": {"first_response_hours": 16, "resolution_hours": 40}}


@dataclass
class Msg:
    sender: str
    addr: str
    when: datetime
    body: str
    side: str = "client"  # client, team or note (internal)


@dataclass
class Ticket:
    id: str
    subject: str
    msgs: List[Msg]
    channel: str = "email"
    status: str = "new"
    assignee: str = ""
    account: str = ""
    requester: str = ""
    requester_email: str = ""
    scope: List[dict] = field(default_factory=list)
    injection: List[str] = field(default_factory=list)
    solved_at: Optional[datetime] = None
    rules: dict = field(default_factory=dict)

    @property
    def created(self) -> datetime:
        return self.msgs[0].when

    def text(self) -> str:
        return self.subject + "\n" + "\n".join(m.body for m in self.msgs)

    def client_text(self) -> str:
        return "\n".join(m.body for m in self.msgs if m.side == "client")


# ----------------------------------------------------------------------------- loading


def _dt(s: str) -> datetime:
    d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def from_json(data: dict) -> List[Ticket]:
    out = []
    for t in data.get("tickets", []):
        msgs = [Msg(m.get("from_name") or m.get("from_email", ""), (m.get("from_email") or "").lower(), _dt(m["when"]), m.get("body", ""))
                for m in t.get("messages", []) if m.get("when")]
        if msgs:
            out.append(Ticket(id=str(t["id"]), subject=t.get("subject", "(no subject)"), msgs=msgs, channel=t.get("channel", "email"),
                              status=t.get("status", "new") if t.get("status") in STATUSES else "new", assignee=t.get("assignee", "")))
    return out


CSV_FIELDS = ["ticket_id", "date", "from_name", "from_email", "subject", "body", "status", "channel"]


def from_csv(text: str, source: str = "csv") -> Tuple[List[Ticket], List[str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    missing = [f for f in ("ticket_id", "date", "from_email", "body") if f not in (reader.fieldnames or [])]
    if missing:
        return [], [f"{source}: missing column(s) {', '.join(missing)}. Use templates/tickets_template.csv."]
    by: Dict[str, Ticket] = {}
    problems = []
    for n, row in enumerate(reader, 2):
        try:
            when = _dt(row["date"])
        except (ValueError, KeyError):
            problems.append(f"{source} row {n}: date must look like 2026-11-09 16:40")
            continue
        tid = (row.get("ticket_id") or "").strip()
        if tid in ("", ".", "..") or not (row.get("from_email") or "").strip() or not (row.get("body") or "").strip():
            problems.append(f"{source} row {n}: ticket_id, from_email and body are required.")
            continue
        m = Msg((row.get("from_name") or row["from_email"]).strip(), row["from_email"].strip().lower(), when, row.get("body", ""))
        if tid not in by:
            by[tid] = Ticket(id=tid, subject=(row.get("subject") or "(no subject)").strip(), msgs=[], channel=(row.get("channel") or "email").strip(),
                             status=(row.get("status") or "new").strip().lower() if (row.get("status") or "new").strip().lower() in STATUSES else "new")
        by[tid].msgs.append(m)
    for t in by.values():
        t.msgs.sort(key=lambda m: m.when)
    return list(by.values()), problems


def from_mail(mails: List[Mail]) -> List[Ticket]:
    """Each email thread becomes a ticket (a support mailbox export or Gmail)."""
    groups: Dict[str, List[Mail]] = {}
    for m in mails:
        groups.setdefault(m.thread, []).append(m)
    out = []
    for tid, ms in groups.items():
        ms.sort(key=lambda m: m.when)
        out.append(Ticket(id="M-" + hashlib.sha256(tid.encode("utf-8")).hexdigest()[:20].upper(), subject=ms[0].subject or "(no subject)",
                          msgs=[Msg(m.sender, m.addr, m.when, m.body) for m in ms]))
    return out


# ----------------------------------------------------------------------------- business hours and SLA


def _in_hours(d: datetime, bh: dict) -> bool:
    return d.weekday() in bh.get("days", [0, 1, 2, 3, 4]) and bh.get("start", 9) <= d.hour < bh.get("end", 17)


def business_minutes(a: datetime, b: datetime, bh: dict) -> int:
    """Business minutes from a to b (negative if b is before a)."""
    if b < a:
        return -business_minutes(b, a, bh)
    total, d = 0, a
    while d < b:
        day_start = d.replace(hour=bh.get("start", 9), minute=0, second=0, microsecond=0)
        day_end = d.replace(hour=bh.get("end", 17), minute=0, second=0, microsecond=0)
        if d.weekday() in bh.get("days", [0, 1, 2, 3, 4]):
            lo, hi = max(d, day_start), min(b, day_end)
            if hi > lo:
                total += int((hi - lo).total_seconds() // 60)
        d = (d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return total


def add_business_minutes(a: datetime, minutes: int, bh: dict) -> datetime:
    d, left = a, minutes
    for _ in range(4000):
        if d.weekday() in bh.get("days", [0, 1, 2, 3, 4]):
            day_start = d.replace(hour=bh.get("start", 9), minute=0, second=0, microsecond=0)
            day_end = d.replace(hour=bh.get("end", 17), minute=0, second=0, microsecond=0)
            lo = max(d, day_start)
            if lo < day_end:
                avail = int((day_end - lo).total_seconds() // 60)
                if left <= avail:
                    return lo + timedelta(minutes=left)
                left -= avail
        d = (d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return d


def sla(t: Ticket, priority: str, now: datetime, policy: dict, bh: dict) -> dict:
    p = policy.get(priority) or SLA_DEFAULT[priority]
    first_due = add_business_minutes(t.created, int(p["first_response_hours"] * 60), bh)
    res_due = add_business_minutes(t.created, int(p["resolution_hours"] * 60), bh)
    replied = next((m.when for m in t.msgs if m.side == "team"), None)

    def clock(due: datetime, done: Optional[datetime], total_min: int, paused: bool = False) -> dict:
        if done:
            return {"due": due.isoformat().replace("+00:00", "Z"), "state": "met" if done <= due else "breached", "left_min": 0, "done": True}
        left = business_minutes(now, due, bh)
        state = "paused" if paused else "breached" if left < 0 else "at risk" if left <= max(60, total_min // 4) else "running"
        return {"due": due.isoformat().replace("+00:00", "Z"), "state": state, "left_min": left, "done": False}

    solved_at = (t.solved_at or t.msgs[-1].when) if t.status == "solved" else None
    return {"policy": priority, "targets": [int(p["first_response_hours"] * 60), int(p["resolution_hours"] * 60)],
            "first_response": clock(first_due, replied, int(p["first_response_hours"] * 60)),
            "resolution": clock(res_due, solved_at, int(p["resolution_hours"] * 60), paused=t.status == "pending")}


# ----------------------------------------------------------------------------- rule-based triage and scope


def link_accounts(tickets: List[Ticket], accounts: List[Account], team_domains: List[str]) -> None:
    for t in tickets:
        for m in t.msgs:
            if m.side == "note" or (m.side == "team" and not m.addr):  # notes and replies you logged here keep their side
                continue
            m.side = "team" if _dom_match(_domain(m.addr), team_domains) else "client"
        first = next((m for m in t.msgs if m.side == "client"), t.msgs[0])
        t.requester, t.requester_email = first.sender, first.addr
        acct = next((a for a in accounts if _dom_match(_domain(first.addr), a.domains)), None)
        t.account = acct.name if acct else ""
        t.injection = scan_injection(t.subject + "\n" + t.client_text())
        t.scope = []
        if acct:
            seen = set()
            for m in t.msgs:
                if m.side != "client":
                    continue
                for s in sentences(m.body):
                    if not REQUEST_HINT.search(s) or NOT_WORK.search(s):
                        continue
                    f = _scope_flag(s, t.subject, acct)
                    if f and (f["verdict"], f["clause"]) not in seen:
                        seen.add((f["verdict"], f["clause"]))
                        t.scope.append({**f, "quote": s, "asked_by": m.sender})


INCIDENT = re.compile(r"\b(down|outage|500 error|error for all|cannot (see|access|log ?in)|all our customers)\b", re.I)
ACCESS = re.compile(r"\b(password|reset link|log ?in|account for|accounts for|access for)\b", re.I)
BILLING = re.compile(r"\b(invoice|billed|INV-\d+|payment|refund)\b", re.I)
BUG = re.compile(r"\b(bug|broken|error|blurry|stopped working|stopped sending|wrong|spam folder|land in spam|slow|not working|doesn't work|flagged|fails?)\b", re.I)
CONTENT = re.compile(r"\b(update|change) the [\w ]{0,30}(hours|text|copy|bio|address|phone)\b", re.I)
URGENT = re.compile(r"\b(urgent|asap|board|all our|since yesterday|today)\b", re.I)


def rule_triage(t: Ticket, accounts: Dict[str, Account], teams: Dict[str, str]) -> dict:
    text = t.subject + "\n" + t.client_text()
    a = accounts.get(t.account)
    risky = [f for f in t.scope if f["verdict"] in ("out of scope", "over limit", "not in SOW")]
    if t.injection or (not a and re.search(r"\b(verif\w+|password)\b", text, re.I)):
        typ = "spam"
    elif INCIDENT.search(text):
        typ = "incident"
    elif BILLING.search(text):
        typ = "billing"
    elif risky:
        typ = "change request"
    elif ACCESS.search(text):
        typ = "access"
    elif CONTENT.search(text):
        typ = "content"
    elif BUG.search(text):
        typ = "bug"
    else:
        typ = "question"
    premium = bool(a and getattr(a, "tier", "") == "Premium")
    pri = {"incident": "P1", "spam": "P4", "content": "P4", "access": "P3", "billing": "P3"}.get(typ)
    if typ == "bug":
        pri = "P2" if (premium or URGENT.search(text)) else "P3"
    elif typ == "change request":
        pri = "P4" if all(f["verdict"] == "not in SOW" for f in risky) else "P3"
    elif typ == "question":
        pri = "P3" if re.search(r"\b(monday|tuesday|wednesday|thursday|friday|tomorrow|by )\b", text, re.I) else "P4"
    team = {"incident": "Engineering", "bug": "Engineering", "access": "Support", "question": "Support", "billing": "Billing",
            "change request": "Account management", "content": "Design", "spam": "Support"}[typ]
    if not a and (pri in ("P1", "P2") or team == "Billing"):
        pri, team = "P3", "Support"
    first = next((s for s in sentences(t.client_text()) if len(s) > 20 and not s.lower().startswith(("hi", "hello"))), t.subject)
    ask = next((s for s in sentences(t.client_text()) if s.endswith("?") or REQUEST_HINT.search(s)), "")
    return {"type": typ, "priority": pri, "team": team, "assignee": teams.get(team, ""), "summary": first[:220], "ask_quote": ask[:200], "by": "rules"}
