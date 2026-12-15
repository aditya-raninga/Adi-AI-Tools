"""Estimates and prices. Plain arithmetic, no AI.

- Estimate: each deliverable's days per role are the MEDIAN of what that deliverable really took on your past projects
  (actual days, not estimates). A deliverable you have never built gets no number and is flagged for you to estimate.
- Options (good / better / best): Essentials = tier 1 items; Plus adds tier 2; Complete adds tier 3.
- Fees: days x day rate per role, plus project management (a share of the other days, given to the delivery lead role).
- Contingency: the median overrun of your past projects (actual against estimated), kept between 5% and 40%.
- Price: fees plus contingency, rounded up (to $500 by default). Margin (for you only) uses the cost rates.
- Timeline: phases run one after another; a phase takes as many weeks as its busiest role needs; closure weeks are skipped.
"""
from __future__ import annotations

import math
import re
import statistics
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .config import OPTION_NAMES, OPTION_TAGS
from .models import Library, Role

PM_RX = r"delivery lead|project manager|producer|\bpm\b"


def medians(lib: Library) -> Dict[str, dict]:
    """deliverable id -> {"days": {role: median}, "projects": [names]}"""
    out: Dict[str, dict] = {}
    for d in lib.deliverables:
        done = [p for p in lib.past if d.id in p.items]
        if not done:
            continue
        roles = sorted({r for p in done for r in p.items[d.id]})
        days = {r: round(statistics.median([p.items[d.id].get(r, 0.0) for p in done]) * 2) / 2 for r in roles}
        out[d.id] = {"days": {r: v for r, v in days.items() if v > 0}, "projects": [p.name for p in done]}
    return out


def contingency(lib: Library, s) -> Tuple[float, str, List[dict]]:
    rows = [{"name": p.name, "estimated": p.estimated, "actual": p.actual, "overrun_pct": round((p.actual - p.estimated) / p.estimated * 100, 1)}
            for p in lib.past if p.estimated]
    if s.contingency_pct is not None:
        return s.contingency_pct, f"{s.contingency_pct:g}%, set in settings.ini.", rows
    if len(rows) >= 3:
        med = statistics.median(r["overrun_pct"] for r in rows)
        pct = float(max(5, min(40, round(med))))
        return pct, f"{pct:g}%: your last {len(rows)} projects ran a median {med:.0f}% over their estimates.", rows
    return s.default_contingency_pct, f"{s.default_contingency_pct:g}%, the default (add past projects to base it on your real overruns).", rows


def pm_role(roles: List[Role]) -> Optional[Role]:
    return next((r for r in roles if re.search(PM_RX, r.name, re.I)), None)


def round_up(v: float, step: float) -> float:
    return math.ceil(v / step) * step if step else round(v)


def schedule(items: List[dict], roles: List[Role], start: date, closed, pm: Optional[Role]) -> List[dict]:
    people = {r.name: r.people for r in roles}
    order: List[str] = []
    for i in items:
        if i["phase"] not in order:
            order.append(i["phase"])
    out = []
    week = start - timedelta(days=start.weekday())
    for name in order:
        days: Dict[str, float] = {}
        for i in items:
            if i["phase"] == name:
                for role, d in i["days"].items():
                    if not pm or role != pm.name:
                        days[role] = days.get(role, 0) + d
        weeks = max(1, max([math.ceil(d / (people.get(role, 1) * 5)) for role, d in days.items()] or [1]))
        first, n, last = None, 0, week
        while n < weeks:
            shut = sum(1 for k in range(5) if any(a <= week + timedelta(days=k) <= b for a, b in closed))
            if shut < 3:
                first = first or week
                n += 1
            last = week
            week += timedelta(days=7)
        out.append({"phase": name, "start": first.isoformat(), "end": (last + timedelta(days=4)).isoformat(), "weeks": weeks})
    return out


def price(p: dict, lib: Library, s, today: date) -> dict:
    rate = {r.name: r for r in lib.roles}
    pm = pm_role(lib.roles)
    pct, why, overruns = contingency(lib, s)
    start = today + timedelta(days=s.start_after_days)
    start += timedelta(days=(7 - start.weekday()) % 7)
    scope = [i for i in p.get("scope", []) if i.get("included", True)]
    options = []
    for level in (1, 2, 3):
        chosen = [i for i in scope if int(i.get("tier", 1)) <= level]
        if not chosen or (level > 1 and len(chosen) == len([i for i in scope if int(i.get("tier", 1)) <= level - 1])):
            continue
        days: Dict[str, float] = {}
        for i in chosen:
            for role, d in i["days"].items():
                days[role] = days.get(role, 0) + float(d)
        if pm and s.management_pct:
            other = sum(d for role, d in days.items() if role != pm.name)
            days[pm.name] = days.get(pm.name, 0) + round(other * s.management_pct / 100 * 2) / 2
        fees = sum(d * rate[role].rate for role, d in days.items() if role in rate)
        cont = fees * pct / 100
        total = round_up(fees + cont, s.round_to)
        cost = sum(d * (rate[role].cost or 0) for role, d in days.items() if role in rate)
        phases = schedule(chosen, lib.roles, start, s.closed, pm)
        end = date.fromisoformat(phases[-1]["end"]) if phases else None
        o = {"level": level, "name": OPTION_NAMES[level], "tag": OPTION_TAGS[level], "items": [i["id"] for i in chosen],
             "days": {k: round(v, 1) for k, v in days.items()}, "total_days": round(sum(days.values()), 1), "fees": round(fees, 2),
             "contingency": round(cont, 2), "price": total, "cost": round(cost, 2), "margin": round((total - cost) / total, 3) if total else None,
             "margin_if_overrun": round((total - cost * (1 + pct / 100)) / total, 3) if total else None,
             "phases": phases, "start": phases[0]["start"] if phases else "", "end": end.isoformat() if end else "",
             "fits_budget": (total <= p["budget_high"]) if p.get("budget_high") else None,
             "fits_deadline": (end <= date.fromisoformat(p["deadline"])) if (p.get("deadline") and end) else None}
        options.append(o)
    rec = recommend(options)
    unpriced = [i["name"] for i in scope if not i["days"]]
    return {"options": options, "recommended": rec, "contingency_pct": pct, "contingency_why": why, "overruns": overruns,
            "headline": headline(options, rec, p, s, pct), "unpriced": unpriced, "rates": [{"role": r.name, "rate": r.rate} for r in lib.roles]}


def recommend(options: List[dict]) -> int:
    ok = lambda o: o["fits_budget"] is not False and o["fits_deadline"] is not False  # noqa: E731
    mid = next((o for o in options if o["level"] == 2), None)
    if mid and ok(mid):
        return 2
    fit = [o for o in options if ok(o)]
    return min(fit, key=lambda o: o["level"])["level"] if fit else (options[0]["level"] if options else 1)


def _d(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%B} {d.day}"


def headline(options: List[dict], rec: int, p: dict, s, pct: float) -> str:
    if not options:
        return "No scope to price yet."
    sym = s.symbol
    r = next(o for o in options if o["level"] == rec)
    parts = [f"{len(options)} option(s) from {sym}{options[0]['price']:,.0f} to {sym}{options[-1]['price']:,.0f}. Recommended: {r['name']} at "
             f"{sym}{r['price']:,.0f}, live {_d(r['end'])}."]
    if p.get("budget_high"):
        fits = [o["name"] for o in options if o["fits_budget"]]
        parts.append(f"Budget {sym}{p.get('budget_low') or p['budget_high']:,.0f} to {sym}{p['budget_high']:,.0f}: "
                     + (" and ".join(fits) + " fit." if fits else "no option fits; talk about scope first."))
    if p.get("deadline"):
        fits = [o["name"] for o in options if o["fits_deadline"]]
        parts.append(f"{' and '.join(fits) if fits else 'No option'} meet(s) the {_d(p['deadline'])} deadline.")
    parts.append(f"Contingency {pct:g}% from your past overruns.")
    return " ".join(parts)
