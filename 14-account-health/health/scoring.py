"""Health scores, churn alerts, the relationship map and save plays. Plain rules, no AI: Claude explains and drafts, code scores.

Health (0-100) is a weighted mix of five parts, each measured per week:
  engagement    client messages and meetings this week versus the account's own previous 4 weeks, and days since last contact
  sentiment     tone of the client's own words this week (a fixed word list, so the same text always scores the same)
  support       open tickets at the end of the week, weighted by priority
  financial     overdue invoices at the end of the week, by how late the oldest is
  relationship  how many client people were active in the last 30 days, whether a senior sponsor was, and how much rests on one person
A part with nothing to measure is left out. The baseline is the average of the previous 4 weekly scores, so each
account is compared with its own normal, not with other accounts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional, Tuple

from .models import Account, Dataset, Event

PARTS = ("engagement", "sentiment", "support", "financial", "relationship")
PART_LABELS = {"engagement": "Engagement", "sentiment": "Sentiment", "support": "Support", "financial": "Financial", "relationship": "Relationship"}
WEEKS = 8
HISTORY = WEEKS + 4

POSITIVE = {"thank": 1, "thanks": 1, "great": 1, "love": 2, "loves": 2, "happy": 1, "brilliant": 2, "perfect": 1, "appreciate": 1, "smooth": 1,
            "excellent": 2, "impressed": 2, "delighted": 2, "nice work": 1, "well done": 1, "exactly what we needed": 2}
NEGATIVE = {"unacceptable": 3, "disappointed": 2, "disappointing": 2, "frustrated": 2, "frustrating": 2, "concerned": 1, "concern": 1,
            "worried": 1, "delay": 1, "delayed": 1, "slipped": 1, "late again": 2, "escalate": 3, "escalating": 3, "not what we agreed": 2,
            "review our options": 3, "other agencies": 3, "cancel": 3, "behind": 1, "still waiting": 2, "chasing": 1, "not happy": 2,
            "out of scope": 1, "overcharged": 2, "pause": 1, "budget cut": 2, "losing confidence": 3, "missed": 1}
LEAVING = re.compile(r"(my last day|i'?m leaving|i am leaving|moving on to|new role at|starting a new role|stepping down|parental leave|"
                     r"handing (this )?over to)[^.!?\n]*[.!?]?", re.I)
SENIOR = re.compile(r"\b(ceo|cfo|coo|cto|cmo|chief|founder|owner|president|vp|vice president|director|head of|partner|managing)\b", re.I)


def tone(text: str) -> int:
    """Negative minus positive word weights in one message, clipped to -3..+2 (negative is bad)."""
    t = " " + (text or "").lower() + " "
    pos = sum(w for k, w in POSITIVE.items() if re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t))
    neg = sum(w for k, w in NEGATIVE.items() if re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t))
    return max(-3, min(2, pos - neg))


@dataclass
class Week:
    index: int  # 0 = the most recent 7 days
    start: datetime
    end: datetime

    @property
    def label(self) -> str:
        return f"{self.start:%b %d}"


def make_weeks(as_of: date, count: int = HISTORY) -> List[Week]:
    end = datetime.combine(as_of + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
    return [Week(i, end - timedelta(days=7 * (i + 1)), end - timedelta(days=7 * i)) for i in range(count)]


def _scale(value: float, good: float, bad: float) -> float:
    if bad == good:
        return 100.0
    pct = (value - good) / (bad - good)
    return round(max(0.0, min(1.0, 1 - pct)) * 100, 1)


@dataclass
class Part:
    health: Optional[float]
    reason: str
    evidence: List[str] = field(default_factory=list)  # event, ticket or invoice ids


@dataclass
class Person:
    id: str
    name: str
    title: str
    role: str
    email: str
    touches_30: int = 0
    touches_90: int = 0
    last: Optional[datetime] = None
    tone: float = 0.0
    leaving: str = ""  # quote when they said they are leaving
    leaving_event: str = ""
    senior: bool = False
    share: float = 0.0


@dataclass
class Alert:
    id: str
    account: str
    kind: str
    severity: str  # high, medium
    title: str
    detail: str
    evidence: List[str] = field(default_factory=list)


@dataclass
class AccountResult:
    account: Account
    weeks: Dict[int, Dict[str, Part]]
    scores: Dict[int, Optional[float]]
    score: Optional[float] = None
    baseline: Optional[float] = None
    change: Optional[float] = None
    status: str = "Unknown"
    people: List[Person] = field(default_factory=list)
    alerts: List[Alert] = field(default_factory=list)
    plays: List[dict] = field(default_factory=list)
    days_to_renewal: Optional[int] = None
    last_contact: Optional[datetime] = None
    priority: float = 0.0

    @property
    def parts(self) -> Dict[str, Part]:
        return self.weeks[0]

    def trend(self) -> List[Optional[float]]:
        return [self.scores.get(i) for i in range(WEEKS - 1, -1, -1)]


# ----------------------------------------------------------------------------- parts


def _client_events(events: List[Event]) -> List[Event]:
    return [e for e in events if e.side == "client"]


def engagement(events: List[Event], w: Week, prior: List[Week]) -> Part:
    client = _client_events(events)
    before = [e for e in client if e.when < w.end]
    if not before:
        return Part(None, "No client messages or meetings yet.")
    now = [e for e in client if w.start <= e.when < w.end]
    base = [len([e for e in client if p.start <= e.when < p.end]) for p in prior]
    avg = sum(base) / len(base) if base else 0.0
    vol = 100.0 if avg < 1 else round(min(1.0, len(now) / (0.75 * avg)) * 100, 1)
    quiet = (w.end - before[-1].when).total_seconds() / 86400
    gap = _scale(quiet, 7, 21)
    health = round(min(vol, gap), 1)
    reason = f"{len(now)} client touch(es) this week versus a usual {avg:.1f}; last heard from the client {quiet:.0f} day(s) before the week ended."
    return Part(health, reason, [e.id for e in now][-3:] or [before[-1].id])


def sentiment(events: List[Event], w: Week) -> Part:
    now = [e for e in _client_events(events) if w.start <= e.when < w.end and e.kind != "meeting"]
    if not now:
        return Part(None, "No client messages to read this week.")
    tones = [(tone(e.text), e) for e in now]
    avg = sum(t for t, _ in tones) / len(tones)
    health = round(max(0.0, min(100.0, 65 + avg * 17.5)), 1)
    worst = sorted(tones, key=lambda x: x[0])[:2]
    word = "very negative" if avg <= -1.5 else "negative" if avg < -0.4 else "positive" if avg > 0.6 else "neutral"
    return Part(health, f"Client tone this week was {word} across {len(now)} message(s).",
                [e.id for t, e in worst if t < 0] or [tones[-1][1].id])


def support(ds: Dataset, account: str, w: Week) -> Part:
    mine = [t for t in ds.tickets if t.account == account and t.opened < w.end]
    if not mine:
        return Part(None, "No support tickets on file.") if not any(t.account == account for t in ds.tickets) else Part(100.0, "No tickets open.")
    open_ = [t for t in mine if t.closed is None or t.closed >= w.end]
    load = sum({"P1": 40, "P2": 20}.get(t.priority, 8) for t in open_)
    health = max(0.0, 100.0 - load)
    if not open_:
        return Part(100.0, "No tickets open at the end of the week.")
    p1 = sum(1 for t in open_ if t.priority == "P1")
    return Part(health, f"{len(open_)} ticket(s) open" + (f", {p1} of them urgent (P1)." if p1 else "."), [t.id for t in open_][:4])


def financial(ds: Dataset, account: str, w: Week) -> Part:
    mine = [i for i in ds.invoices if i.account == account]
    if not mine:
        return Part(None, "No invoices on file.")
    day = (w.end - timedelta(seconds=1)).date()
    overdue = [(i, (day - i.due).days) for i in mine if i.due < day and (i.paid is None or i.paid > day)]
    if not overdue:
        return Part(100.0, "No overdue invoices.")
    worst = max(d for _, d in overdue)
    total = sum(i.amount for i, _ in overdue)
    health = 80.0 if worst <= 14 else 55.0 if worst <= 30 else 25.0 if worst <= 60 else 0.0
    return Part(health, f"${total:,.0f} overdue; the oldest is {worst} day(s) late.", [i.number for i, _ in sorted(overdue, key=lambda x: -x[1])])


def people_at(ds: Dataset, account: str, events: List[Event], at: datetime) -> List[Person]:
    contacts = ds.contacts_of(account)
    out: Dict[str, Person] = {c.id: Person(c.id, c.name, c.title, c.role, c.email, senior=c.role == "sponsor" or (c.role == "unknown" and bool(SENIOR.search(c.title))))
                              for c in contacts}
    tones: Dict[str, List[int]] = {}
    for e in events:
        if e.side != "client" or not e.contact or e.contact not in out or e.when >= at:
            continue
        p = out[e.contact]
        age = (at - e.when).days
        if age <= 30:
            p.touches_30 += 1
        if age <= 90:
            p.touches_90 += 1
            if e.kind != "meeting":
                tones.setdefault(p.id, []).append(tone(e.text))
        p.last = e.when if (p.last is None or e.when > p.last) else p.last
        hit = LEAVING.search(e.text or "")
        if hit and age <= 60:
            sentence = next((s for s in re.split(r"(?<=[.!?])\s+", e.text) if hit.group(0)[:15] in s), hit.group(0)).strip()
            p.leaving, p.leaving_event = sentence, e.id
    total = sum(p.touches_30 for p in out.values()) or 0
    for p in out.values():
        p.share = round(p.touches_30 / total, 2) if total else 0.0
        if tones.get(p.id):
            p.tone = round(sum(tones[p.id]) / len(tones[p.id]), 2)
    return sorted(out.values(), key=lambda p: (-p.touches_90, p.name))


def relationship(ds: Dataset, account: str, events: List[Event], w: Week, share_limit: float) -> Part:
    people = people_at(ds, account, events, w.end)
    if not people:
        return Part(None, "No client contacts on file.")
    active = [p for p in people if p.touches_30 > 0 and not p.leaving]
    sponsor_active = any(p.senior and p.touches_30 > 0 for p in people)
    top = max(people, key=lambda p: p.share)
    breadth = min(1.0, len(active) / 3) * 60
    health = breadth + (25 if sponsor_active else 0) + (15 if top.share < share_limit else 0)
    reason = (f"{len(active)} client person(s) active in the last 30 days; " + ("a senior sponsor is engaged" if sponsor_active else "no senior sponsor engaged")
              + (f"; {top.name} accounts for {top.share:.0%} of contact." if top.share >= share_limit and top.touches_30 else "."))
    return Part(round(health, 1), reason)


def _combine(parts: Dict[str, Part], weights: Dict[str, float]) -> Optional[float]:
    total = sum(weights.values()) or 1.0
    used = [(weights.get(k, 0.0), p.health) for k, p in parts.items() if p.health is not None and weights.get(k, 0.0) > 0]
    uw = sum(w for w, _ in used)
    if uw < 0.4 * total:
        return None
    return round(sum(w * h for w, h in used) / uw, 1)


def status_of(score: Optional[float], th: Dict[str, float]) -> str:
    if score is None:
        return "Unknown"
    return "Healthy" if score >= th["healthy_at"] else "At risk" if score < th["risk_below"] else "Watch"


# ----------------------------------------------------------------------------- alerts and plays

PLAYS = {
    "exec-reconnect": {"name": "Executive reconnect", "goal": "Get the senior sponsor back in the room before the renewal conversation.",
                       "steps": ["Ask the sponsor for a 30-minute value review", "Prepare a one-page results summary", "Agree two outcomes for next quarter",
                                 "Book a quarterly sponsor check-in"]},
    "multi-thread": {"name": "Multi-thread the account", "goal": "Make sure the relationship does not rest on one person.",
                     "steps": ["List three more people who benefit from the work", "Ask your main contact for two introductions",
                               "Invite them to the next demo or review", "Add them to the monthly update email"]},
    "champion-handover": {"name": "Champion handover", "goal": "Keep the account when your main contact leaves.",
                          "steps": ["Thank them and ask who will own the work next", "Book a three-way handover call before they go",
                                    "Send the successor a short history and next steps", "Ask the departing champion for a referral at their new company"]},
    "recovery-plan": {"name": "Recovery plan", "goal": "Turn an unhappy client around with a dated plan.",
                      "steps": ["Acknowledge the problem in writing within 24 hours", "Send a recovery plan with dates and owners",
                                "Run a weekly check-in until the plan is done", "Confirm the client is satisfied before closing the play"]},
    "billing-cleanup": {"name": "Billing clean-up", "goal": "Get overdue invoices paid without hurting the relationship.",
                        "steps": ["Check the invoices match what was agreed", "Ask the finance contact if anything is blocking payment",
                                  "Agree a payment date", "Pause new work only if the date is missed"]},
    "renewal-prep": {"name": "Renewal prep", "goal": "Start the renewal early, with proof of value.",
                     "steps": ["Pull the results delivered this term", "Draft the renewal proposal", "Review it with your champion first",
                               "Send the renewal to the sponsor"]},
    "re-engage": {"name": "Re-engage a quiet account", "goal": "Find out why the client has gone quiet.",
                  "steps": ["Send a short, specific check-in", "Offer something useful (a quick win or insight)", "If still quiet in a week, call the sponsor"]},
}


def detect_alerts(r: AccountResult, events: List[Event], ds: Dataset, now: datetime, th: Dict[str, float]) -> List[Alert]:
    a = r.account
    out: List[Alert] = []

    def add(kind, severity, title, detail, evidence=()):
        out.append(Alert(f"{a.id}:{kind}", a.id, kind, severity, title, detail, list(evidence)))

    if r.change is not None and -r.change >= th["drop_alert"]:
        add("score-drop", "high" if -r.change >= 2 * th["drop_alert"] else "medium", f"Health fell {-r.change:.0f} points below normal",
            f"Score {r.score:.0f} against its own 4-week baseline of {r.baseline:.0f}.", r.parts["sentiment"].evidence[:2])
    for p in r.people:
        if p.leaving:
            add("champion-leaving" if p.role in ("champion", "sponsor") else "contact-leaving", "high" if p.role in ("champion", "sponsor") else "medium",
                f"{p.name} is leaving", f"{p.name} ({p.title or p.role}) said: \"{p.leaving}\"", [p.leaving_event])
    active = [p for p in r.people if p.touches_30 > 0]
    top = max(r.people, key=lambda p: p.share) if r.people else None
    if top and top.touches_30 and (top.share >= th["single_thread_share"] or len(active) == 1):
        ev = [e.id for e in events if e.contact == top.id and e.side == "client"][-2:]
        add("single-threaded", "high" if top.leaving else "medium", f"Single-threaded through {top.name}",
            f"{top.name} accounts for {top.share:.0%} of client contact in the last 30 days ({len(active)} active person(s)).", ev)
    seniors = [p for p in r.people if p.senior]
    if seniors and all(p.last is None or (now - p.last).days > th["exec_dark_days"] for p in seniors):
        s = seniors[0]
        days = (now - s.last).days if s.last else None
        add("exec-dark", "medium", f"Sponsor gone quiet: {s.name}",
            f"No contact with {s.name} ({s.title})" + (f" for {days} days." if days is not None else " on record."),
            [e.id for e in events if e.contact == s.id][-1:])
    if r.days_to_renewal is not None and 0 <= r.days_to_renewal <= th["renewal_window_days"] and r.status != "Healthy":
        add("renewal-risk", "high" if r.status == "At risk" else "medium", f"Renewal in {r.days_to_renewal} days while {r.status.lower()}",
            f"Renews on {a.renewal:%b %d, %Y}; worth ${a.arr:,.0f} a year.")
    fin = r.parts["financial"]
    if fin.health is not None and fin.health <= 25:
        add("overdue", "medium", "Invoices badly overdue", fin.reason, fin.evidence)
    recent = [e for e in events if e.side == "client" and (now - e.when).days <= 14 and tone(e.text) <= -3]
    if recent:
        add("escalation", "high", "Escalation language from the client", f"{recent[-1].who}: \"{_short(recent[-1].text)}\"", [e.id for e in recent][-2:])
    eng = r.parts["engagement"]
    if eng.health is not None and eng.health < 40 and r.last_contact and (now - r.last_contact).days >= 10:
        add("silence", "medium", f"Quiet for {(now - r.last_contact).days} days", eng.reason, eng.evidence[-1:])
    order = {"high": 0, "medium": 1}
    out.sort(key=lambda x: order[x.severity])
    return out


TRIGGERS = {"champion-leaving": ["champion-handover", "multi-thread"], "contact-leaving": ["multi-thread"], "single-threaded": ["multi-thread"],
            "exec-dark": ["exec-reconnect"], "renewal-risk": ["renewal-prep", "exec-reconnect"], "overdue": ["billing-cleanup"],
            "escalation": ["recovery-plan"], "score-drop": ["recovery-plan"], "silence": ["re-engage"]}


def recommend_plays(r: AccountResult) -> List[dict]:
    score: Dict[str, float] = {}
    why: Dict[str, List[str]] = {}
    for al in r.alerts:
        for rank, pid in enumerate(TRIGGERS.get(al.kind, [])):
            score[pid] = score.get(pid, 0) + (3 if al.severity == "high" else 2) - rank * 0.5
            why.setdefault(pid, []).append(al.title)
    if r.days_to_renewal is not None and 0 <= r.days_to_renewal <= 120 and "renewal-prep" not in score:
        score["renewal-prep"] = 1.0
        why["renewal-prep"] = [f"Renewal in {r.days_to_renewal} days"]
    ranked = sorted(score, key=lambda k: (-score[k], k))
    return [{"id": pid, "name": PLAYS[pid]["name"], "goal": PLAYS[pid]["goal"], "steps": PLAYS[pid]["steps"], "triggered_by": why[pid],
             "weight": round(score[pid], 1)} for pid in ranked[:3]]


def _short(text: str, n: int = 140) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "..."


# ----------------------------------------------------------------------------- the whole portfolio


def score_account(ds: Dataset, a: Account, now: datetime, weights: Dict[str, float], th: Dict[str, float]) -> AccountResult:
    events = ds.events_of(a.id)
    weeks = make_weeks(now.date(), HISTORY)
    by_index = {w.index: w for w in weeks}
    r = AccountResult(account=a, weeks={}, scores={})
    for w in weeks:
        prior = [by_index[i] for i in range(w.index + 1, w.index + 5) if i in by_index]
        parts = {"engagement": engagement(events, w, prior), "sentiment": sentiment(events, w), "support": support(ds, a.id, w),
                 "financial": financial(ds, a.id, w), "relationship": relationship(ds, a.id, events, w, th["single_thread_share"])}
        r.weeks[w.index] = parts
        r.scores[w.index] = _combine(parts, weights)
    r.score = r.scores[0]
    past = [r.scores[i] for i in range(1, 5) if r.scores.get(i) is not None]
    r.baseline = round(sum(past) / len(past), 1) if len(past) >= 2 else None
    r.change = round(r.score - r.baseline, 1) if (r.score is not None and r.baseline is not None) else None
    r.status = status_of(r.score, th)
    if r.status == "Healthy" and r.change is not None and -r.change >= th["drop_alert"]:
        r.status = "Watch"
    r.people = people_at(ds, a.id, events, now)
    client = [e for e in events if e.side == "client" and e.when <= now]
    r.last_contact = client[-1].when if client else None
    r.days_to_renewal = (a.renewal - now.date()).days if a.renewal else None
    r.alerts = detect_alerts(r, events, ds, now, th)
    r.plays = recommend_plays(r)
    values = a.arr or 0
    r.priority = round((100 - (r.score or 50)) + max(0.0, -(r.change or 0)) + 10 * sum(1 for x in r.alerts if x.severity == "high")
                       + (15 if r.days_to_renewal is not None and r.days_to_renewal <= 90 else 0) + min(15.0, values / 20000), 1)
    return r


def score_all(ds: Dataset, now: datetime, weights: Dict[str, float], th: Dict[str, float]) -> List[AccountResult]:
    out = [score_account(ds, a, now, weights, th) for a in ds.accounts]
    return sorted(out, key=lambda r: (-r.priority, r.account.name))


def typical_reply_hours(events: List[Event]) -> Optional[float]:
    """Median hours between a team message and the client's next message (shown on the account page)."""
    gaps = []
    last_team: Optional[Event] = None
    for e in sorted(events, key=lambda e: e.when):
        if e.side == "team":
            last_team = e
        elif last_team is not None and e.kind != "meeting":
            gaps.append((e.when - last_team.when).total_seconds() / 3600)
            last_team = None
    return round(median(gaps), 1) if gaps else None


def facts_text(r: AccountResult) -> str:
    """The numbers and facts Claude may quote about one account (also the source for the number checks)."""
    a = r.account
    lines = [f"Account: {a.name} (id {a.id}); ARR ${a.arr:,.0f}; CSM {a.csm or 'unassigned'}; segment {a.segment or 'n/a'}.",
             f"Health score {r.score:.0f}/100, status {r.status}." if r.score is not None else "Health score: not enough data.",
             f"Own 4-week baseline {r.baseline:.0f}, change {r.change:+.0f} points." if r.baseline is not None and r.change is not None else "No baseline yet.",
             f"Renewal: {a.renewal:%b %d, %Y} ({r.days_to_renewal} days away)." if a.renewal else "Renewal date unknown.",
             "Parts this week:"]
    for k in PARTS:
        p = r.parts[k]
        lines.append(f"- {PART_LABELS[k]}: " + (f"{p.health:.0f}/100. " if p.health is not None else "not measured. ") + p.reason)
    lines.append("Trend (oldest to newest): " + ", ".join("n/a" if s is None else f"{s:.0f}" for s in r.trend()))
    lines.append("Client people:")
    for p in r.people:
        lines.append(f"- {p.id}: {p.name}, {p.title or 'title unknown'}, role {p.role}, {p.touches_30} touch(es) in 30 days ({p.share:.0%} of contact)"
                     + (f", last contact {p.last:%b %d}" if p.last else ", no contact on record") + (f"; LEAVING: \"{p.leaving}\"" if p.leaving else ""))
    lines.append("Alerts:")
    for al in r.alerts:
        lines.append(f"- [{al.severity}] {al.title}: {al.detail}")
    if not r.alerts:
        lines.append("- none")
    lines.append("Candidate save plays (choose one by id):")
    for p in r.plays:
        lines.append(f"- {p['id']}: {p['name']} (triggered by: {'; '.join(p['triggered_by'])})")
    return "\n".join(lines)
