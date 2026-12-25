"""The 13-week cash forecast. Plain maths, no AI.

1. Learn how late each client really pays, from their paid invoices.
2. Monte Carlo (seeded, 2,000 futures): in each future, every open invoice and every
   scheduled retainer or milestone is paid on its due date plus a lateness drawn from
   that client's own paid invoices (clients with fewer than 3 paid invoices also draw
   from everyone's history). An invoice that is already overdue is drawn only from
   lateness values longer than it has already waited. One already later than anything
   in the history is treated as uncollected if it is over the uncollected limit (90 days
   by default), and otherwise paid at a random point 1 to 6 weeks from now. Each
   pipeline deal closes or not with its stated probability.
3. Take off payroll, rent, bills and other costs, week by week (these are fixed).
4. The three cases are percentiles of closing cash across the futures, week by week:
   conservative = P10, base = P50, best = P90. The share of futures below the buffer
   in each week is shown too.
5. Flag the weeks cash falls below your buffer (by the case's closing cash).

For explanation (which invoices are still unpaid in the danger week, the chase list's
cash impact), each invoice also has a single expected date per case: the client's
worst recent lateness, average lateness, or on time.
"""
from __future__ import annotations

import random
import re
import statistics
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .models import Contact, Deal, Expense, Invoice, Notes, Scheduled
from .sources.csvfiles import add_months, client_key

CASES = ("conservative", "base", "best")
CASE_LABEL = {"conservative": "Conservative (P10)", "base": "Base (P50)", "best": "Best (P90)"}
CASE_PCT = {"conservative": 0.10, "base": 0.50, "best": 0.90}
SIMULATIONS = 2000
HISTORY_DRAWS = 12  # most recent paid invoices per client used as its lateness distribution
PER_MONTH = {"weekly": 52 / 12, "biweekly": 26 / 12, "semimonthly": 2, "monthly": 1, "quarterly": 1 / 3, "annually": 1 / 12}


@dataclass
class Behaviour:
    client: str
    lateness: List[Tuple[Invoice, int]] = field(default_factory=list)  # paid invoices, oldest first, with days late
    avg_late: float = 0.0
    worst_late: float = 0.0
    trend: Optional[float] = None  # recent average minus earlier average; positive = paying later
    revenue: float = 0.0
    share: float = 0.0
    assumed: bool = False  # no payment history: using the average across clients

    @property
    def paid_count(self) -> int:
        return len(self.lateness)


@dataclass
class Flow:
    day: date
    amount: float  # positive = money in, negative = money out
    label: str
    kind: str  # invoice, scheduled, pipeline, or a cost category
    client: str = ""
    invoice: Optional[Invoice] = None
    due: Optional[date] = None


@dataclass
class Week:
    index: int
    start: date
    end: date
    money_in: Dict[str, float] = field(default_factory=dict)
    money_out: float = 0.0
    closing: Dict[str, float] = field(default_factory=dict)
    outflows: List[Flow] = field(default_factory=list)
    inflows: Dict[str, List[Flow]] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"Week {self.index} ({self.start:%b %d} – {self.end:%b %d})".replace(" 0", " ")


@dataclass
class ChaseItem:
    invoice: Invoice
    amount: float  # outstanding, in the main currency
    days_overdue: int
    impact: str  # High, Medium, Low
    impact_text: str
    risk: str  # High, Medium, Low
    reasons: List[str]
    risk_reasons: List[str]
    tone: str  # friendly, firm, final
    approach: str
    contact_name: str = ""
    email: str = ""
    previous: List[Tuple[date, str]] = field(default_factory=list)
    note: str = ""  # Claude's one-line take, when available
    drafts: Dict[str, Dict[str, str]] = field(default_factory=dict)
    drafts_template: Dict[str, bool] = field(default_factory=dict)


@dataclass
class Result:
    as_of: date
    cash: float
    buffer: float
    buffer_note: str
    weeks: List[Week]
    behaviours: Dict[str, Behaviour]
    danger: Dict[str, List[Week]]
    chase: List[ChaseItem]
    headline: str
    headline_week: Optional[Week]
    unpaid_at_danger: List[Tuple[str, str, float, date]]  # (client, invoice, amount, due) still unpaid in the headline week
    overdue_total: float
    uncollected: List[Tuple[Invoice, float, int]]
    fixed_monthly: float
    flows: Dict[str, List[Flow]]
    sentiment: Dict[str, Tuple[str, str]]
    summary: Dict = field(default_factory=dict)
    p_below_buffer: List[float] = field(default_factory=list)  # per week, share of simulated futures below the buffer
    p_negative: List[float] = field(default_factory=list)  # per week, share of futures with cash below zero
    simulations: int = 0


# --------------------------------------------------------------------------- helpers

def to_main(amount: float, currency: str, s, notes: Notes, what: str) -> Optional[float]:
    cur = (currency or "").upper()
    if not cur or cur == s.currency:
        return amount
    rate = s.fx.get(cur)
    if rate:
        return amount * rate
    notes.add(f"{what} is in {cur}, and there is no {cur} rate in settings.ini under [fx], so it was left out. Add a line like  {cur} = 1.25")
    return None


def due_date(inv: Invoice, contacts: Dict[str, Contact], default_terms: int) -> Optional[date]:
    if inv.due:
        return inv.due
    if inv.issued:
        c = contacts.get(client_key(inv.client))
        return inv.issued + timedelta(days=c.terms_days if c and c.terms_days is not None else default_terms)
    return None


def _percentile(values: List[float], q: float) -> float:
    v = sorted(values)
    if not v:
        return 0.0
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def first_monday_after(d: date) -> date:
    nxt = d + timedelta(days=1)
    return nxt + timedelta(days=(7 - nxt.weekday()) % 7)


# --------------------------------------------------------------------------- 1. how each client pays

def learn(invoices: List[Invoice], contacts: Dict[str, Contact], s, as_of: date, amounts: Dict[int, float]) -> Dict[str, Behaviour]:
    since = add_months(as_of, -s.history_months)
    out: Dict[str, Behaviour] = {}
    for inv in invoices:
        key = client_key(inv.client)
        b = out.setdefault(key, Behaviour(client=inv.client))
        if inv.issued and inv.issued >= since and inv.issued <= as_of:
            b.revenue += amounts.get(id(inv), 0.0)
        due = due_date(inv, contacts, s.payment_terms_days)
        if inv.paid_on and due and since <= inv.paid_on <= as_of:
            b.lateness.append((inv, (inv.paid_on - due).days))
    total = sum(b.revenue for b in out.values()) or 1.0
    every = [late for b in out.values() for _, late in b.lateness]
    portfolio_avg = statistics.mean(every) if every else 0.0
    portfolio_worst = _percentile(every, 0.8) if every else 14.0
    for b in out.values():
        b.share = b.revenue / total
        b.lateness.sort(key=lambda x: x[0].paid_on)
        lates = [l for _, l in b.lateness]
        if not lates:
            b.assumed = True
            b.avg_late, b.worst_late = portfolio_avg, max(portfolio_avg, portfolio_worst)
            continue
        recent = lates[-6:]
        b.avg_late = statistics.mean(recent)
        b.worst_late = max(recent)
        if len(lates) >= 4:
            half = min(3, len(lates) // 2)
            b.trend = statistics.mean(lates[-half:]) - statistics.mean(lates[-2 * half:-half])
    out["__portfolio__"] = Behaviour(client="(clients without history)", avg_late=portfolio_avg, worst_late=max(portfolio_avg, portfolio_worst), assumed=True)
    return out


@dataclass
class Receivable:
    """Money expected in: an open invoice, a scheduled invoice, or a pipeline deal."""
    amount: float
    due: date
    client: str
    kind: str  # invoice, scheduled or pipeline
    probability: float = 1.0  # pipeline only


def lateness_pool(client: str, behaviours: Dict[str, Behaviour]) -> List[int]:
    """The client's own recent lateness values; topped up with everyone's when it has fewer than 3."""
    b = behaviours.get(client_key(client))
    own = [l for _, l in b.lateness][-HISTORY_DRAWS:] if b else []
    if len(own) >= 3:
        return own
    every = [l for k, x in behaviours.items() if k != "__portfolio__" for _, l in x.lateness]
    return own + every if (own + every) else [0]


def simulate_cash(receivables: List[Receivable], outflows: List[Flow], weeks: List[Week], cash: float, behaviours: Dict[str, Behaviour],
                  as_of: date, s, n: int = SIMULATIONS, seed: Optional[int] = None) -> List[List[float]]:
    """Closing cash per week for n simulated futures: result[week][future]. Seeded by the as-of date unless given."""
    rnd = random.Random(zlib.crc32(as_of.isoformat().encode()) if seed is None else seed)
    week_out = [sum(-f.amount for f in outflows if w.start <= f.day <= w.end) for w in weeks]
    pools = {rc.client: lateness_pool(rc.client, behaviours) for rc in receivables}
    horizon_end = weeks[-1].end
    closing: List[List[float]] = [[0.0] * n for _ in weeks]
    for k in range(n):
        ins = [0.0] * len(weeks)
        for rc in receivables:
            if rc.kind == "pipeline":
                if rnd.random() >= rc.probability:
                    continue
                when = rc.due
            else:
                waited = (as_of - rc.due).days
                pool = pools[rc.client]
                if waited >= 0:
                    longer = [l for l in pool if l > waited]
                    if longer:
                        when = rc.due + timedelta(days=rnd.choice(longer))
                    elif waited > s.uncollected_after_days:
                        continue  # later than anything seen and past the limit: not collected
                    else:
                        when = as_of + timedelta(days=rnd.randint(7, 42))
                else:
                    when = rc.due + timedelta(days=rnd.choice(pool))
                when = max(when, as_of + timedelta(days=1))
            if when > horizon_end:
                continue
            for i, w in enumerate(weeks):
                if w.start <= when <= w.end:
                    ins[i] += rc.amount
                    break
        running = cash
        for i in range(len(weeks)):
            running += ins[i] - week_out[i]
            closing[i][k] = running
    return closing


def behaviour_for(client: str, behaviours: Dict[str, Behaviour]) -> Behaviour:
    return behaviours.get(client_key(client)) or behaviours["__portfolio__"]


def expected_payment(case: str, due: date, b: Behaviour, as_of: date, s) -> Optional[date]:
    """When the money is expected to arrive, or None if it is treated as uncollected."""
    overdue = (as_of - due).days
    if case == "best":
        return max(due, as_of + timedelta(days=3))
    if case == "base":
        when = due + timedelta(days=round(max(b.avg_late, 0)))
        # Already later than this client usually pays: assume two more weeks.
        return when if when > as_of else as_of + timedelta(days=14)
    if overdue > s.uncollected_after_days:
        return None
    when = due + timedelta(days=round(max(b.worst_late, 0)))
    return when if when > as_of else as_of + timedelta(days=30)


# --------------------------------------------------------------------------- 2-4. the forecast

def _month_end(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _half_month(start: date, n: int) -> date:
    """The n-th twice-a-month date from start: the 15th and month end, or start's day and about 15 days later."""
    base = add_months(start, n // 2)
    if n % 2 == 0:
        return _month_end(base) if start == _month_end(start) else base
    if start.day == 15:
        return _month_end(base)
    if start == _month_end(start):
        return add_months(start, n // 2 + 1).replace(day=15)
    if start.day < 15:
        return min(base + timedelta(days=15), _month_end(base))
    return add_months(start, n // 2 + 1) - timedelta(days=15)


def _occurrences(start: date, freq: str, until: date, as_of: date, end: Optional[date]) -> List[date]:
    """Dates a repeating cost or invoice falls on, after the as-of date and up to the horizon."""
    out, d, n = [], start, 0
    while d <= until and n < 2000:
        if end and d > end:
            break
        if d > as_of:
            out.append(d)
        if freq == "once":
            break
        n += 1
        if freq in ("weekly", "biweekly"):
            d = start + timedelta(days=(7 if freq == "weekly" else 14) * n)
        elif freq == "semimonthly":
            d = _half_month(start, n)
        else:
            d = add_months(start, {"monthly": 1, "quarterly": 3, "annually": 12}.get(freq, 1) * n)
    return out


def build(invoices: List[Invoice], expenses: List[Expense], schedule: List[Scheduled], deals: List[Deal], contacts: Dict[str, Contact],
          cash: float, s, as_of: date, notes: Notes, sentiment: Dict[str, Tuple[str, str]], chase_log: Dict[str, List[Tuple[date, str]]]) -> Result:
    week1 = first_monday_after(as_of)
    horizon = week1 + timedelta(days=7 * s.weeks - 1)

    # Convert currencies once.
    amounts: Dict[int, float] = {}
    outstanding: Dict[int, float] = {}
    kept: List[Invoice] = []
    for inv in invoices:
        a = to_main(inv.amount, inv.currency, s, notes, f"Invoice {inv.number} ({inv.client})")
        if a is None:
            continue
        rate = a / inv.amount if inv.amount else 1.0
        amounts[id(inv)], outstanding[id(inv)] = a, inv.outstanding * rate
        kept.append(inv)
    behaviours = learn(kept, contacts, s, as_of, amounts)

    flows: Dict[str, List[Flow]] = {c: [] for c in CASES}
    receivables: List[Receivable] = []
    uncollected: List[Tuple[Invoice, float, int]] = []
    no_date = 0
    for inv in kept:
        if not inv.is_open:
            continue
        due = due_date(inv, contacts, s.payment_terms_days)
        if not due:
            no_date += 1
            continue
        b = behaviour_for(inv.client, behaviours)
        receivables.append(Receivable(outstanding[id(inv)], due, inv.client, "invoice"))
        for case in CASES:
            when = expected_payment(case, due, b, as_of, s)
            if when is None:
                if case == "conservative":
                    uncollected.append((inv, outstanding[id(inv)], (as_of - due).days))
                continue
            flows[case].append(Flow(when, outstanding[id(inv)], f"{inv.client} {inv.number}", "invoice", inv.client, inv, due))
    if no_date:
        notes.add(f"{no_date} open invoice(s) have no due date or invoice date, so they were left out of the forecast.")

    # Retainers and milestones not invoiced yet.
    for item in schedule:
        amt = to_main(item.amount, item.currency, s, notes, f"Scheduled income for {item.client}")
        if amt is None:
            continue
        c = contacts.get(client_key(item.client))
        terms = item.terms_days if item.terms_days is not None else (c.terms_days if c and c.terms_days is not None else s.payment_terms_days)
        b = behaviour_for(item.client, behaviours)
        for d in _occurrences(item.invoice_date, item.frequency, horizon, as_of, item.end_date):
            due = d + timedelta(days=terms)
            label = f"{item.client}: {item.description or ('retainer' if item.frequency != 'once' else 'milestone')} (to invoice {d:%b} {d.day})"
            receivables.append(Receivable(amt, due, item.client, "scheduled"))
            for case in CASES:
                when = expected_payment(case, due, b, as_of, s)
                if when:
                    flows[case].append(Flow(when, amt, label, "scheduled", item.client, None, due))

    # Pipeline, best case only.
    for deal in deals:
        amt = to_main(deal.amount, deal.currency, s, notes, f"Deal {deal.name}")
        if amt is None or deal.probability <= 0:
            continue
        close = deal.close_date if deal.close_date and deal.close_date > as_of else as_of + timedelta(days=30)
        when = close + timedelta(days=s.payment_terms_days)
        receivables.append(Receivable(amt, when, deal.client, "pipeline", deal.probability))
        flows["best"].append(Flow(when, amt * deal.probability, f"{deal.name} ({deal.probability * 100:.0f}% of {s.symbol}{amt:,.0f})", "pipeline", deal.client))

    # Costs.
    outs: List[Flow] = []
    for e in expenses:
        if e.frequency == "once" and e.next_date <= as_of:
            outs.append(Flow(as_of + timedelta(days=1), -e.amount, f"{e.name} (overdue)", e.category))
            continue
        for d in _occurrences(e.next_date, e.frequency, horizon, as_of, e.end_date):
            outs.append(Flow(d, -e.amount, e.name, e.category))
    for case in CASES:
        flows[case] += outs

    fixed_monthly = sum(e.amount * PER_MONTH.get(e.frequency, 0) for e in expenses)
    if s.cash_buffer is not None:
        buffer, buffer_note = s.cash_buffer, "your buffer"
    else:
        buffer, buffer_note = round(fixed_monthly, -2), "one month of fixed costs"

    weeks: List[Week] = []
    for i in range(s.weeks):
        start = week1 + timedelta(days=7 * i)
        weeks.append(Week(index=i + 1, start=start if i else as_of + timedelta(days=1), end=start + timedelta(days=6)))
    weeks[0].start = as_of + timedelta(days=1)
    for w in weeks:
        w.outflows = sorted([f for f in outs if w.start <= f.day <= w.end], key=lambda f: f.amount)
        w.money_out = -sum(f.amount for f in w.outflows)
        for case in CASES:
            w.inflows[case] = sorted((f for f in flows[case] if f.amount > 0 and w.start <= f.day <= w.end), key=lambda f: -f.amount)
    n = getattr(s, "simulations", SIMULATIONS) or SIMULATIONS
    sims = simulate_cash(receivables, outs, weeks, cash, behaviours, as_of, s, n)
    previous = {c: cash for c in CASES}
    for i, w in enumerate(weeks):
        for case in CASES:
            w.closing[case] = _percentile(sims[i], CASE_PCT[case])
            # money in is what reconciles the percentile path: opening + in - out = closing
            w.money_in[case] = w.closing[case] - previous[case] + w.money_out
            previous[case] = w.closing[case]
    danger = {c: [w for w in weeks if w.closing[c] < buffer] for c in CASES}

    result = Result(as_of=as_of, cash=cash, buffer=buffer, buffer_note=buffer_note, weeks=weeks, behaviours=behaviours, danger=danger,
                    chase=[], headline="", headline_week=None, unpaid_at_danger=[], overdue_total=0.0, uncollected=uncollected,
                    fixed_monthly=fixed_monthly, flows=flows, sentiment=sentiment, simulations=n,
                    p_below_buffer=[sum(1 for x in col if x < buffer) / n for col in sims],
                    p_negative=[sum(1 for x in col if x < 0) / n for col in sims])
    _headline(result, s)
    result.chase = chase_list(kept, outstanding, contacts, behaviours, result, s, as_of, sentiment, chase_log)
    result.overdue_total = sum(c.amount for c in result.chase)
    return result


def unpaid_by(result: Result, w: Week, case: str = "base") -> List[Tuple[str, str, float, date]]:
    """Invoices (sent or scheduled) due by the end of this week whose money is still expected after it."""
    out = []
    for f in result.flows[case]:
        if f.amount > 0 and f.kind in ("invoice", "scheduled") and f.due and f.due <= w.end and f.day > w.end:
            what = f.invoice.number if f.invoice else f.label.split(": ", 1)[-1]
            out.append((f.client, what, f.amount, f.due))
    if case == "conservative":
        out += [(inv.client, inv.number, amt, inv.due) for inv, amt, _ in result.uncollected if inv.due]
    return sorted(out, key=lambda x: -x[2])


def _headline(r: Result, s) -> None:
    sym = s.symbol
    base, cons = r.danger["base"], r.danger["conservative"]
    # More likely than not below the buffer (P50) wins; otherwise the week with the highest chance of it (P10 below).
    if base:
        week = base[0]
    elif cons:
        week = max(cons, key=lambda w: (r.p_below_buffer[w.index - 1] if r.p_below_buffer else 0, -w.index))
    else:
        week = None
    case = "base" if base else "conservative"
    if not week:
        low = min(r.weeks, key=lambda w: w.closing["conservative"])
        r.headline = (f"Cash stays above {sym}{r.buffer:,.0f} ({r.buffer_note}) for all {len(r.weeks)} weeks in at least 9 futures out of 10. "
                      f"The lowest point (P10) is {sym}{low.closing['conservative']:,.0f} in week {low.index}.")
        return
    broke = next((w for w in r.weeks if w.closing[case] < 0), None)
    if broke:
        week = broke
    r.headline_week = week
    r.unpaid_at_danger = unpaid_by(r, week, case)
    unpaid = sum(x[2] for x in r.unpaid_at_danger)
    payroll = [f for f in week.outflows if f.kind == "payroll"]
    i = week.index - 1
    if broke:
        chance = r.p_negative[i] if r.p_negative else None
        what = "cash runs out"
    else:
        chance = r.p_below_buffer[i] if r.p_below_buffer else None
        what = f"cash falls below {sym}{r.buffer:,.0f} ({r.buffer_note})"
    odds = f"a {chance * 100:.0f}% chance {what}" if chance is not None else what
    tail = (", with payroll due" if payroll else "") + (f" and {sym}{unpaid:,.0f} of invoices still unpaid" if unpaid else "")
    if payroll and not unpaid:
        tail = ", with payroll due"
    elif unpaid and not payroll:
        tail = f", while {sym}{unpaid:,.0f} of invoices are still unpaid"
    r.headline = f"Week {week.index}: {odds}{tail}."


# --------------------------------------------------------------------------- the chase list

TONES = ("friendly", "firm", "final")


def chase_list(invoices: List[Invoice], outstanding: Dict[int, float], contacts: Dict[str, Contact], behaviours: Dict[str, Behaviour],
               r: Result, s, as_of: date, sentiment: Dict[str, Tuple[str, str]], chase_log: Dict[str, List[Tuple[date, str]]]) -> List[ChaseItem]:
    sym = s.symbol
    overdue = []
    for inv in invoices:
        due = due_date(inv, contacts, s.payment_terms_days)
        if inv.is_open and due and due < as_of:
            overdue.append((inv, due, outstanding[id(inv)]))
    if not overdue:
        return []
    total = sum(a for _, _, a in overdue)
    week = r.headline_week
    case = "base" if r.danger["base"] else "conservative"
    gap = max(0.0, r.buffer - week.closing[case]) if week else 0.0

    items: List[ChaseItem] = []
    for inv, due, amt in overdue:
        b = behaviour_for(inv.client, behaviours)
        days = (as_of - due).days
        reasons = [f"{sym}{amt:,.0f} due {due:%b} {due.day}, now {days} days overdue."]
        if b.assumed:
            reasons.append(f"No payment history for {inv.client}; other clients pay {b.avg_late:.0f} days late on average.")
        else:
            beyond = days - b.avg_late
            usual = "on time" if abs(b.avg_late) < 1 else f"{abs(b.avg_late):.0f} days {'late' if b.avg_late > 0 else 'early'}"
            reasons.append(f"{inv.client} usually pays {usual} ({b.paid_count} paid invoice{'s' if b.paid_count != 1 else ''})"
                           + (f"; this one is {beyond:.0f} days past their normal." if beyond > 3 else "."))
        # Cash impact.
        base_when = next((f.day for f in r.flows["base"] if f.invoice is inv), None)
        if week and (base_when is None or base_when > week.start - timedelta(days=1)) and gap:
            share = min(1.0, amt / gap)
            impact = "High" if share >= 0.25 else "Medium" if share >= 0.08 else "Low"
            impact_text = f"Collecting it before week {week.index} covers {share * 100:.0f}% of the shortfall."
        else:
            share = amt / total
            impact = "High" if share >= 0.25 else "Medium" if share >= 0.10 else "Low"
            impact_text = f"{share * 100:.0f}% of everything overdue."
        if days > s.uncollected_after_days:
            impact_text += f" Over {s.uncollected_after_days} days overdue: the forecast treats it as unlikely to come in on its own."
        # Relationship risk.
        points, risk_reasons = 0.0, []
        if b.share >= 0.15:
            points += 2
            risk_reasons.append(f"One of your biggest clients: {b.share * 100:.0f}% of invoiced revenue in the last {s.history_months} months.")
        elif b.share >= 0.08:
            points += 1
            risk_reasons.append(f"{b.share * 100:.0f}% of invoiced revenue in the last {s.history_months} months.")
        if b.trend is not None and b.trend >= 7:
            points += 1
            recent = [l for _, l in b.lateness][-3:]
            risk_reasons.append(f"Paying later and later: the last {len(recent)} invoices were paid {', '.join(str(x) for x in recent)} days late.")
        senti = _sentiment_for(inv.client, sentiment)
        if senti:
            status, score = senti
            if status.lower() == "red":
                points += 2
            elif status.lower() == "amber":
                points += 1
            if status.lower() in ("red", "amber"):
                risk_reasons.append(f"Client health: {status}" + (f" ({score}/100)" if score else "") + ". Chasing hard could tip an unhappy client.")
        previous = sorted(chase_log.get(inv.number, []))
        sent = max(len(previous), inv.reminders_sent)
        if sent >= 2:
            points += 1
            risk_reasons.append(f"Already chased {sent} times without payment.")
        risk = "High" if points >= 3 else "Medium" if points >= 1.5 else "Low"
        # Tone: by how late it is, at least one step up from the last reminder, softened for a high-risk relationship.
        tone_i = 0 if days <= 14 else 1 if days <= 45 else 2
        if previous:
            last = previous[-1][1]
            if last in TONES:
                tone_i = max(tone_i, min(2, TONES.index(last) + 1))
        elif inv.reminders_sent:
            tone_i = max(tone_i, min(2, inv.reminders_sent))
        if risk == "High":
            tone_i = min(tone_i, 1)
            approach = "Call before you send anything: the relationship matters as much as the money. Then follow up in writing."
        elif tone_i == 2:
            approach = "Send the final reminder, then call two days later if there's no reply."
        elif days > 30:
            approach = "Send the reminder and ask for a payment date, not just payment."
        else:
            approach = "Send the reminder."
        c = contacts.get(client_key(inv.client))
        items.append(ChaseItem(invoice=inv, amount=amt, days_overdue=days, impact=impact, impact_text=impact_text, risk=risk,
                               reasons=reasons, risk_reasons=risk_reasons, tone=TONES[tone_i], approach=approach,
                               contact_name=(c.name if c and c.name else inv.contact), email=(c.email if c and c.email else inv.email),
                               previous=previous))
    order = {"High": 0, "Medium": 1, "Low": 2}
    items.sort(key=lambda x: (order[x.impact], -x.amount, -x.days_overdue))
    return items


def _sentiment_for(client: str, sentiment: Dict[str, Tuple[str, str]]) -> Optional[Tuple[str, str]]:
    key = client_key(client)
    for k, v in sentiment.items():
        kk = client_key(k)
        if kk and (kk == key or kk in key or key in kk):
            return v
    return None


def money_in_text(text: str, symbol: str) -> List[float]:
    """Money amounts mentioned in a piece of text, like $84,000 or $84k."""
    out = []
    for m in re.finditer(re.escape(symbol) + r"\s?(\d[\d,]*(?:\.\d+)?)\s*([kKmM]?)\b", text or ""):
        n = float(m.group(1).replace(",", ""))
        n *= {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)
        out.append(n)
    return out
