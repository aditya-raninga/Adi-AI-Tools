"""The forecast maths. Plain rules and a seeded simulation, no AI: Claude explains and drafts, code computes.

Real probability of a deal = the stage's real win rate (learned from your own won and lost deals that reached that stage,
blended with a default while history is thin) x a multiplier for each warning sign:
  buyer silence    days since the buyer last wrote or met you (your own follow-ups do not count)
  slipped          how many times the close date moved later
  people           how many buyer people took part in the last 30 days
  next step        a dated next step in the future, none, or one already overdue
  stuck            days in the current stage against the typical time your won deals spent there
  past close date  still open after its own close date
The forecast for the period = what is already won + each open deal closing in the period x its real probability; a seeded
Monte Carlo run of win/lose for every deal gives the P10, P50 and P90. Every date-based rule only uses what was known on the
day being scored, so the 8-week trend replays history honestly.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional, Tuple

from .config import DEFAULT_STAGE_RATES
from .models import CATEGORY_LABELS, Activity, Dataset, Deal

VAGUE = re.compile(r"\b(follow.?up|check.?in|touch base|circle back|waiting|tbd|tbc|chase|ping|nudge|keep warm|see if|hopefully)\b|^\W*$", re.I)


def quarter_bounds(d: date) -> Tuple[date, date, str]:
    q = (d.month - 1) // 3
    start = date(d.year, 3 * q + 1, 1)
    end = date(d.year + (q == 3), (3 * q + 3) % 12 + 1, 1) - timedelta(days=1)
    return start, end, f"Q{q + 1} {d.year}"


def _fmt(d: Optional[date]) -> str:
    return f"{d:%b} {d.day}" if d else "none"


@dataclass
class Factor:
    key: str
    label: str
    mult: float
    detail: str
    evidence: List[str] = field(default_factory=list)


@dataclass
class View:
    """One deal as it stood on a given day."""
    deal: Deal
    as_of: date
    status: str
    stage: str
    close_date: Optional[date]
    category: str
    claimed: float  # 0-1
    base: float
    real: float
    factors: List[Factor]
    signals: List[Factor]
    last_buyer: Optional[datetime]
    buyer_people: int
    slips: int
    pushed_days: int
    close_path: List[date]
    stalled: bool
    days_in_stage: Optional[int]

    @property
    def gap(self) -> float:
        return round(self.claimed - self.real, 3)


def state_on(d: Deal, day: date):
    """(exists, status, stage, close_date, category) for a deal as known on `day`."""
    if d.created and d.created > day:
        return False, "", "", None, ""
    status = d.status if (d.status != "open" and d.closed_on and d.closed_on <= day) else "open"
    stage = next((s for w, s in reversed(d.stage_history) if w <= day), None) or (d.stage_history[0][1] if d.stage_history else d.stage)
    close = next((c for w, c in reversed(d.close_history) if w <= day), None) or d.close_date
    cat = next((c for w, c in reversed(d.category_history) if w <= day), None) or d.category
    return True, status, stage, close, cat


def learn_stage_rates(deals: List[Deal], day: date) -> Dict[str, float]:
    reached: Dict[str, List[int]] = {}
    for d in deals:
        if d.status == "open" or not d.closed_on or d.closed_on > day:
            continue
        stages = {s.lower() for _, s in d.stage_history if s.lower() not in ("closed won", "closed lost")} or {d.stage.lower()}
        for s in stages:
            reached.setdefault(s, []).append(1 if d.status == "won" else 0)
    out = dict(DEFAULT_STAGE_RATES)
    for s, xs in reached.items():
        prior = DEFAULT_STAGE_RATES.get(s, 0.25)
        out[s] = round((sum(xs) + 3 * prior) / (len(xs) + 3), 3)
    return out


def typical_stage_days(deals: List[Deal], day: date) -> Dict[str, float]:
    spans: Dict[str, List[int]] = {}
    for d in deals:
        if d.status != "won" or not d.closed_on or d.closed_on > day:
            continue
        pts = d.stage_history + [(d.closed_on, "closed")]
        for (w1, s1), (w2, _) in zip(pts, pts[1:]):
            spans.setdefault(s1.lower(), []).append((w2 - w1).days)
    return {s: median(v) for s, v in spans.items() if v}


def view(d: Deal, acts: List[Activity], day: date, rates: Dict[str, float], typical: Dict[str, float], stall_days: int) -> Optional[View]:
    exists, status, stage, close, cat = state_on(d, day)
    if not exists:
        return None
    end = datetime(day.year, day.month, day.day, 23, 59, tzinfo=timezone.utc)
    mine = [a for a in acts if a.when <= end]
    buyer = [a for a in mine if a.side == "buyer"]
    last_buyer = buyer[-1].when if buyer else None
    if last_buyer is None and d.last_activity and d.last_activity <= day and not acts:
        last_buyer = datetime(d.last_activity.year, d.last_activity.month, d.last_activity.day, 12, tzinfo=timezone.utc)
    people = {a.who for a in buyer if (end - a.when).days <= 30 and a.kind != "meeting"}
    people |= {p.strip() for a in buyer if (end - a.when).days <= 30 and a.kind == "meeting" for p in a.who.split(",") if p.strip()}
    claimed = (d.probability / 100) if (d.probability is not None and status == "open") else DEFAULT_STAGE_RATES.get(stage.lower(), 0.25)
    base = rates.get(stage.lower(), DEFAULT_STAGE_RATES.get(stage.lower(), 0.25))
    path = [c for w, c in d.close_history if w <= day] or ([close] if close else [])
    seq: List[date] = []
    for c in path:
        if not seq or seq[-1] != c:
            seq.append(c)
    slips = sum(1 for a, b in zip(seq, seq[1:]) if b > a)
    pushed = (seq[-1] - seq[0]).days if len(seq) > 1 and seq[-1] > seq[0] else 0
    stage_since = next((w for w, s in reversed(d.stage_history) if w <= day and s == stage), None)
    in_stage = (day - stage_since).days if stage_since else None
    f: List[Factor] = []
    quiet = (end - last_buyer).days if last_buyer else None
    if quiet is None:
        f.append(Factor("silent", "No buyer reply on record", 0.5, "No email or meeting from the buyer is on record."))
    else:
        m = 1.0 if quiet <= 7 else 0.85 if quiet <= 14 else 0.65 if quiet <= 21 else 0.45 if quiet <= 35 else 0.25
        ev = [buyer[-1].id] if buyer else []
        f.append(Factor("silent", "Buyer silence", m, f"Last heard from the buyer {quiet} day(s) ago" + (f" ({buyer[-1].who}, {_fmt(buyer[-1].when.date())})." if buyer else "."), ev))
    f.append(Factor("slipped", "Close date slips", {0: 1.0, 1: 0.85, 2: 0.65}.get(slips, 0.45),
                    "Never moved." if not slips else f"Moved later {slips} time(s), {pushed} days in all: " + " → ".join(_fmt(x) for x in seq) + "."))
    n = len(people)
    f.append(Factor("people", "Buyer people engaged", 1.1 if n >= 3 else 1.0 if n == 2 else 0.8 if n == 1 else 0.6,
                    f"{n} buyer person(s) took part in the last 30 days" + (f": {', '.join(sorted(people))}." if people else ".")))
    if d.next_step_date and d.next_step_date < day:
        f.append(Factor("next_step", "Next step", 0.75, f"Next step was due {_fmt(d.next_step_date)} and is overdue: \"{d.next_step}\"."))
    elif not d.next_step or VAGUE.search(d.next_step):
        f.append(Factor("next_step", "Next step", 0.8, "No specific next step." if not d.next_step else f"Vague next step: \"{d.next_step}\"."))
    else:
        f.append(Factor("next_step", "Next step", 1.05, f"Specific next step: \"{d.next_step}\"" + (f" on {_fmt(d.next_step_date)}." if d.next_step_date else ".")))
    typ = typical.get(stage.lower())
    if in_stage is not None and typ and in_stage > 2 * typ:
        f.append(Factor("stuck", "Time in stage", 0.8, f"{in_stage} days in {stage}; won deals usually spend about {typ:.0f}."))
    elif in_stage is not None:
        f.append(Factor("stuck", "Time in stage", 1.0, f"{in_stage} days in {stage}" + (f"; won deals usually spend about {typ:.0f}." if typ else ".")))
    if close and close < day and status == "open":
        f.append(Factor("past_close", "Past its close date", 0.5, f"Close date {_fmt(close)} has passed and the deal is still open."))
    real = base
    for x in f:
        real *= x.mult
    real = round(max(0.01, min(0.95, real)), 3) if status == "open" else (1.0 if status == "won" else 0.0)
    signals = [x for x in f if x.mult < 1.0]
    if cat == "commit" and status == "open" and real < 0.5:
        signals.append(Factor("commit_gap", "Called commit, evidence says otherwise", 1.0,
                              f"In commit at {claimed:.0%} claimed, but the evidence puts it at {real:.0%}."))
    stalled = status == "open" and (quiet is None or quiet >= stall_days)
    return View(d, day, status, stage, close, cat, round(claimed, 3), round(base, 3), real, f, signals, last_buyer, n, slips, pushed, seq, stalled, in_stage)


def views_on(ds: Dataset, day: date, stall_days: int) -> List[View]:
    rates = learn_stage_rates(ds.deals, day)
    typical = typical_stage_days(ds.deals, day)
    acts: Dict[str, List[Activity]] = {}
    for a in ds.activities:
        acts.setdefault(a.deal, []).append(a)
    for v in acts.values():
        v.sort(key=lambda a: a.when)
    out = []
    for d in ds.deals:
        v = view(d, acts.get(d.id, []), day, rates, typical, stall_days)
        if v is not None:
            out.append(v)
    return out


def percentile(xs: List[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def roll_up(views: List[View], start: date, end: date, sims: int = 4000, seed: int = 7) -> dict:
    won = [v for v in views if v.status == "won" and v.deal.closed_on and start <= v.deal.closed_on <= end]
    lost = [v for v in views if v.status == "lost" and v.deal.closed_on and start <= v.deal.closed_on <= end]
    live = [v for v in views if v.status == "open" and v.close_date and start <= v.close_date <= end and v.category != "omitted"]
    won_amt = sum(v.deal.amount for v in won)
    cats = {}
    for c in ("commit", "best_case", "pipeline"):
        vs = [v for v in live if v.category == c]
        cats[c] = {"label": CATEGORY_LABELS[c], "count": len(vs), "amount": round(sum(v.deal.amount for v in vs), 2),
                   "claimed": round(sum(v.deal.amount * v.claimed for v in vs), 2), "truth": round(sum(v.deal.amount * v.real for v in vs), 2)}
    rng = random.Random(seed)
    totals = []
    for _ in range(sims):
        totals.append(won_amt + sum(v.deal.amount for v in live if rng.random() < v.real))
    expected = won_amt + sum(v.deal.amount * v.real for v in live)
    return {"won": round(won_amt, 2), "won_count": len(won), "lost_count": len(lost),
            "commit_call": round(won_amt + cats["commit"]["amount"], 2),
            "best_case_call": round(won_amt + cats["commit"]["amount"] + cats["best_case"]["amount"], 2),
            "pipeline_total": round(sum(v.deal.amount for v in live), 2), "claimed_weighted": round(won_amt + sum(v.deal.amount * v.claimed for v in live), 2),
            "truth_expected": round(expected, 2), "p10": round(percentile(totals, 0.10), 2), "p50": round(percentile(totals, 0.50), 2),
            "p90": round(percentile(totals, 0.90), 2), "categories": cats, "open_count": len(live)}


def changes(ds: Dataset, today: date, days: int = 7) -> List[dict]:
    """What moved in the last week: close dates pushed or pulled, stage moves, category changes, new deals, wins and losses."""
    since = today - timedelta(days=days)
    out = []
    for d in ds.deals:
        for (w1, c1), (w2, c2) in zip(d.close_history, d.close_history[1:]):
            if since < w2 <= today and c2 != c1:
                out.append({"deal": d.id, "name": d.name, "kind": "pushed" if c2 > c1 else "pulled", "when": w2.isoformat(), "amount": d.amount,
                            "text": f"Close date moved from {_fmt(c1)} to {_fmt(c2)}."})
        for (w1, s1), (w2, s2) in zip(d.stage_history, d.stage_history[1:]):
            if since < w2 <= today and s1 != s2 and not s2.lower().startswith("closed"):
                out.append({"deal": d.id, "name": d.name, "kind": "stage", "when": w2.isoformat(), "amount": d.amount, "text": f"Stage {s1} → {s2}."})
        for (w1, c1), (w2, c2) in zip(d.category_history, d.category_history[1:]):
            if since < w2 <= today and c1 != c2:
                out.append({"deal": d.id, "name": d.name, "kind": "category", "when": w2.isoformat(), "amount": d.amount,
                            "text": f"Forecast call {CATEGORY_LABELS.get(c1, c1)} → {CATEGORY_LABELS.get(c2, c2)}."})
        if d.created and since < d.created <= today:
            out.append({"deal": d.id, "name": d.name, "kind": "new", "when": d.created.isoformat(), "amount": d.amount, "text": "New deal created."})
        if d.status != "open" and d.closed_on and since < d.closed_on <= today:
            out.append({"deal": d.id, "name": d.name, "kind": d.status, "when": d.closed_on.isoformat(), "amount": d.amount,
                        "text": "Closed won." if d.status == "won" else "Closed lost."})
    return sorted(out, key=lambda x: (x["when"], x["name"]), reverse=True)


def deal_facts(v: View, start: date, end: date, today: date) -> str:
    d = v.deal
    lines = [f"Today is {today:%b} {today.day}, {today.year}. Forecast period {start:%b} {start.day} to {end:%b} {end.day}, {end.year}.",
             f"Deal {d.id}: {d.name} with {d.company or 'unknown company'}; owner {d.owner or 'unassigned'}; amount ${d.amount:,.0f}.",
             f"Stage {v.stage}; forecast call {CATEGORY_LABELS.get(v.category, v.category)}; close date {_fmt(v.close_date)}.",
             f"Claimed probability {v.claimed:.0%}. Real win rate for this stage from past deals {v.base:.0%}. Real probability after warning signs {v.real:.0%}.",
             f"Expected value: claimed ${d.amount * v.claimed:,.0f}, real ${d.amount * v.real:,.0f}.",
             "Factors:"]
    for x in v.factors:
        lines.append(f"- {x.label} (x{x.mult:g}): {x.detail}")
    lines.append(f"Next step on record: \"{d.next_step or 'none'}\"" + (f" due {_fmt(d.next_step_date)}." if d.next_step_date else "."))
    lines.append("Buyer contacts (emails): " + (", ".join(d.contacts) or "none on record"))
    lines.append(f"Stalled (no buyer reply in the stall window): {'yes' if v.stalled else 'no'}.")
    return "\n".join(lines)


def portfolio_facts(r: dict, views: List[View], target: float, label: str) -> str:
    lines = [f"Period {label}. Target ${target:,.0f}." if target else f"Period {label}. No target set.",
             f"Won so far ${r['won']:,.0f} ({r['won_count']} deal(s)). Commit call ${r['commit_call']:,.0f}. Best-case call ${r['best_case_call']:,.0f}.",
             f"Evidence-based forecast: expected ${r['truth_expected']:,.0f}; P10 ${r['p10']:,.0f}, P50 ${r['p50']:,.0f}, P90 ${r['p90']:,.0f}.",
             f"Open pipeline closing in the period ${r['pipeline_total']:,.0f} across {r['open_count']} deal(s)."]
    for c in r["categories"].values():
        lines.append(f"- {c['label']}: {c['count']} deal(s), ${c['amount']:,.0f}; claimed-weighted ${c['claimed']:,.0f}, evidence-weighted ${c['truth']:,.0f}.")
    lines.append("Open deals (id, name, owner, call, amount, claimed, real, top warning sign):")
    for v in sorted(views, key=lambda v: -v.deal.amount * (v.claimed - v.real)):
        if v.status != "open":
            continue
        worst = min(v.signals, key=lambda x: x.mult).label if v.signals else "none"
        lines.append(f"- {v.deal.id} | {v.deal.name} | {v.deal.owner} | {CATEGORY_LABELS.get(v.category)} | ${v.deal.amount:,.0f} | "
                     f"{v.claimed:.0%} | {v.real:.0%} | {worst}")
    return "\n".join(lines)
