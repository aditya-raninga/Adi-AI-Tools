"""Runway: the application. Loads the books, runs the seeded cash simulation, scenarios and the chase list,
and answers the web API.

The forecast engine (forecast.py) is the tested late-payment simulation from the earlier cash runway tool: each client's
own payment history decides when its invoices land, across 2,000 seeded futures. On top of it, this app adds
scenarios (hires, cost cuts, slower or faster payers, losing a client, the pipeline) and a resourcing check
("how much new monthly payroll can we carry and keep the P10 above the buffer?"), all computed in code.
"""
from __future__ import annotations

import copy
import csv
import io
import json
import math
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, forecast
from .claude_engine import GuardLog
from .config import (APP_NAME, DEMO_DIR, MY_DATA, TOOL_DIR, Settings, demo_settings, load_settings, output_dir, server_port)
from .models import Deal, Expense, Invoice, Notes, Scheduled
from .sources import accounting, services
from .sources.csvfiles import (add_months, client_key, load_chase_log, load_contacts, load_expenses, load_invoice_csvs, load_payroll,
                               load_pipeline, load_schedule, load_sentiment, set_date_order)

MAX_REMINDERS = 8
CHASE_STATES = ("open", "sent", "promised", "paid")
CREDENTIALS = ("xero", "quickbooks", "freshbooks")


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def dedupe(invoices: List[Invoice]) -> List[Invoice]:
    seen, out = set(), []
    for inv in invoices:
        key = (client_key(inv.client), inv.number.strip().lower())
        if key not in seen:
            seen.add(key)
            out.append(inv)
    return out


class Inputs:
    def __init__(self):
        self.invoices: List[Invoice] = []
        self.expenses: List[Expense] = []
        self.schedule: List[Scheduled] = []
        self.deals: List[Deal] = []
        self.contacts: Dict = {}
        self.sentiment: Dict = {}
        self.chase_log: Dict = {}
        self.cash: Optional[float] = None
        self.cash_source = ""


class Runway:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo = demo
        sp = settings_path or TOOL_DIR / "settings.ini"
        self.s: Settings = demo_settings() if demo else load_settings(sp)
        self.port = server_port(sp)
        self.env = {} if demo else (env or {})
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.writer: Optional[ai.Writer] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not demo and not no_ai and (client is not None or (key and anthropic_installed())):
            self.writer = ai.Writer(key or "test", self.s.model, cache_dir=self.out_dir / "cache", client=client)
        sp_saved = DEMO_DIR / "saved_claude.json"
        self.saved = json.loads(sp_saved.read_text(encoding="utf-8")) if (demo and sp_saved.is_file()) else None
        self.lock = threading.RLock()
        self.inputs: Optional[Inputs] = None
        self.base: Optional[forecast.Result] = None
        self.result: Optional[dict] = None
        self.notes: List[str] = []
        self.flags: List[dict] = []
        self.busy = False
        self.state = self._load_state()

    # ------------------------------------------------------------------------------------------- basics

    def ai_mode(self) -> str:
        if self.writer is not None:
            return "live"
        return "saved" if self.saved and not self.no_ai else "off"

    def as_of(self) -> date:
        return self.s.as_of or date.today()

    def _state_path(self) -> Path:
        return self.out_dir / ("state_demo.json" if self.demo else "state.json")

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"chase": {}, "scenario": {}}

    def _save_state(self) -> None:
        target = self._state_path()
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(json.dumps(self.state, indent=1, allow_nan=False).encode("utf-8"))
        tmp.replace(target)

    # ------------------------------------------------------------------------------------------- loading

    def load(self, notes: Notes) -> Inputs:
        s, as_of = self.s, self.as_of()
        set_date_order(s.date_order)
        since = add_months(as_of, -s.history_months - 2)
        x = Inputs()
        if self.demo:
            data = json.loads((DEMO_DIR / "xero.json").read_text(encoding="utf-8"))
            x.invoices += accounting.xero_invoices_from_json(data["Invoices"])
            x.expenses += accounting.xero_bills_from_json(data["Invoices"])
            x.cash, x.cash_source = accounting.xero_balance_from_report(data["BankSummary"]), "Xero bank summary"
            x.invoices += services.stripe_invoices_from_json(json.loads((DEMO_DIR / "stripe.json").read_text(encoding="utf-8"))["data"])
            x.deals += services.hubspot_deals_from_json(json.loads((DEMO_DIR / "hubspot.json").read_text(encoding="utf-8"))["results"])
        else:
            if s.accounting in CREDENTIALS:
                inv, bills, balance = accounting.load_accounting(s, self.env, TOOL_DIR, as_of, since, False, notes)
                x.invoices += inv
                x.expenses += bills
                if balance is not None:
                    x.cash, x.cash_source = balance, s.accounting.title()
            if s.stripe:
                x.invoices += services.load_stripe(self.env.get("STRIPE_API_KEY"), since, notes)
            if s.crm == "hubspot":
                x.deals += services.load_hubspot(self.env.get("HUBSPOT_TOKEN"), notes)
            elif s.crm == "pipedrive":
                x.deals += services.load_pipedrive(self.env.get("PIPEDRIVE_API_TOKEN"), notes)
        x.invoices += load_invoice_csvs(s.invoices_folder, notes)
        payroll = load_payroll(s.payroll_folder, as_of, notes)
        costs = load_expenses(s.expenses_file, notes)
        if payroll and any(e.category == "payroll" for e in costs):
            notes.add("Payroll was found both in your payroll export and in your costs file. The export was used.")
            costs = [e for e in costs if e.category != "payroll"]
        x.expenses += payroll + costs
        x.deals += load_pipeline(s.pipeline_file, notes)
        x.invoices = dedupe(x.invoices)
        for inv in x.invoices:  # the world as it was on the as-of date
            if inv.paid_on and inv.paid_on > as_of:
                inv.paid_on, inv.outstanding = None, inv.amount
        x.invoices = [i for i in x.invoices if not i.issued or i.issued <= as_of]
        x.schedule = load_schedule(s.schedule_file, notes)
        x.contacts = load_contacts(s.clients_file or MY_DATA / "clients.csv", notes)
        x.chase_log = load_chase_log(DEMO_DIR / "chase_log.csv" if self.demo else MY_DATA / "chase_log.csv")
        sent = s.sentiment_file
        if sent.lower() not in ("auto", "none"):
            p = Path(sent).expanduser()
            x.sentiment = load_sentiment(p if p.is_absolute() else TOOL_DIR / p, notes)
        if x.cash is None:
            x.cash, x.cash_source = s.cash_in_bank, "settings.ini"
        if not x.invoices:
            notes.add("No invoices were found. Connect your accounting tool or add CSV exports (see HOW_TO_USE.md).")
        if not x.expenses:
            notes.add("No costs were found. Add expenses.csv and a payroll export so the forecast is not too rosy.")
        return x

    # ------------------------------------------------------------------------------------------- analysis

    def analyse(self) -> dict:
        with self.lock:
            self.busy = True
            try:
                return self._analyse()
            finally:
                self.busy = False

    def _analyse(self) -> dict:
        notes = Notes()
        x = self.inputs = self.load(notes)
        if x.cash is None:
            self.base = None
            self.notes = notes.items + ["The forecast needs today's cash balance: set cash_in_bank under [money] in settings.ini, or connect Xero or QuickBooks."]
            self.result = self._empty()
            return self.result
        r = self.base = forecast.build(x.invoices, x.expenses, x.schedule, x.deals, x.contacts, x.cash, self.s, self.as_of(), notes,
                                       x.sentiment, x.chase_log)
        guard = GuardLog()
        errors: List[str] = []
        try:
            ai.write_all(r, self.s, self.writer, self.saved if self.ai_mode() == "saved" else None, self.as_of(), MAX_REMINDERS, errors, guard=guard)
        except Exception as exc:
            errors.append(f"Claude could not write the summary or reminders ({type(exc).__name__}); templates are shown.")
            ai.write_all(r, self.s, None, None, self.as_of(), MAX_REMINDERS, [], guard=None)
        for inv in x.invoices:  # client-written text is scanned in every mode, not only when Claude reads it
            for field_ in (inv.memo, inv.contact):
                if field_:
                    guard.scan(f"invoice {inv.number} ({inv.client})", field_)
        seen = set()
        self.flags = [{"where": w, "phrase": p} for w, p in guard.injection_flags if not ((w, p) in seen or seen.add((w, p)))]
        self.notes = notes.items + errors
        if self.flags:
            self.notes.append(f"{len(self.flags)} instruction-like phrase(s) in invoice text were treated as data, not instructions.")
        self.result = self.compose()
        return self.result

    def _empty(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai_mode": self.ai_mode(), "as_of": self.as_of().isoformat(), "ready": False,
                "notes": self.notes, "symbol": self.s.symbol, "currency": self.s.currency, "weeks": [], "chase": [], "injection_flags": [],
                "claude_usage": None}

    @staticmethod
    def series(r: forecast.Result) -> List[dict]:
        return [{"index": w.index, "start": w.start.isoformat(), "end": w.end.isoformat(),
                 "p10": round(w.closing["conservative"]), "p50": round(w.closing["base"]), "p90": round(w.closing["best"]),
                 "money_out": round(w.money_out), "money_in_p50": round(w.money_in["base"]),
                 "p_below_buffer": round(r.p_below_buffer[i], 3), "p_negative": round(r.p_negative[i], 3),
                 "outflows": [{"label": f.label, "amount": round(-f.amount), "kind": f.kind} for f in w.outflows[:8]],
                 "inflows": [{"label": f.label, "amount": round(f.amount), "kind": f.kind} for f in w.inflows["base"][:8]]}
                for i, w in enumerate(r.weeks)]

    @staticmethod
    def headline(r: forecast.Result) -> dict:
        low = min(r.weeks, key=lambda w: w.closing["base"])
        first = next((w for w in r.weeks if w.closing["base"] < r.buffer), None)
        first10 = next((w for w in r.weeks if w.closing["conservative"] < r.buffer), None)
        return {"text": r.headline, "lowest_week": low.index, "lowest_p50": round(low.closing["base"]),
                "first_below_buffer_p50": first.index if first else None, "first_below_buffer_p10": first10.index if first10 else None,
                "max_p_below_buffer": round(max(r.p_below_buffer), 3) if r.p_below_buffer else 0.0,
                "end_p10": round(r.weeks[-1].closing["conservative"]), "end_p50": round(r.weeks[-1].closing["base"]),
                "end_p90": round(r.weeks[-1].closing["best"])}

    def compose(self) -> dict:
        r = self.base
        s = self.s
        chase = []
        for c in r.chase:
            st = self.state.get("chase", {}).get(c.invoice.number, {})
            chase.append({"invoice": c.invoice.number, "client": c.invoice.client, "amount": round(c.amount, 2), "days_overdue": c.days_overdue,
                          "due": c.invoice.due.isoformat() if c.invoice.due else "", "impact": c.impact, "impact_text": c.impact_text,
                          "risk": c.risk, "reasons": c.reasons, "risk_reasons": c.risk_reasons, "tone": c.tone, "approach": c.approach,
                          "contact": c.contact_name, "email": c.email, "previous": [[d.isoformat(), t] for d, t in c.previous],
                          "note": c.note, "drafts": c.drafts, "template": c.drafts_template, "state": st.get("state", "open"),
                          "state_date": st.get("date", "")})
        clients = []
        for name, b in sorted(r.behaviours.items(), key=lambda kv: -kv[1].revenue):
            if not b.client:
                continue
            clients.append({"client": b.client, "paid_invoices": b.paid_count, "avg_days_late": round(b.avg_late, 1),
                            "worst_days_late": round(b.worst_late, 1), "trend": None if b.trend is None else round(b.trend, 1),
                            "revenue": round(b.revenue), "share": round(b.share, 3), "assumed": b.assumed,
                            "history": [[inv.number, late] for inv, late in b.lateness[-12:]],
                            "sentiment": (r.sentiment.get(client_key(b.client)) or ("", ""))[0] if r.sentiment else ""})
        costs: Dict[str, float] = {}
        for e in self.inputs.expenses:
            costs[e.category] = costs.get(e.category, 0.0) + e.amount * forecast.PER_MONTH.get(e.frequency, 0)
        scen = self.state.get("scenario") or {}
        res = {
            "app": APP_NAME, "agency": s.your_company or "Your business", "you": s.your_name, "demo": self.demo, "ai_mode": self.ai_mode(),
            "ready": True, "as_of": r.as_of.isoformat(), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "symbol": s.symbol, "currency": s.currency, "cash": round(r.cash), "cash_source": self.inputs.cash_source,
            "buffer": round(r.buffer), "buffer_note": r.buffer_note, "simulations": r.simulations,
            "weeks": self.series(r), "headline": self.headline(r), "summary": r.summary,
            "overdue_total": round(r.overdue_total), "uncollected": [{"client": i.client, "invoice": i.number, "amount": round(a), "days": d}
                                                                     for i, a, d in r.uncollected],
            "unpaid_at_danger": [{"client": c, "invoice": n, "amount": round(a), "due": d.isoformat()} for c, n, a, d in r.unpaid_at_danger],
            "chase": chase, "clients": clients, "fixed_monthly": round(r.fixed_monthly),
            "costs_by_category": {k: round(v) for k, v in sorted(costs.items(), key=lambda kv: -kv[1])},
            "scenario_defaults": {"clients": sorted({x.client for x in self.inputs.schedule}), "deals": len(self.inputs.deals)},
            "saved_scenario": scen,
            "notes": self.notes, "injection_flags": self.flags,
            "claude_usage": self.writer.engine.telemetry.summary() if self.writer else None,
        }
        self._write_latest(res)
        return res

    def _write_latest(self, res: dict) -> None:
        slim = {k: res[k] for k in ("app", "generated_at", "as_of", "demo", "ai_mode", "symbol", "cash", "buffer", "headline", "summary",
                                    "overdue_total", "notes", "claude_usage", "injection_flags")}
        slim["weeks"] = [{k: w[k] for k in ("index", "start", "end", "p10", "p50", "p90", "p_below_buffer")} for w in res["weeks"]]
        slim["chase"] = [{k: c[k] for k in ("invoice", "client", "amount", "days_overdue", "impact", "risk", "tone", "approach", "state")}
                         for c in res["chase"]]
        slim["clients"] = [{k: c[k] for k in ("client", "avg_days_late", "worst_days_late", "trend", "share")} for c in res["clients"]]
        (self.out_dir / "latest.json").write_bytes(json.dumps(slim, indent=1, ensure_ascii=False).encode("utf-8"))

    def ensure(self) -> dict:
        if self.result is None:
            self.analyse()
        return self.result  # type: ignore[return-value]

    # ------------------------------------------------------------------------------------------- scenarios

    def scenario(self, sc: dict) -> dict:
        """Re-runs the same seeded simulation with changed inputs. Returns the scenario series next to the base."""
        for name in ("pay_delay_days", "cost_cut_pct", "lose_from_week", "pipeline_factor", "cash_injection"):
            if not math.isfinite(float(sc.get(name, 0) or 0)):
                raise ValueError(name + " must be a finite number")
        hires = sc.get("hires") or []
        if not isinstance(hires, list) or len(hires) > 10:
            raise ValueError("hires must be a list of at most 10 hires")
        for hire in hires:
            if not isinstance(hire, dict):
                raise ValueError("each hire must be an object")
            for name in ("monthly_cost", "start_week"):
                if not math.isfinite(float(hire.get(name, 0) or 0)):
                    raise ValueError(name + " must be a finite number")
        self.ensure()
        if self.base is None:
            raise ValueError("no forecast yet: the cash balance is missing")
        x = self.inputs
        as_of = self.as_of()
        invoices = copy.deepcopy(x.invoices)
        expenses = copy.deepcopy(x.expenses)
        schedule = copy.deepcopy(x.schedule)
        deals = copy.deepcopy(x.deals)
        week1 = forecast.first_monday_after(as_of)
        shift = int(max(-30, min(60, float(sc.get("pay_delay_days", 0) or 0))))
        if shift:
            for inv in invoices:
                if inv.is_open and inv.due:
                    inv.due = inv.due + timedelta(days=shift)
            for item in schedule:
                c = x.contacts.get(client_key(item.client))
                base_terms = item.terms_days if item.terms_days is not None else (c.terms_days if c and c.terms_days is not None else self.s.payment_terms_days)
                item.terms_days = max(0, base_terms + shift)
        cut = max(0.0, min(0.5, float(sc.get("cost_cut_pct", 0) or 0)))
        if cut:
            for e in expenses:
                if e.frequency != "once" and e.category not in ("payroll", "tax", "loan"):
                    e.amount *= 1 - cut
        lost = str(sc.get("lose_client", "") or "")
        if lost:
            when = week1 + timedelta(days=7 * max(0, int(sc.get("lose_from_week", 1) or 1) - 1))
            schedule = [i for i in schedule if client_key(i.client) != client_key(lost) or i.invoice_date < when]
            for i in schedule:
                if client_key(i.client) == client_key(lost):
                    i.end_date = when - timedelta(days=1)
        factor = max(0.0, min(2.0, float(sc.get("pipeline_factor", 1) or 0)))
        for d in deals:
            d.probability = min(1.0, d.probability * factor)
        hires = sc.get("hires") or []
        for i, hire in enumerate(hires[:10]):
            try:
                cost = max(0.0, float(hire.get("monthly_cost", 0)))
                wk = max(1, min(self.s.weeks, int(hire.get("start_week", 1))))
            except (TypeError, ValueError):
                continue
            if cost:
                expenses.append(Expense(name=f"New hire: {str(hire.get('role') or 'hire')[:40]}", amount=cost / 2, frequency="semimonthly",
                                        next_date=week1 + timedelta(days=7 * (wk - 1) + 4), category="payroll"))
        cash = (x.cash or 0.0) + float(sc.get("cash_injection", 0) or 0)
        notes = Notes()
        fixed = copy.copy(self.s)
        fixed.cash_buffer = self.base.buffer  # scenarios are judged against the same buffer as the base case
        r = forecast.build(invoices, expenses, schedule, deals, x.contacts, cash, fixed, as_of, notes, x.sentiment, x.chase_log)
        if self.s.cash_buffer is None:
            r.headline = r.headline.replace("(your buffer)", f"({self.base.buffer_note})")
        return {"scenario": {k: sc.get(k) for k in ("pay_delay_days", "cost_cut_pct", "lose_client", "lose_from_week", "pipeline_factor", "hires",
                                                    "cash_injection")},
                "weeks": self.series(r), "headline": self.headline(r), "buffer": round(r.buffer),
                "base_weeks": [{k: w[k] for k in ("index", "p10", "p50", "p90", "p_below_buffer")} for w in self.result["weeks"]],
                "base_headline": self.result["headline"]}

    def affordable_hire(self, start_week: int = 1) -> dict:
        """The largest extra monthly payroll (to the nearest 500) that keeps the worst week's chance of ending below the buffer
        at or under the limit: 20%, or the base case's own worst chance if that is already higher."""
        self.ensure()
        if not 1 <= start_week <= self.s.weeks:
            raise ValueError("start_week must be within the forecast")
        if self.base is None:
            raise ValueError("no forecast yet")
        limit = max(0.20, round(max(self.base.p_below_buffer or [0.0]), 3))

        def ok(cost: float) -> bool:
            out = self.scenario({"hires": [{"role": "capacity check", "monthly_cost": cost, "start_week": start_week}]})
            return out["headline"]["max_p_below_buffer"] <= limit

        lo, hi = 0.0, 4000.0
        while ok(hi) and hi < 256000:
            lo, hi = hi, hi * 2
        for _ in range(7):
            mid = (lo + hi) / 2
            if ok(mid):
                lo = mid
            else:
                hi = mid
        monthly = int(lo // 500 * 500)
        return {"start_week": start_week, "monthly": monthly, "limit": limit,
                "note": f"Up to {self.s.symbol}{monthly:,} a month of new payroll from week {start_week} keeps each week's modelled chance of ending "
                        f"below the buffer at or under {limit * 100:.0f}%. This checks the base forecast, without the other scenario changes."}

    # ------------------------------------------------------------------------------------------- chase state and exports

    def set_chase(self, invoice: str, state: str) -> bool:
        res = self.ensure()
        if state not in CHASE_STATES or not any(c["invoice"] == invoice for c in res["chase"]):
            return False
        self.state.setdefault("chase", {})[invoice] = {"state": state, "date": self.as_of().isoformat()}
        self._save_state()
        self.result = self.compose()
        return True

    def export(self, kind: str) -> Optional[str]:
        res = self.ensure()
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        w = csv.writer(buf)
        if kind == "forecast":
            name = "cash_forecast.csv"
            w.writerow(["week", "start", "end", "money_out", "closing_p10", "closing_p50", "closing_p90", "chance_below_buffer"])
            for x in res["weeks"]:
                w.writerow([x["index"], x["start"], x["end"], x["money_out"], x["p10"], x["p50"], x["p90"], x["p_below_buffer"]])
        elif kind == "chase":
            name = "chase_list.csv"
            w.writerow(["invoice", "client", "amount", "days_overdue", "impact", "risk", "tone", "contact", "email", "state"])
            for c in res["chase"]:
                w.writerow([c["invoice"], c["client"], c["amount"], c["days_overdue"], c["impact"], c["risk"], c["tone"], c["contact"], c["email"], c["state"]])
        else:
            return None
        (folder / name).write_bytes(buf.getvalue().encode("utf-8"))
        return f"/exports/{name}"

    # ------------------------------------------------------------------------------------------- web API

    def status(self) -> dict:
        s = self.s
        return {"app": APP_NAME, "demo": self.demo, "ai_mode": self.ai_mode(), "busy": self.busy, "ready": self.result is not None,
                "connectors": {"accounting": s.accounting, "stripe": bool(s.stripe), "crm": s.crm,
                               "accounting_connected": (TOOL_DIR / "accounting_token.json").is_file() or self.demo},
                "templates": sorted(f.name for f in (TOOL_DIR / "templates").glob("*") if f.is_file())}

    def api(self, method: str, parts: List[str], query: dict, body: dict):
        with self.lock:
            return self._api(method, parts, query, body)

    def _api(self, method: str, parts: List[str], query: dict, body: dict):
        head = parts[0] if parts else ""
        if (method, head) == ("GET", "status"):
            return 200, self.status()
        if (method, head) == ("GET", "forecast"):
            return 200, self.ensure()
        if (method, head) == ("POST", "scenario"):
            try:
                out = self.scenario(body)
            except (TypeError, ValueError) as exc:
                return 400, {"error": str(exc)}
            if body.get("save") is True:
                self.state["scenario"] = out["scenario"]
                self._save_state()
            return 200, out
        if (method, head) == ("POST", "affordable"):
            try:
                return 200, self.affordable_hire(int(body.get("start_week", 1) or 1))
            except (TypeError, ValueError) as exc:
                return 400, {"error": str(exc)}
        if (method, head) == ("POST", "chase") and len(parts) == 2:
            st = body.get("state")
            if st not in CHASE_STATES:
                return 400, {"error": f"state must be one of {', '.join(CHASE_STATES)}"}
            return (200, {"ok": True}) if self.set_chase(parts[1], st) else (404, {"error": "unknown invoice"})
        if (method, head) == ("POST", "refresh"):
            self.analyse()
            return 200, {"ok": True}
        if (method, head) == ("POST", "export") and len(parts) == 2:
            url = self.export(parts[1])
            return (200, {"ok": True, "url": url}) if url else (400, {"error": "unknown export"})
        return 404, {"error": "unknown API endpoint"}
