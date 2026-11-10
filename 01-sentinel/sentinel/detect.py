"""Deterministic signal detectors. They turn the normalised records into candidate actions.

Every candidate carries the evidence ids it rests on, a one-line why, the client, a category
(client, delivery, sales, admin) and an effort estimate in minutes. Claude may later reorder
and reword the top of this list; it can never add to it.

Client health is also computed here, in code: escalation language, unanswered client messages
and overdue work, week by week. Claude's sentiment read (when on) only nudges the latest week.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from .config import Settings
from .models import (SOURCE_LABEL, Client, Dataset, Evidence, Message, Task, evidence_id, first_name, short_day,
                     working_days_between)

CATEGORIES = ("client", "delivery", "sales", "admin")
ESCALATION_WINDOW_DAYS = 14
SMOOTHING = 0.75  # weight of the newest week in the health trend

# Escalation language: (pattern, weight). Weights are health points lost per hit.
ESCALATION = [
    (r"\bunacceptable\b", 15),
    (r"\breconsider(ing)? (the|our) (renewal|contract|retainer|relationship)\b", 15),
    (r"\b(look(ing)?|shop(ping)?) (at|around)( for)? other (agencies|vendors|suppliers|options)\b", 15),
    (r"\b(terminate|cancel) (the|our) (contract|retainer|agreement)\b", 15),
    (r"\bformal complaint\b", 15),
    (r"\bdisappoint(ed|ing)\b", 10),
    (r"\bfrustrat(ed|ing|ion)\b", 10),
    (r"\bnot happy\b", 10),
    (r"\bloop(ing)? in (our|my) (ceo|cfo|coo|md|managing director|director|vp|boss|legal|board)\b", 10),
    (r"\bstill waiting\b", 10),
    (r"\b(second|third|fourth) time\b", 10),
    (r"\bnot what we (agreed|signed|paid for)\b", 10),
    (r"\b(outside|out of) (the )?scope\b", 10),
    (r"\bbudget (cut|cuts|reduction|freeze)\b", 10),
    (r"\b(pause|hold) (on )?(the|all) work\b", 10),
    (r"\bconcern(ed|s)?\b", 5),
    (r"\bworried\b", 5),
    (r"\bchas(e|ing)\b", 5),
    (r"\b(slipp(ed|ing)|behind schedule|late again)\b", 5),
]
_ESC = [(re.compile(p, re.I), w) for p, w in ESCALATION]


def escalation_hits(text: str) -> List[Tuple[str, int]]:
    return [(m.group(0), w) for rx, w in _ESC for m in rx.finditer(text or "")]


@dataclass
class Health:
    client: str
    health: int
    status: str
    trend: List[int]
    change: int
    reasons: List[str] = field(default_factory=list)
    escalations: List[str] = field(default_factory=list)  # evidence ids with escalation language in the last 14 days
    tone: Optional[int] = None
    headline: str = ""


@dataclass
class Candidate:
    id: str
    kind: str
    client: str
    category: str
    title: str
    why: str
    evidence_ids: List[str]
    est_minutes: int
    severity: int = 1  # 1 minor, 2 clear, 3 serious
    urgency: float = 0.0  # 0 (no rush) to 3 (overdue / very late)
    urgency_reason: str = ""
    topic: str = ""
    draft: str = ""
    quote: str = ""
    merged: List[str] = field(default_factory=list)  # kinds folded into this one by the dedupe step


def action_id(kind: str, client: str, topic: str) -> str:
    return "a-" + hashlib.sha1(f"{kind}|{client}|{topic}".encode("utf-8")).hexdigest()[:10]


# ----------------------------------------------------------------------------- evidence


def _money(v: Optional[float]) -> str:
    return f"${v:,.0f}" if v is not None else "no amount"


def build_evidence(ds: Dataset) -> None:
    ds.evidence.clear()
    ds.by_ref.clear()

    def add(ev: Evidence) -> None:
        ds.evidence[ev.id] = ev
        ds.by_ref[ev.ref] = ev.id

    for m in ds.messages:
        where = f" in {m.channel}" if m.channel else ""
        head = f"{m.subject}: " if (m.subject and m.source == "email") else ""
        full = f"{head}{m.text}"
        add(Evidence(evidence_id(m.source, m.id), SOURCE_LABEL.get(m.source, m.source), m.when, m.sender + where,
                     _clip(full, 320), m.url, m.client, full, "message", m.id))
    for t in ds.tasks:
        bits = [t.status or ("Done" if t.done else "Open")]
        if t.due:
            bits.append(f"due {t.due.isoformat()}")
        if t.assignee:
            bits.append(f"assigned to {t.assignee}")
        if t.estimate is None and t.type not in ("case", "invoice"):
            bits.append("not estimated")
        if t.sprint:
            bits.append(f"sprint {t.sprint}")
        if t.blocked:
            bits.append(t.blocked_reason or "blocked")
        line = f"{t.key + ' ' if t.key else ''}{t.title} ({', '.join(bits)})"
        full = line + (f"\n{t.text}" if t.text else "")
        add(Evidence(evidence_id(t.source, t.id), SOURCE_LABEL.get(t.source, t.source), t.updated or t.created,
                     t.assignee or t.client, _clip(full, 320), t.url, t.client, full, "task", t.id))
    for d in ds.deals:
        hist = ", ".join(x.isoformat() for x in d.close_date_history[:-1])
        line = (f"{d.name}: stage {d.stage or 'unknown'}, {_money(d.amount)}, close date {d.close_date.isoformat() if d.close_date else 'not set'}"
                + (f" (earlier close dates: {hist})" if hist else "")
                + (f", last activity {d.last_activity.isoformat()}" if d.last_activity else ", no logged activity")
                + (f", in this stage since {d.stage_since.isoformat()}" if d.stage_since else ""))
        full = line + (f"\n{d.notes}" if d.notes else "")
        when = datetime.combine(d.last_activity, time(), tzinfo=timezone.utc) if d.last_activity else None
        add(Evidence(evidence_id(d.source, d.id), SOURCE_LABEL.get(d.source, d.source), when, d.owner or d.client, _clip(full, 320), d.url, d.client,
                     full, "deal", d.id, date_only=True))


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


# ----------------------------------------------------------------------------- health


def _first_team_reply(m: Message, by_thread: Dict[str, List[Message]]) -> Optional[datetime]:
    later = [x.when for x in by_thread.get(m.thread or m.id, []) if x.side == "team" and x.when > m.when]
    return min(later) if later else None


def compute_health(ds: Dataset, s: Settings, now: datetime, weeks: int = 6) -> Dict[str, Health]:
    by_thread: Dict[str, List[Message]] = {}
    for m in ds.messages:
        by_thread.setdefault(m.thread or m.id, []).append(m)
    wait = int(s.t("unanswered_working_days"))
    out: Dict[str, Health] = {}
    for c in ds.clients:
        msgs = [m for m in ds.messages if m.client == c.name]
        work = [t for t in ds.tasks if t.client == c.name and t.type != "case"]
        scores: List[int] = []
        latest_reasons: List[str] = []
        smoothed: Optional[float] = None
        for k in range(weeks - 1, -1, -1):
            end = now - timedelta(days=7 * k)
            start = end - timedelta(days=ESCALATION_WINDOW_DAYS)  # escalations weigh on health for two weeks, not one
            reasons: List[str] = []
            esc = 0
            for m in msgs:
                if m.side == "client" and start < m.when <= end:
                    esc += sum(w for _, w in escalation_hits(m.text))
            esc = min(esc, 45)
            if esc:
                reasons.append(f"escalation language in client messages (-{esc})")
            open_q = 0
            for m in msgs:
                if m.side != "client" or not m.to_me or m.when > end:
                    continue
                if working_days_between(m.when.date(), end.date()) < wait:
                    continue
                reply = _first_team_reply(m, by_thread)
                if reply is None or reply > end:
                    open_q += 1
            unanswered = min(open_q * 10, 30)
            if unanswered:
                reasons.append(f"{open_q} client message(s) waiting on you (-{unanswered})")
            overdue_n = 0
            for t in work:
                if t.due and t.due < end.date() and (not t.done or (t.updated and t.updated > end)):
                    overdue_n += 1
            overdue = min(overdue_n * 5, 25)
            if overdue:
                reasons.append(f"{overdue_n} overdue item(s) (-{overdue})")
            raw = max(0, min(100, 100 - esc - unanswered - overdue))
            # Smoothed week to week, so one bad day moves health clearly but not off a cliff.
            smoothed = float(raw) if smoothed is None else SMOOTHING * raw + (1 - SMOOTHING) * smoothed
            scores.append(int(round(smoothed)))
            if k == 0:
                latest_reasons = reasons
        latest = scores[-1]
        h = Health(c.name, latest, status_for(latest, s), scores, _change(scores), latest_reasons or ["no warning signs"])
        cutoff = now - timedelta(days=14)
        h.escalations = [ds.by_ref[m.id] for m in sorted(msgs, key=lambda m: m.when)
                         if m.side == "client" and m.when > cutoff and escalation_hits(m.text) and m.id in ds.by_ref]
        out[c.name] = h
    return out


def _change(trend: List[int]) -> int:
    """Latest week against the average of the four weeks before it, in whole points."""
    prior = trend[-5:-1] or trend[-1:]
    return int(round(trend[-1] - sum(prior) / len(prior)))


def status_for(score: float, s: Settings) -> str:
    return "Green" if score >= s.t("green_at") else "Red" if score < s.t("red_below") else "Amber"


def apply_tone(h: Health, tone: Optional[int], extra_escalations: int, s: Settings, headline: str = "") -> None:
    """Claude's verified read nudges the latest week: tone -2..+2 is worth 4 points a step, and each verified
    escalation quote the phrase list missed costs 5. Older weeks stay as measured."""
    if tone is None and not extra_escalations:
        return
    delta = (tone or 0) * 4 - 5 * extra_escalations
    new = max(0, min(100, h.health + delta))
    if new != h.health:
        h.reasons.append(f"Claude's tone read ({'+' if delta >= 0 else ''}{delta})")
    h.trend[-1] = new
    h.health, h.status, h.tone = new, status_for(new, s), tone
    h.change = _change(h.trend)
    if headline:
        h.headline = headline


# ----------------------------------------------------------------------------- detectors


def _ev(ds: Dataset, ref: str) -> List[str]:
    return [ds.by_ref[ref]] if ref in ds.by_ref else []


def detect(ds: Dataset, s: Settings, now: datetime, health: Dict[str, Health]) -> List[Candidate]:
    today = now.date()
    out: List[Candidate] = []
    clients = {c.name: c for c in ds.clients}
    out += _unanswered(ds, s, now)
    out += _sentiment(ds, s, health, clients)
    out += _work(ds, s, today)
    out += _grooming(ds, s, today)
    out += _deals(ds, s, today, health, clients)
    out += _renewals(ds, s, today, health, clients)
    return dedupe(out)


def _unanswered(ds: Dataset, s: Settings, now: datetime) -> List[Candidate]:
    wait = int(s.t("unanswered_working_days"))
    latest: Dict[str, Message] = {}
    for m in ds.messages:
        if m.side == "client" and m.to_me and not m.replied and working_days_between(m.when.date(), now.date()) >= wait:
            prev = latest.get(m.thread or m.id)
            if prev is None or m.when > prev.when:
                latest[m.thread or m.id] = m  # one action per conversation, about its newest unanswered message
    out = []
    for thread, m in latest.items():
        days = working_days_between(m.when.date(), now.date())
        esc = escalation_hits(m.text)
        what = "email" if m.source == "email" else "message"
        when_txt = _when_phrase(m.when.date(), now.date())
        name = first_name(m.sender)
        about = f' about "{m.subject}"' if m.subject and m.source == "email" else (f" in {m.channel}" if m.channel else "")
        why = f"You haven't replied to {name}'s {what} from {when_txt}{about}: is it resolved?"
        if esc:
            why += " It contains escalation language."
        draft = (f"Hi {name},\n\nSorry for the slow reply to your {what}" + (f' about "{m.subject}"' if m.subject and m.source == "email" else "")
                 + ". I've read it properly and I want to get this resolved. Could we speak for 15 minutes today or tomorrow?\n\n"
                 + (s.user_name or ""))
        out.append(Candidate(
            id=action_id("unanswered", m.client, thread), kind="unanswered", client=m.client, category="client",
            title=f"Reply to {m.sender}'s {what} from {short_day(m.when)}", why=why, evidence_ids=_ev(ds, m.id),
            est_minutes=15 if esc else 10, severity=3 if esc else 2, urgency=min(3.0, days / 2.0),
            urgency_reason=f"waiting {days} working day(s) for your reply", topic=f"thread:{thread}", draft=draft.strip()))
    return out


def _when_phrase(d: date, today: date) -> str:
    gap = (today - d).days
    if gap <= 0:
        return "today"
    if gap == 1:
        return "yesterday"
    if gap < 7 and d.weekday() < today.weekday():
        return f"{d:%A}"
    if gap < 14:
        return f"last {d:%A}"
    return short_day(d)


def _sentiment(ds: Dataset, s: Settings, health: Dict[str, Health], clients: Dict[str, Client]) -> List[Candidate]:
    out = []
    for name, h in health.items():
        drop = h.change <= -15
        if h.status == "Green" and not drop and not h.escalations:
            continue
        if h.status == "Green" and not drop and len(h.escalations) < 2:
            continue
        lead = clients[name].lead if name in clients else ""
        sev = 3 if h.status == "Red" else 2
        trend = f"health {h.health} ({h.status})" + (f", down {abs(h.change):.0f} on the previous four weeks" if h.change < 0 else "")
        why = f"{name} is at {trend}: " + "; ".join(h.reasons[:3]) + "."
        talk = ("Talking points:\n- Acknowledge what has gone wrong, specifically\n- Agree one fix with a date\n"
                "- Confirm who on your side owns it\n- Book a follow-up")
        out.append(Candidate(
            id=action_id("sentiment", name, "relationship"), kind="sentiment", client=name, category="client",
            title=f"Call {name}: the relationship is slipping" if h.status != "Red" else f"Call {name} today: the account is at risk",
            why=why, evidence_ids=list(h.escalations[-4:]), est_minutes=30, severity=sev,
            urgency=3.0 if h.status == "Red" else 1.5 + (1.0 if drop else 0.0),
            urgency_reason=f"health {h.health}, change {h.change:+.0f}", topic="relationship",
            draft=talk + (f"\n(Account lead: {lead})" if lead else "")))
    return out


def _work(ds: Dataset, s: Settings, today: date) -> List[Candidate]:
    out: List[Candidate] = []
    by_client: Dict[str, List[Task]] = {}
    for t in ds.tasks:
        if not t.done:
            by_client.setdefault(t.client, []).append(t)
    case_age = int(s.t("case_age_days"))
    sprint_days = int(s.t("sprint_end_days"))
    for client, tasks in sorted(by_client.items()):
        blocked = [t for t in tasks if t.blocked and t.type not in ("case", "invoice")]
        for t in blocked:
            od = (today - t.due).days if t.due and t.due < today else 0
            why = f"{t.key} is {t.blocked_reason or 'blocked'}" + (f" and {od} day(s) overdue" if od else "") + ". Find out what would unblock it."
            out.append(Candidate(
                id=action_id("blocked", client, t.id), kind="blocked", client=client, category="delivery",
                title=f"Unblock {t.key}: {t.title}", why=why, evidence_ids=_ev(ds, t.id), est_minutes=15, severity=2 if not od else 3,
                urgency=min(3.0, 1.0 + od / 7.0), urgency_reason="blocked" + (f", {od} day(s) overdue" if od else ""), topic=f"task:{t.id}",
                draft=f"Hi {first_name(t.assignee) or 'team'}, what do we need to unblock {t.key}? If it's waiting on {client}, I'll chase them today."))
        overdue = [t for t in tasks if t.due and t.due < today and not t.blocked and t.type not in ("case", "invoice")]
        if overdue:
            worst = max((today - t.due).days for t in overdue)
            keys = ", ".join(t.key for t in sorted(overdue, key=lambda t: t.due)[:5])
            out.append(Candidate(
                id=action_id("overdue", client, "overdue"), kind="overdue", client=client, category="delivery",
                title=f"Clear {len(overdue)} overdue {client} ticket{'s' if len(overdue) != 1 else ''}",
                why=f"{len(overdue)} ticket(s) are past their due date ({keys}); the oldest is {worst} day(s) late.",
                evidence_ids=[e for t in overdue for e in _ev(ds, t.id)], est_minutes=min(60, 15 + 5 * len(overdue)),
                severity=3 if worst >= 5 or len(overdue) >= 3 else 2, urgency=min(3.0, worst / 3.0),
                urgency_reason=f"oldest {worst} day(s) overdue", topic="overdue",
                draft=f"Team, {len(overdue)} {client} tickets are overdue ({keys}). Reply with a realistic new date for yours by end of day."))
        invoices = [t for t in tasks if t.type == "invoice" and t.due and t.due < today]
        for t in invoices:
            late = (today - t.due).days
            out.append(Candidate(
                id=action_id("invoice", client, t.id), kind="invoice", client=client, category="admin",
                title=f"Chase {client}'s overdue invoice {t.key}".strip(), why=f"{t.title} was due {short_day(t.due)} and is {late} day(s) late.",
                evidence_ids=_ev(ds, t.id), est_minutes=10, severity=2, urgency=min(3.0, late / 7.0), urgency_reason=f"{late} day(s) late",
                topic=f"task:{t.id}", draft=f"Hi, a quick reminder that {t.key or 'our invoice'} was due on {short_day(t.due)}. "
                                            "Could you let me know when it is scheduled for payment? Thank you."))
        cases = [t for t in tasks if t.type == "case" and t.created and (today - t.created.date()).days >= case_age]
        for t in cases:
            age = (today - t.created.date()).days
            out.append(Candidate(
                id=action_id("case", client, t.id), kind="case", client=client, category="delivery",
                title=f"Close out {client}'s {t.key}: {t.title}", why=f"This support case has been open {age} days (status {t.status or 'open'}).",
                evidence_ids=_ev(ds, t.id), est_minutes=20, severity=2, urgency=min(3.0, age / 10.0), urgency_reason=f"open {age} days",
                topic=f"task:{t.id}", draft=f"Hi, an update on {t.key} ('{t.title}'): [what has been done, what happens next, by when]."))
        sprints: Dict[str, List[Task]] = {}
        for t in tasks:
            if t.sprint and t.sprint_state == "active" and t.sprint_end and 0 <= (t.sprint_end - today).days <= sprint_days:
                sprints.setdefault(t.sprint, []).append(t)
        for sprint, open_items in sorted(sprints.items()):
            end = open_items[0].sprint_end
            days = (end - today).days
            out.append(Candidate(
                id=action_id("sprint_end", client, sprint), kind="sprint_end", client=client, category="delivery",
                title=f"Trim {sprint}: {len(open_items)} open tickets, ends {short_day(end)}",
                why=f"{sprint} for {client} ends {short_day(end)} with {len(open_items)} ticket(s) still open. Decide what moves to the next sprint.",
                evidence_ids=[e for t in open_items for e in _ev(ds, t.id)][:8], est_minutes=20, severity=2,
                urgency=3.0 - days, urgency_reason=f"sprint ends in {days} day(s)", topic=f"sprint:{sprint}",
                draft=f"For {sprint}: of the {len(open_items)} open tickets, which will truly finish by {short_day(end)}? Everything else moves to the next sprint today."))
    return out


def _grooming(ds: Dataset, s: Settings, today: date) -> List[Candidate]:
    out = []
    need_unest = int(s.t("grooming_unestimated"))
    untouched_days = int(s.t("grooming_untouched_days"))
    need_untouched = int(s.t("grooming_untouched_count"))
    start_days = int(s.t("sprint_start_days"))
    projects: Dict[Tuple[str, str], List[Task]] = {}
    for t in ds.tasks:
        if t.source == "jira" and not t.done and t.type not in ("case", "invoice", "epic"):
            projects.setdefault((t.client, t.key.split("-")[0]), []).append(t)
    for (client, proj), tasks in sorted(projects.items()):
        backlog = [t for t in tasks if t.sprint_state in ("", "future")]
        unest = [t for t in backlog if t.estimate is None]
        stale = [t for t in backlog if t.updated and (today - t.updated.date()).days >= untouched_days]
        upcoming = sorted({(t.sprint_start, t.sprint) for t in tasks if t.sprint_state == "future" and t.sprint_start
                           and 0 <= (t.sprint_start - today).days <= start_days})
        reasons = []
        if len(unest) >= need_unest:
            reasons.append(f"{len(unest)} unestimated tickets")
        if len(stale) >= need_untouched:
            reasons.append(f"{len(stale)} tickets untouched for {untouched_days}+ days")
        if upcoming and unest:
            reasons.append(f"{upcoming[0][1]} starts {short_day(upcoming[0][0])}")
        if not reasons:
            continue
        ev = [e for t in (unest or stale)[:8] for e in _ev(ds, t.id)]
        urgency = 2.5 if upcoming else 1.0
        out.append(Candidate(
            id=action_id("grooming", client, proj), kind="grooming", client=client, category="admin",
            title=f"Groom the {client} backlog ({proj})", why=f"Backlog grooming is due on {client}: " + ", ".join(reasons) + ".",
            evidence_ids=ev, est_minutes=45, severity=2 if upcoming else 1, urgency=urgency,
            urgency_reason=(f"next sprint starts {short_day(upcoming[0][0])}" if upcoming else "backlog hygiene"), topic=f"grooming:{proj}",
            draft=f"Agenda for {proj} grooming (45 min): estimate the {len(unest)} unestimated tickets, close or archive anything untouched "
                  f"for {untouched_days}+ days, and confirm the top of the backlog."))
    return out


def _deals(ds: Dataset, s: Settings, today: date, health: Dict[str, Health], clients: Dict[str, Client]) -> List[Candidate]:
    out = []
    window, quiet, pushes_needed, stuck = (int(s.t("deal_close_window_days")), int(s.t("deal_quiet_days")),
                                           int(s.t("deal_pushes")), int(s.t("stuck_stage_days")))
    for d in ds.deals:
        if d.status != "open":
            continue
        ev = _ev(ds, d.id)
        idle = (today - d.last_activity).days if d.last_activity else None
        idle_txt = f"no activity for {idle} days" if idle is not None else "no logged activity"
        pushes = sum(1 for a, b in zip(d.close_date_history, d.close_date_history[1:]) if b > a)
        if d.close_date and 0 <= (d.close_date - today).days <= window and (idle is None or idle >= quiet):
            days = (d.close_date - today).days
            out.append(Candidate(
                id=action_id("deal_quiet", d.client, d.id), kind="deal_quiet", client=d.client, category="sales",
                title=f"Re-engage the buyer on {d.name}", why=f"{d.name} is due to close {short_day(d.close_date)} ({days} days) but has {idle_txt}.",
                evidence_ids=ev, est_minutes=15, severity=2 if (d.amount or 0) < 50000 else 3, urgency=min(3.0, 3.0 - days / 7.0),
                urgency_reason=f"closes in {days} days, {idle_txt}", topic=f"deal:{d.id}",
                draft=f"Hi, checking in on {d.name}. Is {short_day(d.close_date)} still realistic for a decision? "
                      "If anything has changed on your side, a 15-minute call this week would help me plan."))
        if pushes >= pushes_needed:
            dates = ", ".join(x.isoformat() for x in d.close_date_history)
            out.append(Candidate(
                id=action_id("deal_pushed", d.client, d.id), kind="deal_pushed", client=d.client, category="sales",
                title=f"Qualify {d.name}: close date pushed {pushes} times",
                why=f"The close date of {d.name} has moved {pushes} times ({dates}). Confirm it is real or move it out of the forecast.",
                evidence_ids=ev, est_minutes=20, severity=2, urgency=min(3.0, 1.0 + pushes / 2.0), urgency_reason=f"pushed {pushes} times",
                topic=f"deal:{d.id}", draft=f"Questions for the {d.client} buyer: who signs, what has to happen before they can, and what date would they commit to?"))
        if d.stage_since and (today - d.stage_since).days > stuck:
            in_stage = (today - d.stage_since).days
            out.append(Candidate(
                id=action_id("deal_stuck", d.client, d.id), kind="deal_stuck", client=d.client, category="sales",
                title=f"Move {d.name} forward: {in_stage} days in {d.stage}", why=f"{d.name} has sat in {d.stage} for {in_stage} days ({idle_txt}).",
                evidence_ids=ev, est_minutes=15, severity=1 if (d.amount or 0) < 50000 else 2, urgency=min(3.0, in_stage / 30.0),
                urgency_reason=f"{in_stage} days in stage", topic=f"deal:{d.id}",
                draft=f"Next step for {d.name}: agree one concrete action with the client and a date, and log it in the CRM."))
    return out


def _renewals(ds: Dataset, s: Settings, today: date, health: Dict[str, Health], clients: Dict[str, Client]) -> List[Candidate]:
    out = []
    window = int(s.t("renewal_window_days"))
    for name, c in clients.items():
        h = health.get(name)
        if h is None or h.status == "Green":
            continue
        renewals = [(d.close_date, d) for d in ds.deals if d.client == name and d.kind == "renewal" and d.status == "open" and d.close_date]
        when, deal = min(renewals, key=lambda x: x[0]) if renewals else (c.renewal_date, None)
        if not when or not 0 <= (when - today).days <= window:
            continue
        days = (when - today).days
        ev = _ev(ds, deal.id) if deal else h.escalations[-1:]
        out.append(Candidate(
            id=action_id("renewal", name, f"deal:{deal.id}" if deal else "renewal"), kind="renewal", client=name, category="sales",
            title=f"Protect the {name} renewal ({short_day(when)})",
            why=f"{name} renews on {short_day(when)} ({days} days) and its health is {h.health} ({h.status}).",
            evidence_ids=ev, est_minutes=30, severity=3, urgency=min(3.0, 3.0 - days / 15.0), urgency_reason=f"renews in {days} days",
            topic=f"deal:{deal.id}" if deal else "renewal",
            draft=f"Renewal plan for {name}: fix the open issues first, then book a review with the decision maker before {short_day(when)}."))
    return out


# ----------------------------------------------------------------------------- dedupe

KIND_ORDER = ["renewal", "unanswered", "sentiment", "blocked", "overdue", "deal_pushed", "deal_quiet", "deal_stuck", "case",
              "sprint_end", "invoice", "grooming"]


def dedupe(cands: List[Candidate]) -> List[Candidate]:
    """Merges candidates about the same client and topic (for example one deal that is both quiet and pushed)
    into one action: the most serious one leads, the others' reasons and evidence are folded in."""
    groups: Dict[Tuple[str, str], List[Candidate]] = {}
    for c in cands:
        groups.setdefault((c.client, c.topic), []).append(c)
    out = []
    for items in groups.values():
        items.sort(key=lambda c: (-c.severity, KIND_ORDER.index(c.kind) if c.kind in KIND_ORDER else 99))
        lead = items[0]
        for other in items[1:]:
            lead.why = f"{lead.why} Also: {other.why}"
            lead.evidence_ids += [e for e in other.evidence_ids if e not in lead.evidence_ids]
            lead.urgency = max(lead.urgency, other.urgency)
            lead.est_minutes = max(lead.est_minutes, other.est_minutes)
            lead.merged.append(other.kind)
        out.append(lead)
    return [c for c in out if c.evidence_ids]  # no action without evidence
