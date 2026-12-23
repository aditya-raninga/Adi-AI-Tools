"""The portfolio maths. Plain code, no AI.

Active projects
- Fit: the project's goal matched to the current goals list; weight 4-5 high, 3 medium, 1-2 low; a retired goal or none: none.
- Delivery odds: your figure if given, else from status (on track, at risk, off track, on hold, not started), lowered when
  % complete trails % of time used by 20 points or more, and for each warning sign in the sponsor's note (blocked,
  re-scoping, sponsor change, slipping, waiting on a dependency), capped at three.
- Value for money, looking forward only: (expected value x delivery odds) / budget still to spend. Money already spent
  is ignored; it is gone whichever way you decide.
- The call, in this order: required (law, contract, client commitment) -> continue, or fix if the odds are low;
  value for money below 1 -> kill; no current goal -> kill below 1.5, else pause; odds below 30% and value for money
  below 1.5 -> kill; low fit or on hold/blocked -> pause; odds below 60% or off track -> fix; otherwise continue.
- Score 0-100 for ranking: fit 35, value for money 35, odds 15, value per person 15.
- Sensitivity: every hand-set constant is moved 20% down and up and every call that flips is listed.

Proposed projects (the queue)
- Cost of delay per month = expected value / 12, x1.5 if urgent, x0.5 if intangible; a fixed-date item adds its penalty
  when a month's delay makes it miss the deadline.
- CD3 = cost of delay per week / weeks to deliver. The queue is ranked by CD3 and funded in that order while the
  people it needs fit in the capacity left (including capacity freed by kills and pauses).
- Order comparison: the queue is delivered two at a time in submission order and in CD3 order, and the value lost
  while waiting over the next 52 weeks is added up for both.

Scenarios: any set of fund / continue / fix / pause / kill choices, totalled the same way, so options can be compared.
"""
from __future__ import annotations

import heapq
import math
import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

WEEKS_PER_MONTH = 52 / 12
DECISIONS = ("continue", "fix", "pause", "kill", "review")
QUEUE_DECISIONS = ("fund", "hold")
NOTE_SIGNALS = [(r"blocked|stuck|waiting (?:on|for)|on hold|paused|can'?t start", "blocked"),
                (r"re-?scop|scope (?:change|creep|grew|growing)|pivot|rethink|change of direction", "scope change"),
                (r"sponsor (?:left|leaving|moved|changed)|new sponsor|no sponsor", "sponsor change"),
                (r"slip|delay|behind|late|overrun|over budget", "delay"),
                (r"vendor|supplier|depends on|until the", "dependency")]
STATUS_ODDS = [(r"off.?track|red", "odds_off_track", "off track"), (r"at.?risk|amber", "odds_at_risk", "at risk"),
               (r"hold|paused|blocked", "odds_on_hold", "on hold"), (r"not.?started|planned|proposed", "odds_not_started", "not started"),
               (r"on.?track|green", "odds_on_track", "on track")]
FIT_POINTS = {"high": 35, "medium": 23, "low": 12, "none": 0}


@dataclass
class Goal:
    name: str
    weight: int = 3
    current: bool = True


@dataclass
class Project:
    id: str
    name: str
    sponsor: str = ""
    client: str = ""
    goal: str = ""
    stage: str = "active"  # active or proposed
    status: str = ""
    pct_complete: Optional[float] = None
    start: Optional[date] = None
    end: Optional[date] = None
    spent: float = 0.0
    remaining: Optional[float] = None
    value: Optional[float] = None  # expected value still to come from finishing it
    fte: float = 0.0
    odds: Optional[float] = None
    mandatory: bool = False
    mandatory_why: str = ""
    note: str = ""
    urgency: str = "standard"  # standard, urgent, fixed date, intangible
    deadline: Optional[date] = None
    penalty: float = 0.0
    weeks: Optional[float] = None


@dataclass
class Portfolio:
    name: str
    goals: List[Goal]
    projects: List[Project]
    capacity_fte: float = 0.0

    def project(self, pid: str) -> Optional[Project]:
        return next((p for p in self.projects if p.id == pid), None)

    @property
    def active(self) -> List[Project]:
        return [p for p in self.projects if p.stage != "proposed"]

    @property
    def proposed(self) -> List[Project]:
        return [p for p in self.projects if p.stage == "proposed"]


def pdate(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10]) if v else None
    except ValueError:
        return None


def _num(v, d=None):
    if v is None or v == "":
        return d
    try:
        n = float(str(v).replace(",", "").replace("$", "").replace("%", ""))
    except ValueError:
        raise ValueError("Portfolio numbers must be numeric.")
    if not math.isfinite(n) or n < 0:
        raise ValueError("Portfolio numbers must be finite and non-negative.")
    return n


def portfolio_from_dict(d: dict) -> Portfolio:
    if not isinstance(d, dict) or not isinstance(d.get("projects", []), list) or not isinstance(d.get("goals", []), list):
        raise ValueError("Use a portfolio object with projects and goals lists.")
    goals = [Goal(str(g["name"]), int(_num(g.get("weight"), 3)), bool(g.get("current", True))) for g in d.get("goals") or []]
    ps = []
    for i, p in enumerate(d.get("projects") or []):
        if not isinstance(p, dict) or not str(p.get("name") or "").strip():
            raise ValueError("Each project needs a name.")
        odds = _num(p.get("odds"))
        if odds is not None and odds > 100:
            raise ValueError("Delivery odds must be between 0 and 100%.")
        ps.append(Project(id=str(p.get("id") or f"P{i + 1:02d}"), name=str(p["name"]), sponsor=str(p.get("sponsor") or ""), client=str(p.get("client") or ""),
                          goal=str(p.get("goal") or ""), stage="proposed" if str(p.get("stage") or "").lower().startswith("prop") else "active",
                          status=str(p.get("status") or ""), pct_complete=_num(p.get("pct_complete")), start=pdate(p.get("start")), end=pdate(p.get("end")),
                          spent=_num(p.get("spent"), 0.0), remaining=_num(p.get("remaining")), value=_num(p.get("value")), fte=_num(p.get("fte"), 0.0),
                          odds=(odds / 100 if odds is not None and odds > 1 else odds), mandatory=bool(p.get("mandatory")),
                          mandatory_why=str(p.get("mandatory_why") or ""), note=str(p.get("note") or ""),
                          urgency=str(p.get("urgency") or "standard").lower(), deadline=pdate(p.get("deadline")), penalty=_num(p.get("penalty"), 0.0),
                          weeks=_num(p.get("weeks"))))
    return Portfolio(str(d.get("name") or "Portfolio"), goals, ps, _num(d.get("capacity_fte"), 0.0))


def portfolio_to_dict(pf: Portfolio) -> dict:
    def pd(p: Project) -> dict:
        out = dict(p.__dict__)
        for k in ("start", "end", "deadline"):
            out[k] = out[k].isoformat() if out[k] else None
        return out
    return {"name": pf.name, "capacity_fte": pf.capacity_fte, "goals": [g.__dict__ for g in pf.goals], "projects": [pd(p) for p in pf.projects]}


# ----------------------------------------------------------------------------- active projects


@dataclass
class Assessed:
    p: Project
    fit: str = ""
    fit_why: str = ""
    odds: float = 0.0
    odds_why: str = ""
    signals: List[Tuple[str, str]] = field(default_factory=list)  # (sentence, label)
    risk_value: Optional[float] = None
    ratio: Optional[float] = None
    decision: str = "review"
    reasons: List[str] = field(default_factory=list)
    score: float = 0.0
    rank: int = 0


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def fit(p: Project, goals: List[Goal]) -> Tuple[str, str]:
    k = norm(p.goal)
    g = next((g for g in goals if norm(g.name) == k), None)
    if g and g.current:
        lv = "high" if g.weight >= 4 else "medium" if g.weight == 3 else "low"
        return lv, f"serves \"{g.name}\" (weight {g.weight} of 5)"
    if g:
        return "none", f"linked to \"{g.name}\", which is no longer a current goal"
    if not k or k in ("none", "no", "na", "n a"):
        return "none", "not linked to any current goal"
    return "", f"linked to \"{p.goal}\", which is not on the goals list"


def signals(note: str) -> List[Tuple[str, str]]:
    out = []
    for sentence in re.split(r"(?<=[.;!?])\s+", note or ""):
        for rx, label in NOTE_SIGNALS:
            if re.search(rx, sentence, re.I):
                out.append((sentence.strip(), label))
                break
    return out


def delivery_odds(p: Project, sig: List[Tuple[str, str]], today: date, k: Dict[str, float]) -> Tuple[float, str]:
    if p.odds is not None:
        return p.odds, f"{p.odds:.0%} as given"
    st = norm(p.status)
    base, why = 0.65, "no status given"
    for rx, key, label in STATUS_ODDS:
        if re.search(rx, st):
            base, why = k[key], f"status {label}"
            break
    if p.pct_complete is not None and p.start and p.end and p.end > p.start and today > p.start:
        used = min(100.0, (today - p.start).days / (p.end - p.start).days * 100)
        if used - p.pct_complete >= 20:
            base -= k["behind_penalty"]
            why += f"; {p.pct_complete:.0f}% done with {used:.0f}% of the time used"
    if sig:
        base -= k["note_penalty"] * min(3, len(sig))
        why += f"; the sponsor's note mentions {', '.join(sorted({s[1] for s in sig}))}"
    return round(max(0.05, min(0.95, base)), 2), why


def classify(a: Assessed, k: Dict[str, float], sym: str) -> None:
    p, r = a.p, a.ratio
    if p.mandatory:
        a.decision = "fix" if a.odds < k["fix_below_odds"] else "continue"
        a.reasons = [f"Required: {p.mandatory_why}" if p.mandatory_why else "Required by law, contract or a client commitment."]
        if a.decision == "fix":
            a.reasons.append(f"Delivery odds are {a.odds:.0%} ({a.odds_why}).")
        return
    if a.fit == "" or r is None:
        missing = [x for x, ok in (("a current goal", a.fit != ""), ("an expected value", p.value is not None), ("the budget left", p.remaining is not None)) if not ok]
        a.decision, a.reasons = "review", [f"Not enough to decide: missing {', '.join(missing)}."]
        return
    vfm = f"Finishing it costs {sym}{p.remaining:,.0f} more for about {sym}{a.risk_value:,.0f} of value at {a.odds:.0%} delivery odds ({r:.1f} to 1)."
    sunk = f" The {sym}{p.spent:,.0f} already spent is gone either way." if p.spent else ""
    blocked = next((s for s in a.signals if s[1] == "blocked"), None)
    if r < k["kill_below_ratio"]:
        a.decision, a.reasons = "kill", [vfm + sunk]
    elif a.fit == "none":
        a.decision = "kill" if r < k["weak_ratio"] else "pause"
        a.reasons = [f"It does not serve a current goal: {a.fit_why}.", vfm]
    elif a.odds < k["kill_below_odds"] and r < k["weak_ratio"]:
        a.decision, a.reasons = "kill", [f"Delivery odds are only {a.odds:.0%} ({a.odds_why}).", vfm]
    elif a.fit == "low":
        a.decision, a.reasons = "pause", [f"Low fit with current goals: {a.fit_why}.", vfm]
    elif re.search(r"hold|paused|blocked", norm(p.status)) or blocked:
        a.decision, a.reasons = "pause", [f"It is blocked: \"{blocked[0].rstrip('.')}\"." if blocked else f"It is {p.status.lower()}.", vfm]
    elif a.odds < k["fix_below_odds"] or re.search(r"off.?track|red", norm(p.status)):
        a.decision, a.reasons = "fix", [f"Worth doing ({a.fit} fit, {r:.1f} to 1), but delivery odds are {a.odds:.0%} ({a.odds_why})."]
    else:
        a.decision, a.reasons = "continue", [f"{a.fit.title()} fit: {a.fit_why}. {vfm}"]


def assess(pf: Portfolio, today: date, k: Dict[str, float], sym: str = "$") -> List[Assessed]:
    out = []
    for p in pf.active:
        a = Assessed(p=p)
        a.fit, a.fit_why = fit(p, pf.goals)
        a.signals = signals(p.note)
        a.odds, a.odds_why = delivery_odds(p, a.signals, today, k)
        if p.value is not None:
            a.risk_value = round(p.value * a.odds, 2)
            if p.remaining:
                a.ratio = round(a.risk_value / p.remaining, 2)
            elif p.remaining == 0:
                a.ratio = 99.0
        classify(a, k, sym)
        out.append(a)
    per = sorted((a.risk_value or 0) / a.p.fte for a in out if a.p.fte and a.risk_value is not None)
    for a in out:
        e = 7.5
        if a.p.fte and a.risk_value is not None and per:
            x = a.risk_value / a.p.fte
            e = 15 * sum(1 for y in per if y <= x) / len(per)
        a.score = round(FIT_POINTS.get(a.fit, 10) + min(a.ratio or 0, 3) / 3 * 35 + a.odds * 15 + e, 1)
    for i, a in enumerate(sorted(out, key=lambda x: -x.score), 1):
        a.rank = i
    return out


def sensitivity(pf: Portfolio, today: date, k: Dict[str, float], step: float = 0.2) -> List[dict]:
    base = {a.p.id: a.decision for a in assess(pf, today, k)}
    flips = []
    for knob in k:
        if knob in ("urgent_factor", "intangible_factor"):
            continue
        for f in (1 - step, 1 + step):
            k2 = dict(k)
            k2[knob] = round(k[knob] * f, 4)
            for a in assess(pf, today, k2):
                if a.decision != base[a.p.id]:
                    flips.append({"project": a.p.id, "knob": knob, "change": f"{f - 1:+.0%}", "from_value": k[knob], "to_value": k2[knob],
                                  "decision": base[a.p.id], "flips_to": a.decision})
    return flips


# ----------------------------------------------------------------------------- the queue (cost of delay)


def cod_month(p: Project, k: Dict[str, float]) -> float:
    v = (p.value or 0) / 12
    return v * (k["urgent_factor"] if p.urgency == "urgent" else k["intangible_factor"] if p.urgency == "intangible" else 1.0)


def cd3(p: Project, k: Dict[str, float]) -> float:
    return round(cod_month(p, k) / WEEKS_PER_MONTH / p.weeks, 1) if p.weeks else 0.0


def month_delay(p: Project, k: Dict[str, float], today: date) -> Tuple[float, str]:
    base = cod_month(p, k)
    if p.urgency == "fixed date" and p.deadline and p.penalty:
        done = today + timedelta(weeks=p.weeks or 0)
        if done <= p.deadline < done + timedelta(days=30):
            return base + p.penalty, f"a month's delay misses the {p.deadline:%b} {p.deadline.day} deadline and adds the penalty"
    return base, {"urgent": "urgent: counted at 1.5x", "intangible": "intangible: counted at 0.5x"}.get(p.urgency, "a month of value not delivered")


def schedule(order: List[Project], slots: int) -> Dict[str, Tuple[float, float]]:
    free = [0.0] * max(1, slots)
    heapq.heapify(free)
    out = {}
    for p in order:
        s = heapq.heappop(free)
        out[p.id] = (s, s + (p.weeks or 0))
        heapq.heappush(free, s + (p.weeks or 0))
    return out


def waiting_cost(order: List[Project], k: Dict[str, float], today: date, slots: int = 2, horizon: int = 52) -> float:
    plan, total = schedule(order, slots), 0.0
    for p in order:
        end = plan[p.id][1]
        total += cod_month(p, k) / WEEKS_PER_MONTH * min(end, horizon)
        if p.urgency == "fixed date" and p.deadline and p.penalty and today + timedelta(weeks=end) > p.deadline:
            total += p.penalty
    return round(total)


def queue(pf: Portfolio, k: Dict[str, float], today: date, capacity_left: float, overrides: Optional[Dict[str, str]] = None) -> dict:
    items = sorted(pf.proposed, key=lambda p: (-cd3(p, k), p.id))
    left, rows = capacity_left, []
    for i, p in enumerate(items, 1):
        choice = (overrides or {}).get(p.id)
        fits = p.fte <= left + 1e-9
        funded = (choice == "fund") or (choice is None and fits)
        if funded:
            left -= p.fte
        md, why = month_delay(p, k, today)
        rows.append({"id": p.id, "rank": i, "cd3": cd3(p, k), "cod_month": round(cod_month(p, k)), "month_delay": round(md), "month_delay_why": why,
                     "funded": funded, "fits": fits, "override": choice})
    sub = list(pf.proposed)
    return {"rows": rows, "capacity_after": round(left, 2), "waiting_cost_submitted": waiting_cost(sub, k, today),
            "waiting_cost_cd3": waiting_cost(items, k, today)}


# ----------------------------------------------------------------------------- scenarios


def evaluate(pf: Portfolio, assessed: List[Assessed], k: Dict[str, float], today: date, choices: Dict[str, str], capacity: float) -> dict:
    """Totals for one set of choices. choices: active id -> continue/fix/pause/kill; proposed id -> fund/hold."""
    by = {a.p.id: a for a in assessed}
    run = [a for a in assessed if choices.get(a.p.id, a.decision) in ("continue", "fix", "review")]
    stop = [a for a in assessed if choices.get(a.p.id, a.decision) in ("pause", "kill")]
    funded = [p for p in pf.proposed if choices.get(p.id) == "fund"]
    held = [p for p in pf.proposed if choices.get(p.id) != "fund"]
    fte = sum(a.p.fte for a in run) + sum(p.fte for p in funded)
    budget = sum(a.p.remaining or 0 for a in run) + sum(p.remaining or 0 for p in funded)
    value = sum(a.risk_value or 0 for a in run) + sum((p.value or 0) * k["odds_not_started"] for p in funded)
    return {"fte": round(fte, 2), "capacity": capacity, "utilisation": round(100 * fte / capacity, 1) if capacity else None,
            "budget": round(budget), "value": round(value), "value_per_dollar": round(value / budget, 2) if budget else None,
            "freed_fte": round(sum(a.p.fte for a in stop), 2), "budget_saved": round(sum(a.p.remaining or 0 for a in stop)),
            "running": len(run), "stopped": len(stop), "funded": len(funded),
            "waiting_cost_month": round(sum(cod_month(p, k) for p in held)), "_by": len(by)}


def recommended_choices(pf: Portfolio, assessed: List[Assessed], k: Dict[str, float], today: date, capacity: float) -> Dict[str, str]:
    ch = {a.p.id: a.decision for a in assessed}
    used = sum(a.p.fte for a in assessed if a.decision in ("continue", "fix", "review"))
    q = queue(pf, k, today, capacity - used)
    for r in q["rows"]:
        ch[r["id"]] = "fund" if r["funded"] else "hold"
    return ch


def as_is_choices(pf: Portfolio, assessed: List[Assessed]) -> Dict[str, str]:
    ch = {a.p.id: ("pause" if re.search(r"hold|paused", norm(a.p.status)) else "continue") for a in assessed}
    ch.update({p.id: "hold" for p in pf.proposed})
    return ch
