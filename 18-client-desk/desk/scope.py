"""Shared scope logic (adapted from Inbox Zero): accounts, client-request detection and the SOW check.

The ticket desk uses Account, load_accounts, the request patterns and _scope_flag; the thread code is kept for reference.

Everything here is plain code, so it works without Claude and gives the same answer every time. Claude (ai.py) adds
one-line summaries, categories and reply drafts on top; it never sets the scores, the risk or the splits.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .claude_engine import scan_injection
from .mail import Mail

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]

REQUEST_HINT = re.compile(
    r"\b(can|could|would) (you|we)\b|\bwould it be possible\b|\bplease (add|change|make|include|update|redo|create|build|send|share)\b|"
    r"\b(one more|another|extra|additional) (round|page|version|feature|report|export|template|session|option)\b|"
    r"\bwhile you'?re (at it|in there)\b|\bwe('ll| will)? (also )?need\b|\bquick (change|tweak|favour|favor)\b", re.I)
NEGATIVE = re.compile(r"\b(unacceptable|not acceptable|disappointed|frustrat\w*|concerned|escalat\w*|slipped|unhappy|worried|"
                      r"don't match|doesn't match|mismatch|again\b|urgent|asap|not happy|losing patience)", re.I)
APPROVAL = re.compile(r"\b(approved?|sign(ed)? off|go ahead|green light)\b", re.I)
DATE_MENTION = re.compile(r"\b(by|before|on) (monday|tuesday|wednesday|thursday|friday|then|tomorrow)\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}\b", re.I)
MORE = re.compile(r"\b(more|another|extra|additional|second|third|fourth|instead|again)\b", re.I)
AGREED = re.compile(r"\b(sure|yes|no problem|happy to|will do|of course|we'll (add|do|look|include)|we can do)\b", re.I)
CHANGE_ORDER = re.compile(r"\b(change order|quote|estimate|priced|separately|billable)\b", re.I)
DECLINED = re.compile(r"\b(can't|cannot|not able|outside the scope|out of scope)\b", re.I)
PROMISE = re.compile(r"\b(i'll|i will|we'll|we will)\b[^.?!\n]{0,90}?\b(?:(by|on|before) )?(monday|tuesday|wednesday|thursday|friday|tomorrow|"
                     r"end of (?:the )?(?:day|week)|next week|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2})\b", re.I)
AUTOMATED = re.compile(r"(no-?reply|newsletter|news@|calendar|notifications?@|mailer)", re.I)
NOT_WORK = re.compile(r"\b(invoice|INV-\d+|billed|breakdown|payment)\b", re.I)
MONEY_CHANGE = re.compile(r"\b(bank details|payment details|new account|wire)\b", re.I)
STOP = set("""the and for with our your can could would you we us also add please make need will more one two three four five possible like want quick
should when this that them they from into too all any new after before per up to of or on in a an is it be as at by do does did have has get let
know thanks thank hi hello there what why how still just some same their its are was were been being then than so if not no yes sure while you're
in there instead other another extra additional second third fourth again round""".split()) - {"round"}


def stem(w: str) -> str:
    w = w.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def keywords(text: str) -> set:
    return {stem(w) for w in re.findall(r"[A-Za-z][A-Za-z-]+", text or "") if w.lower() not in STOP and len(w) >= 3}


def working_days(a: datetime, b: datetime) -> int:
    """Whole working days (Mon-Fri) from a to b."""
    if b <= a:
        return 0
    d, n = a.date(), 0
    while d < b.date():
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def sentences(text: str) -> List[str]:
    out = []
    for para in (text or "").split("\n"):
        for s in re.split(r"(?<=[.!?])\s+", para):
            s = s.strip()
            if s:
                out.append(s)
    return out


def resolve_due(phrase: str, made: date) -> Optional[date]:
    p = phrase.lower()
    if p == "tomorrow":
        return made + timedelta(days=1)
    if p.startswith("end of") and "day" in p:
        return made
    if p.startswith("end of"):
        return made + timedelta(days=(4 - made.weekday()) % 7)
    if p == "next week":
        return made + timedelta(days=(7 - made.weekday()) + 4)
    if p in WEEKDAYS:
        return made + timedelta(days=(WEEKDAYS.index(p) - made.weekday()) % 7)
    m = re.match(r"([a-z]{3})[a-z]* (\d{1,2})", p)
    if m and m.group(1) in MONTHS:
        try:
            d = date(made.year, MONTHS.index(m.group(1)) + 1, int(m.group(2)))
        except ValueError:
            return None
        return d if d >= made - timedelta(days=60) else date(made.year + 1, d.month, d.day)
    return None


# ----------------------------------------------------------------------------- accounts


@dataclass
class Account:
    name: str
    kind: str = "client"  # client or prospect
    domains: List[str] = field(default_factory=list)
    monthly_value: Optional[float] = None
    lead: str = ""
    contacts: List[dict] = field(default_factory=list)
    project: dict = field(default_factory=dict)
    sow: dict = field(default_factory=dict)
    tickets: List[dict] = field(default_factory=list)
    tier: str = ""
    risk_score: int = 70
    risk: str = "Green"
    risk_reasons: List[str] = field(default_factory=list)

    def context(self) -> dict:
        """What the reply drafter may use about this account."""
        return {"name": self.name, "kind": self.kind, "lead": self.lead, "contacts": self.contacts, "project": self.project,
                "sow": self.sow, "tickets": self.tickets, "risk": self.risk}


def load_accounts(path: Path) -> Tuple[List[Account], List[str]]:
    if not path.is_file():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [], [f"{path.name} is not valid JSON ({exc})."]
    out, problems = [], []
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        return [], [f"{path.name} needs an accounts list."]
    for n, a in enumerate(data["accounts"], 1):
        if not isinstance(a, dict) or not a.get("name"):
            problems.append(f"{path.name}: account {n} has no name.")
            continue
        if (not isinstance(a.get("sow", {}), dict) or not isinstance(a.get("project", {}), dict)
                or any(not isinstance(a.get(k, []), list) for k in ("domains", "contacts", "tickets"))
                or any(not isinstance(a.get("sow", {}).get(k, []), list)
                       or any(not isinstance(x, str) for x in a["sow"][k])
                       for k in ("in_scope", "exclusions") if k in a.get("sow", {}))):
            problems.append(f"{path.name}: invalid fields in account {n}. Check the template.")
            continue
        out.append(Account(name=str(a["name"]), kind="prospect" if a.get("kind") == "prospect" else "client",
                           domains=[str(d).lower().lstrip("@") for d in a.get("domains") or []], monthly_value=a.get("monthly_value"),
                           lead=str(a.get("lead") or ""), contacts=list(a.get("contacts") or []), project=dict(a.get("project") or {}),
                           sow={"title": (a.get("sow") or {}).get("title", ""), "in_scope": list((a.get("sow") or {}).get("in_scope") or []),
                                "exclusions": list((a.get("sow") or {}).get("exclusions") or [])},
                           tickets=list(a.get("tickets") or []), tier=str(a.get("tier") or "")))
    return out, problems


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


def _dom_match(dom: str, domains: List[str]) -> bool:
    return any(dom == d or dom.endswith("." + d) for d in domains)


# ----------------------------------------------------------------------------- threads


@dataclass
class Thread:
    id: str
    key: str
    subject: str
    msgs: List[Mail]
    account: str = ""
    kind: str = "other"  # client, prospect, team, other
    needs_reply: bool = False
    last_side: str = ""
    waiting_days: int = 0
    signals: List[dict] = field(default_factory=list)
    scope: List[dict] = field(default_factory=list)
    promises: List[dict] = field(default_factory=list)
    injection: List[str] = field(default_factory=list)
    suspicious: bool = False
    score: int = 0
    bucket: str = "fyi"  # urgent, today, later, fyi
    reasons: List[str] = field(default_factory=list)
    follow_up: str = ""  # why it is on the follow-up list

    @property
    def last(self) -> Mail:
        return self.msgs[-1]

    def text(self) -> str:
        return "\n".join(f"{m.subject}\n{m.body}" for m in self.msgs)


def thread_key(tid: str) -> str:
    return "t" + hashlib.sha1(tid.encode("utf-8")).hexdigest()[:10]


@dataclass
class Analysis:
    threads: List[Thread]
    accounts: List[Account]
    now: datetime

    def thread(self, key: str) -> Optional[Thread]:
        return next((t for t in self.threads if t.key == key or t.id == key), None)

    def account(self, name: str) -> Optional[Account]:
        low = (name or "").lower().strip()
        return next((a for a in self.accounts if a.name.lower() == low), None) or \
            next((a for a in self.accounts if low and low in a.name.lower()), None)


def side_of(m: Mail, team_domains: List[str], me: str) -> str:
    dom = _domain(m.addr)
    if m.addr == me or _dom_match(dom, team_domains):
        return "team"
    return "client"


def analyse(mails: List[Mail], accounts: List[Account], team_domains: List[str], me: str, now: datetime, follow_up_days: int = 3) -> Analysis:
    me = (me or "").lower()
    groups: Dict[str, List[Mail]] = {}
    for m in mails:
        if m.when <= now:
            groups.setdefault(m.thread, []).append(m)
    threads: List[Thread] = []
    for tid, msgs in groups.items():
        msgs.sort(key=lambda m: (m.when, m.id))
        t = Thread(id=tid, key=thread_key(tid), subject=msgs[0].subject or "(no subject)", msgs=msgs)
        for m in msgs:
            m.side = side_of(m, team_domains, me)
        acct = None
        for m in msgs:
            for addr in [m.addr] + m.to:
                acct = acct or next((a for a in accounts if _dom_match(_domain(addr), a.domains)), None)
        automated = any(AUTOMATED.search(m.addr) for m in msgs)
        if acct and not automated:
            t.account, t.kind = acct.name, acct.kind
            for m in msgs:
                m.account = acct.name
        elif all(m.side == "team" for m in msgs) and not automated:
            t.kind = "team"
            mention = next((a for a in accounts if a.name.split()[0].lower() in t.subject.lower()), None)
            t.account = mention.name if mention else ""
        else:
            t.kind = "other"
        _signals(t, now, acct, follow_up_days)
        threads.append(t)
    by_name = {a.name: a for a in accounts}
    for a in accounts:
        _account_risk(a, [t for t in threads if t.account == a.name and t.kind in ("client", "prospect")], now)
    for t in threads:
        _score(t, by_name.get(t.account) if t.kind in ("client", "prospect") else None)
    order = {"urgent": 0, "today": 1, "later": 2, "fyi": 3}
    threads.sort(key=lambda t: (order[t.bucket], -t.score, -t.last.when.timestamp()))
    return Analysis(threads, accounts, now)


def _scope_flag(sentence: str, subject: str, acct: Account) -> Optional[dict]:
    words = keywords(sentence) | keywords(subject)
    more = bool(MORE.search(sentence))
    for item in acct.sow.get("in_scope") or []:
        limited = bool(re.search(r"\b(\d+|one|two|three|four|five|up to)\b", item, re.I))
        if limited and more and words & keywords(item):
            return {"verdict": "over limit", "clause": item, "clause_kind": "limit"}
    for item in acct.sow.get("exclusions") or []:
        if words & keywords(item):
            return {"verdict": "out of scope", "clause": item, "clause_kind": "exclusion"}
    best = max(((len(words & keywords(i)), i) for i in acct.sow.get("in_scope") or []), default=(0, ""))
    if best[0] >= 2:
        return {"verdict": "in scope", "clause": best[1], "clause_kind": "deliverable"}
    # A generic support question alone does not imply a new deliverable.
    if acct.sow.get("in_scope") and not re.search(r"\b(take a look|look into it|check|investigate|find out why)\b", sentence, re.I):
        return {"verdict": "not in SOW", "clause": "", "clause_kind": ""}
    return None


def _signals(t: Thread, now: datetime, acct: Optional[Account], follow_up_days: int) -> None:
    client_msgs = [m for m in t.msgs if m.side == "client"]
    t.last_side = t.last.side
    for m in t.msgs:
        hits = scan_injection(f"{m.subject}\n{m.body}")
        t.injection += [h for h in hits if h not in t.injection]
    if t.injection or (t.kind == "other" and any(MONEY_CHANGE.search(m.body) for m in t.msgs)):
        t.suspicious = True
        t.signals.append({"kind": "suspicious", "label": "Suspicious", "detail": "Asks to change payment details" if any(MONEY_CHANGE.search(m.body) for m in t.msgs)
                          else "Contains text aimed at an AI assistant"})
    if t.kind not in ("client", "prospect"):
        return
    last_client = client_msgs[-1] if client_msgs else None
    if t.last_side == "client" and last_client:
        text = last_client.body
        ask = "?" in text or REQUEST_HINT.search(text) or NEGATIVE.search(text) or APPROVAL.search(text)
        t.needs_reply = bool(ask)
        t.waiting_days = working_days(last_client.when, now)
    neg = sorted({h.lower() for m in client_msgs for h in NEGATIVE.findall(m.body) for h in ([h] if isinstance(h, str) else [h[0]])})
    if neg:
        t.signals.append({"kind": "tone", "label": "Negative tone", "detail": ", ".join(f'"{n}"' for n in neg[:4])})
    if last_client and DATE_MENTION.search(last_client.body):
        t.signals.append({"kind": "deadline", "label": "Deadline", "detail": DATE_MENTION.search(last_client.body).group(0)})
    if last_client and APPROVAL.search(last_client.body):
        t.signals.append({"kind": "approval", "label": "Approval", "detail": APPROVAL.search(last_client.body).group(0)})
    # scope creep: client requests checked against the SOW
    if acct and acct.kind == "client":
        seen = set()
        for i, m in enumerate(t.msgs):
            if m.side != "client":
                continue
            for s in sentences(m.body):
                if not REQUEST_HINT.search(s) or NOT_WORK.search(s):
                    continue
                flag = _scope_flag(s, t.subject, acct)
                if not flag or (flag["verdict"], flag["clause"]) in seen:
                    continue
                seen.add((flag["verdict"], flag["clause"]))
                later = next((x for x in t.msgs[i + 1:] if x.side == "team"), None)
                resp, rquote = "no reply", ""
                if later:
                    for rs in sentences(later.body):
                        if CHANGE_ORDER.search(rs):
                            resp, rquote = "change order", rs
                            break
                        if DECLINED.search(rs):
                            resp, rquote = "declined", rs
                            break
                        if AGREED.search(rs):
                            resp, rquote = "agreed", rs
                            break
                flag.update({"id": f"S{len(t.scope) + 1}", "quote": s, "msg_id": m.id, "asked_by": m.sender, "asked_on": m.when.date().isoformat(),
                             "response": resp, "response_quote": rquote,
                             "given_away": flag["verdict"] in ("out of scope", "over limit") and resp == "agreed"})
                t.scope.append(flag)
    # promises our side made, and whether they are overdue
    for i, m in enumerate(t.msgs):
        if m.side != "team":
            continue
        for s in sentences(m.body):
            pm = PROMISE.search(s)
            if not pm:
                continue
            due = resolve_due(pm.group(3), m.when.date())
            if not due:
                continue
            kept = any(x.side == "team" for x in t.msgs[i + 1:])
            t.promises.append({"id": f"P{len(t.promises) + 1}", "text": s, "who": m.sender, "made_on": m.when.date().isoformat(), "due": due.isoformat(),
                               "msg_id": m.id, "status": "kept" if kept else ("overdue" if due < now.date() else "open")})
    open_p = [p for p in t.promises if p["status"] == "overdue"]
    if open_p:
        t.signals.append({"kind": "promise", "label": "Promise overdue", "detail": f"\"{open_p[0]['text']}\" (due {open_p[0]['due']})"})
    if any(f["verdict"] in ("out of scope", "over limit", "not in SOW") for f in t.scope):
        f = next(f for f in t.scope if f["verdict"] in ("out of scope", "over limit", "not in SOW"))
        t.signals.append({"kind": "scope", "label": "Scope creep" if f["verdict"] != "not in SOW" else "New work",
                          "detail": f["verdict"] + (f": {f['clause']}" if f["clause"] else "")})
    if t.last_side == "team":
        waited = working_days(t.last.when, now)
        if waited >= follow_up_days:
            t.follow_up = f"No reply for {waited} working days"
            t.waiting_days = waited
    if open_p:
        t.follow_up = (t.follow_up + "; " if t.follow_up else "") + f"{len(open_p)} promise(s) overdue"


def _account_risk(a: Account, threads: List[Thread], now: datetime) -> None:
    if a.kind == "prospect":
        a.risk, a.risk_score, a.risk_reasons = "Prospect", 0, ["Prospect: no delivery risk yet"]
        return
    base = a.project.get("health")
    score = int(base) if isinstance(base, (int, float)) else 70
    reasons = [f"Project health {score}"]
    neg = sum(1 for t in threads if any(s["kind"] == "tone" for s in t.signals))
    overdue = sum(1 for t in threads for p in t.promises if p["status"] == "overdue")
    given = sum(1 for t in threads for f in t.scope if f["given_away"])
    unanswered = sum(1 for t in threads if t.needs_reply and t.waiting_days >= 1)
    stale = sum(1 for t in threads if t.last_side == "team" and t.follow_up.startswith("No reply"))
    for n, w, label in ((neg, 12, "thread(s) with negative tone"), (overdue, 8, "overdue promise(s)"), (given, 4, "out-of-scope item(s) agreed for free"),
                        (unanswered, 3, "unanswered thread(s)"), (stale, 5, "thread(s) waiting on them")):
        if n:
            score -= n * w
            reasons.append(f"-{n * w}: {n} {label}")
    a.risk_score = max(5, min(100, score))
    a.risk = "Red" if a.risk_score < 40 else "Amber" if a.risk_score < 65 else "Green"
    a.risk_reasons = reasons


def _score(t: Thread, acct: Optional[Account]) -> None:
    if t.suspicious:
        t.score, t.bucket, t.reasons = 5, "fyi", ["Suspicious: verify before acting"]
        return
    if not t.needs_reply:
        t.score = 20 if t.follow_up else 10
        t.bucket = "fyi"
        t.reasons = ["No reply needed"] if not t.follow_up else [t.follow_up]
        return
    score, why = 30, ["Waiting on your reply"]
    if acct:
        if acct.risk == "Red":
            score += 25
            why.append("Account at risk (Red)")
        elif acct.risk == "Amber":
            score += 12
            why.append("Account on watch (Amber)")
        value = acct.monthly_value or 0
        if acct.kind == "prospect":
            score += 10
            why.append("Open deal")
        elif value >= 15000:
            score += 8
            why.append("Top-value account")
        elif value >= 10000:
            score += 4
    tone = next((s for s in t.signals if s["kind"] == "tone"), None)
    if tone:
        n = min(3, tone["detail"].count('"') // 2)
        score += 8 * n
        why.append("Negative tone")
    if any(s["kind"] == "deadline" for s in t.signals):
        score += 8
        why.append("Mentions a deadline")
    if t.waiting_days:
        score += min(16, 4 * t.waiting_days)
        why.append(f"Waiting {t.waiting_days} working day(s)")
    if any(f["verdict"] != "in scope" for f in t.scope):
        score += 6
        why.append("Scope question")
    if any(p["status"] == "overdue" for p in t.promises):
        score += 8
        why.append("You owe them something")
    t.score = max(0, min(100, score))
    t.bucket = "urgent" if t.score >= 70 else "today" if t.score >= 45 else "later"
    t.reasons = why


SPLITS = [("priority", "Priority"), ("at_risk", "At risk"), ("clients", "Clients"), ("prospects", "Prospects"), ("other", "Other"),
          ("follow_ups", "Follow-ups")]


def splits_of(t: Thread, accounts: Dict[str, Account]) -> List[str]:
    out = []
    a = accounts.get(t.account)
    if t.bucket in ("urgent", "today"):
        out.append("priority")
    if t.kind == "client" and a and a.risk in ("Red", "Amber"):
        out.append("at_risk")
    if t.kind == "client":
        out.append("clients")
    if t.kind == "prospect":
        out.append("prospects")
    if t.kind in ("team", "other"):
        out.append("other")
    if t.follow_up:
        out.append("follow_ups")
    return out
