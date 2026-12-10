"""The numbers. Plain arithmetic and a seeded Monte Carlo, no AI: every figure can be checked by hand.

Cost          hours x each person's cost rate (people.csv); unknown people use the average cost rate.
Margin        (revenue - cost) / revenue.
  fixed       revenue = fee (+ approved change orders); cost = cost so far + remaining hours x recent cost per hour.
  tm          revenue = billable hours x rate, capped at the budget; non-billable hours are written off.
  retainer    the current month: monthly fee against this month's cost, projected to month end.
Forecast      2,000 seeded simulations of the remaining hours. Remaining weeks are drawn from the project's own
              last 8 weeks of hours (bootstrap). With a % complete the remaining hours are hours x (1/pct - 1),
              spread by the week-to-week variation. P10 is the pessimistic margin, P90 the optimistic one.
Status        Leaking when the P50 margin is under the floor; Watch when the P10 is under the floor or the P50 is
              within the watch band of it; else Healthy.
Leaks         rework hours (notes that say redo / again / fix ... again / revisions round), write-offs (non-billable
              hours on billable work), over-servicing (retainer hours over the cap), overrun (projected hours over
              quote) and unbilled scope (out-of-scope work already done and not billed). Each is a money figure.
Change orders hours x the bill rate of the role doing the work. Hours are the hours already logged against the
              request when there are any, else the size estimate (XS 4, S 8, M 16, L 32, XL 60 hours).
"""
from __future__ import annotations

import calendar
import math
import random
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .config import SIZE_HOURS, Settings
from .data import Dataset, Entry, Project

SIMS = 2000
HIST_WEEKS = 8
REWORK_RE = re.compile(r"\b(redo|re-do|rework|again|second time|revisions? round [3-9]|round [3-9]|v[3-9])\b", re.I)


def seed_of(text: str) -> int:
    return sum((i + 1) * ord(c) for i, c in enumerate(text)) % 2_147_483_647


def pct(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


class Rates:
    def __init__(self, ds: Dataset):
        self.cost = {p.name.lower(): p.cost_rate for p in ds.people}
        self.bill = {p.name.lower(): p.bill_rate for p in ds.people}
        self.role_of = {p.name.lower(): p.role for p in ds.people}
        costs = [p.cost_rate for p in ds.people if p.cost_rate]
        bills = [p.bill_rate for p in ds.people if p.bill_rate]
        self.avg_cost = sum(costs) / len(costs) if costs else 70.0
        self.avg_bill = sum(bills) / len(bills) if bills else 150.0
        roles: Dict[str, List[float]] = defaultdict(list)
        for p in ds.people:
            if p.bill_rate:
                roles[p.role.lower()].append(p.bill_rate)
        self.role_bill = {r: sum(v) / len(v) for r, v in roles.items()}
        self.roles = sorted({p.role for p in ds.people})

    def cost_of(self, person: str) -> float:
        return self.cost.get(person.lower()) or self.avg_cost

    def bill_of_role(self, role: str) -> float:
        return round(self.role_bill.get((role or "").lower()) or self.avg_bill, 2)


def weekly(entries: List[Entry], as_of: date, weeks: int = HIST_WEEKS) -> List[float]:
    """Hours in each of the last `weeks` whole 7-day periods ending on as_of, oldest first, from the first entry on."""
    if not entries:
        return []
    first = min(e.day for e in entries)
    out = []
    for i in range(weeks - 1, -1, -1):
        end = as_of - timedelta(days=7 * i)
        start = end - timedelta(days=6)
        if end < first:
            continue
        out.append(sum(e.hours for e in entries if start <= e.day <= end))
    return out


def _sd(v: List[float]) -> float:
    if len(v) < 2:
        return 0.0
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def simulate(p: Project, mine: List[Entry], as_of: date, rates: Rates, extra_pct: float = 0.0, extra_revenue: float = 0.0,
             sims: int = SIMS) -> dict:
    """Seeded Monte Carlo of the project's final margin. Returns P10/P50/P90 margin and hours, and the method."""
    rng = random.Random(seed_of(p.id + p.name))
    hours = sum(e.hours for e in mine)
    cost = sum(e.hours * rates.cost_of(e.person) for e in mine)
    recent = [e for e in mine if e.day > as_of - timedelta(days=28)] or mine
    rh = sum(e.hours for e in recent)
    cph = (sum(e.hours * rates.cost_of(e.person) for e in recent) / rh) if rh else rates.avg_cost
    hist = weekly(mine, as_of) or [0.0]
    mean_w = sum(hist) / len(hist)
    cv = (_sd(hist) / mean_w) if mean_w else 0.3
    billable_share = (sum(e.hours for e in mine if e.billable) / hours) if hours else 1.0
    margins: List[float] = []
    totals: List[float] = []
    revenue_p50 = 0.0
    method = ""
    if p.type == "retainer":
        month_start = as_of.replace(day=1)
        days_in = calendar.monthrange(as_of.year, as_of.month)[1]
        month = [e for e in mine if e.day >= month_start]
        mh = sum(e.hours for e in month)
        mc = sum(e.hours * rates.cost_of(e.person) for e in month)
        weeks_left = (days_in - as_of.day) / 7
        method = f"{as_of:%B} so far ({mh:.0f} h), projected to month end from the last {len(hist)} weeks"
        revenue = p.fee + extra_revenue
        for _ in range(sims):
            rem = sum(rng.choice(hist) for _ in range(int(weeks_left))) + (weeks_left % 1) * rng.choice(hist)
            rem *= 1 + extra_pct
            totals.append(mh + rem)
            margins.append(1 - (mc + rem * cph) / revenue if revenue else 0.0)
        revenue_p50 = revenue
    else:
        weeks_left = max(0.0, ((p.end - as_of).days / 7) if p.end else 0.0)
        use_pct = p.pct_complete is not None and 0 < p.pct_complete < 1 and hours > 0
        if use_pct:
            mean_rem = hours * (1 / p.pct_complete - 1)
            method = f"from your {p.pct_complete * 100:.0f}% complete, spread by week-to-week variation"
        elif weeks_left > 0:
            method = f"recent pace ({mean_w:.0f} h/week over {len(hist)} weeks) until {p.end:%b %d}"
        elif p.end:
            method = f"past its end date ({p.end:%b %d}); assumes no more work"
        else:
            method = "no end date or % complete: assumes it finishes on its quoted hours"
        revs = []
        for _ in range(sims):
            if use_pct:
                rem = max(0.0, mean_rem * (1 + rng.gauss(0, max(0.08, min(0.5, cv * 0.6)))))
            elif weeks_left > 0:
                rem = sum(rng.choice(hist) for _ in range(int(weeks_left))) + (weeks_left % 1) * rng.choice(hist)
            elif p.end:
                rem = 0.0
            else:
                rem = max(0.0, (p.quoted_hours or hours) - hours)
            rem *= 1 + extra_pct
            total_cost = cost + rem * cph
            if p.type == "tm":
                billed = (sum(e.hours for e in mine if e.billable) + rem * billable_share) * p.rate
                revenue = (min(billed, p.fee) if p.fee else billed) + extra_revenue
            else:
                revenue = p.fee + extra_revenue
            revs.append(revenue)
            totals.append(hours + rem)
            margins.append(1 - total_cost / revenue if revenue else 0.0)
        revenue_p50 = pct(revs, 0.5)
    return {"p10": round(pct(margins, 0.10), 4), "p50": round(pct(margins, 0.50), 4), "p90": round(pct(margins, 0.90), 4),
            "hours_p10": round(pct(totals, 0.10), 1), "hours_p50": round(pct(totals, 0.50), 1), "hours_p90": round(pct(totals, 0.90), 1),
            "revenue": round(revenue_p50, 2), "cost_per_hour": round(cph, 2), "method": method,
            "histogram": _histogram(margins)}


def _histogram(margins: List[float], bins: int = 24) -> List[int]:
    if not margins:
        return []
    lo, hi = min(margins), max(margins)
    if hi - lo < 1e-9:
        return [len(margins)]
    out = [0] * bins
    for m in margins:
        out[min(bins - 1, int((m - lo) / (hi - lo) * bins))] += 1
    return out


# ----------------------------------------------------------------------------- change orders


def price_item(item: dict, entries_by_id: Dict[str, Entry], rates: Rates) -> dict:
    """Hours and price for one out-of-scope request. Code only: Claude never sets a price."""
    logged = [entries_by_id[i] for i in item.get("entry_ids", []) if i in entries_by_id]
    logged_hours = round(sum(e.hours for e in logged), 2)
    est = SIZE_HOURS.get(item.get("size", "M"), 16)
    hours = logged_hours if logged_hours else float(est)
    rate = rates.bill_of_role(item.get("role", ""))
    return {"hours": hours, "logged_hours": logged_hours, "estimate_hours": est, "rate": rate, "price": round(hours * rate),
            "work_done": bool(logged_hours)}


# ----------------------------------------------------------------------------- per project


def evaluate_project(p: Project, ds: Dataset, s: Settings, as_of: date, rates: Rates, scope: List[dict], states: Dict[str, str],
                     extra_pct: float = 0.0, approve_cos: bool = False) -> dict:
    mine = sorted((e for e in ds.entries if e.project == p.id and e.day <= as_of), key=lambda e: e.day)
    floor = p.floor if p.floor is not None else s.margin_floor
    hours = sum(e.hours for e in mine)
    cost = sum(e.hours * rates.cost_of(e.person) for e in mine)
    billable_h = sum(e.hours for e in mine if e.billable)
    items = [x for x in scope if x["project"] == p.id]
    out_items = [x for x in items if not x["in_scope"]]
    co_revenue = sum(x["price"] for x in out_items if states.get(x["id"]) in ("approved", "billed")) + \
        (sum(x["price"] for x in out_items if states.get(x["id"]) not in ("approved", "billed", "waived")) if approve_cos else 0)
    fc = simulate(p, mine, as_of, rates, extra_pct, co_revenue)
    base = fc if (not extra_pct and not approve_cos) else None

    # burn
    elapsed = None
    if p.start and p.end and p.end > p.start:
        elapsed = max(0.0, min(1.0, (as_of - p.start).days / (p.end - p.start).days))
    burn, burn_label = None, ""
    if p.type == "fixed" and p.quoted_hours:
        burn = hours / p.quoted_hours
        burn_label = f"{hours:.0f} of {p.quoted_hours:.0f} quoted hours"
    elif p.type == "tm" and p.fee:
        burn = billable_h * p.rate / p.fee
        burn_label = f"{s.currency}{billable_h * p.rate:,.0f} of {s.currency}{p.fee:,.0f} budget"
    elif p.type == "retainer" and p.quoted_hours:
        month_h = sum(e.hours for e in mine if e.day >= as_of.replace(day=1))
        burn = month_h / p.quoted_hours
        days_in = calendar.monthrange(as_of.year, as_of.month)[1]
        elapsed = as_of.day / days_in
        burn_label = f"{month_h:.0f} of {p.quoted_hours:.0f} hours this month"

    # leaks
    leaks = []
    rw = [e for e in mine if REWORK_RE.search(e.notes or "")]
    if rw:
        leaks.append({"kind": "rework", "label": "Rework", "hours": round(sum(e.hours for e in rw), 1),
                      "amount": round(sum(e.hours * rates.cost_of(e.person) for e in rw)),
                      "detail": f"{len(rw)} time entries describe redoing or re-fixing delivered work.", "entry_ids": [e.id for e in rw][-12:]})
    wo = [e for e in mine if not e.billable and p.type == "tm"]
    if wo:
        leaks.append({"kind": "writeoff", "label": "Write-offs", "hours": round(sum(e.hours for e in wo), 1),
                      "amount": round(sum(e.hours for e in wo) * p.rate),
                      "detail": "Hours logged as non-billable on a time-and-materials project.", "entry_ids": [e.id for e in wo][-12:]})
    if p.type == "retainer" and p.quoted_hours:
        over_total, months = 0.0, []
        by_month: Dict[date, float] = defaultdict(float)
        for e in mine:
            by_month[e.day.replace(day=1)] += e.hours
        for m in sorted(by_month)[-3:]:
            if m == as_of.replace(day=1):
                continue
            over = by_month[m] - p.quoted_hours
            if over > 0:
                over_total += over
                months.append(f"{m:%b} {by_month[m]:.0f} h")
        proj_over = max(0.0, fc["hours_p50"] - p.quoted_hours)
        over_total += proj_over
        if over_total > 0:
            eff = p.fee / p.quoted_hours
            leaks.append({"kind": "overservice", "label": "Over-servicing", "hours": round(over_total, 1), "amount": round(over_total * eff),
                          "detail": f"Hours over the {p.quoted_hours:.0f} h monthly cap ({', '.join(months) or 'this month'}"
                                    f"{'; this month projected ' + format(fc['hours_p50'], '.0f') + ' h' if proj_over else ''}).",
                          "entry_ids": []})
    if p.type == "fixed" and p.quoted_hours and fc["hours_p50"] > p.quoted_hours * 1.02:
        over = fc["hours_p50"] - p.quoted_hours
        leaks.append({"kind": "overrun", "label": "Overrun", "hours": round(over, 1), "amount": round(over * fc["cost_per_hour"]),
                      "detail": f"Projected {fc['hours_p50']:.0f} h against {p.quoted_hours:.0f} quoted hours.", "entry_ids": []})
    unbilled = [x for x in out_items if x["work_done"] and states.get(x["id"]) not in ("approved", "billed", "waived")]
    if unbilled:
        leaks.append({"kind": "unbilled_scope", "label": "Unbilled scope", "hours": round(sum(x["hours"] for x in unbilled), 1),
                      "amount": round(sum(x["price"] for x in unbilled)),
                      "detail": f"{len(unbilled)} out-of-scope request(s) already delivered with no change order.",
                      "entry_ids": [i for x in unbilled for i in x["entry_ids"]][:12]})
    leaks.sort(key=lambda x: -x["amount"])

    m = fc["p50"]
    if m < floor:
        status, reason = "Leaking", f"P50 margin {m * 100:.0f}% is under the {floor * 100:.0f}% floor."
    elif fc["p10"] < floor or m < floor + s.watch_band:
        status = "Watch"
        reason = (f"P50 margin {m * 100:.0f}% is within {s.watch_band * 100:.0f} points of the floor." if m < floor + s.watch_band
                  else f"P50 margin {m * 100:.0f}% is fine, but the P10 ({fc['p10'] * 100:.0f}%) falls under the {floor * 100:.0f}% floor.")
    else:
        status, reason = "Healthy", f"P50 margin {m * 100:.0f}%, above the {floor * 100:.0f}% floor even at P10 ({fc['p10'] * 100:.0f}%)."
    at_risk = max(0.0, floor - m) * fc["revenue"]

    # people and weekly series
    people: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0])
    for e in mine:
        people[e.person][0] += e.hours
        people[e.person][1] += e.hours * rates.cost_of(e.person)
    series = []
    if mine:
        wk, cum_h, cum_c = monday(mine[0].day), 0.0, 0.0
        by_w: Dict[date, List[float]] = defaultdict(lambda: [0.0, 0.0])
        for e in mine:
            by_w[monday(e.day)][0] += e.hours
            by_w[monday(e.day)][1] += e.hours * rates.cost_of(e.person)
        while wk <= as_of:
            cum_h += by_w[wk][0]
            cum_c += by_w[wk][1]
            series.append({"week": wk.isoformat(), "hours": round(by_w[wk][0], 1), "cum_hours": round(cum_h, 1), "cum_cost": round(cum_c)})
            wk += timedelta(days=7)

    # invoicing
    invoiced = sum(i.amount for i in ds.invoices if i.project == p.id)
    if p.type == "fixed":
        progress = p.pct_complete if p.pct_complete else (min(1.0, hours / fc["hours_p50"]) if fc["hours_p50"] else 0.0)
        earned = p.fee * progress
    elif p.type == "tm":
        earned = min(billable_h * p.rate, p.fee) if p.fee else billable_h * p.rate
    else:
        start = p.start or (mine[0].day if mine else as_of)
        months = (as_of.year - start.year) * 12 + as_of.month - start.month + 1
        earned = p.fee * max(0, months)
    earned += sum(x["price"] for x in out_items if states.get(x["id"]) == "approved")
    ready = max(0.0, earned - invoiced)

    return {
        "id": p.id, "name": p.name, "client": p.client, "type": p.type, "pm": p.pm, "fee": p.fee, "rate": p.rate,
        "quoted_hours": p.quoted_hours, "start": p.start.isoformat() if p.start else "", "end": p.end.isoformat() if p.end else "",
        "pct_complete": p.pct_complete, "floor": floor, "hours": round(hours, 1), "cost": round(cost), "billable_hours": round(billable_h, 1),
        "forecast": fc, "base_forecast": base, "status": status, "status_reason": reason, "at_risk": round(at_risk),
        "burn": None if burn is None else round(burn, 3), "elapsed": None if elapsed is None else round(elapsed, 3), "burn_label": burn_label,
        "leaks": leaks, "leak_total": round(sum(x["amount"] for x in leaks)),
        "people": [{"name": n, "hours": round(h, 1), "cost": round(c), "role": rates.role_of.get(n.lower(), "")}
                   for n, (h, c) in sorted(people.items(), key=lambda x: -x[1][0])],
        "series": series, "earned": round(earned), "invoiced": round(invoiced), "ready_to_invoice": round(ready),
        "change_orders": [x["id"] for x in out_items], "co_revenue": round(co_revenue),
    }


def utilisation(ds: Dataset, as_of: date, weeks: int = 8) -> dict:
    internal = {p.id for p in ds.projects if p.type == "internal"}
    starts = [monday(as_of) - timedelta(days=7 * i) for i in range(weeks - 1, -1, -1)]
    rows = []
    for person in ds.people:
        cells = []
        for w in starts:
            end = w + timedelta(days=6)
            mine = [e for e in ds.entries if e.person == person.name and w <= e.day <= min(end, as_of)]
            total = sum(e.hours for e in mine)
            bill = sum(e.hours for e in mine if e.billable and e.project not in internal)
            days = min(5, (min(end, as_of) - w).days + 1)
            cap = person.capacity * days / 5 if days > 0 else person.capacity
            cells.append({"week": w.isoformat(), "hours": round(total, 1), "billable": round(bill, 1),
                          "util": round(bill / cap, 3) if cap else 0.0, "load": round(total / cap, 3) if cap else 0.0})
        full = cells[:-1] or cells
        avg = sum(c["util"] for c in full) / len(full) if full else 0.0
        rows.append({"name": person.name, "role": person.role, "capacity": person.capacity, "cells": cells, "avg_util": round(avg, 3)})
    rows.sort(key=lambda r: -r["avg_util"])
    return {"weeks": [w.isoformat() for w in starts], "people": rows,
            "team_util": round(sum(r["avg_util"] for r in rows) / len(rows), 3) if rows else 0.0}
