"""The Forecast Truth engine shared by the web app and the MCP server."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, KEY, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .connectors import crm
from .env import load_env, save_secrets
from .models import CATEGORY_LABELS, Dataset, from_csv_folder, read_csv_text
from .truth import View, changes, deal_facts, portfolio_facts, quarter_bounds, roll_up, views_on

SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
SF_TOKEN = "salesforce_token.json"


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class ForecastTruth:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, batch: bool = False,
                 env: Optional[Dict[str, str]] = None, claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.no_ai = no_ai
        self.batch = batch
        self.claude_client = claude_client
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = dict(env) if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop(KEY, None)
        self.s: Settings = demo_settings() if demo else load_settings(Path(settings_path) if settings_path else TOOL_DIR / "settings.ini")
        self.lock = threading.Lock()
        self.ds = Dataset()
        self.views: Dict[str, View] = {}
        self.forecast: dict = {}
        self.trend: List[dict] = []
        self.reads: Dict[str, dict] = {}
        self.by_claude: Dict[str, bool] = {}
        self.notes_ai: dict = {}
        self.notes_by_claude = False
        self.guard = GuardLog()
        self.engine: Optional[Engine] = None
        self.usage: Optional[dict] = None
        self.notes: List[str] = []
        self.ai_note = ""
        self.analysing = False
        self.ready = False
        self.sf_status = ""

    # ------------------------------------------------------------------ basics

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def today(self) -> date:
        return self.now().date()

    def period(self) -> Tuple[date, date, str]:
        if self.s.period_start and self.s.period_end:
            a, b = self.s.period_start, self.s.period_end
            return a, b, f"{a:%b} {a.day} to {b:%b} {b.day}, {b.year}"
        return quarter_bounds(self.today())

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.demo:
            return "saved"
        if self.claude_client is not None or (self.env.get(KEY) and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache", client=self.claude_client)
        return self.engine

    def saved(self) -> dict:
        try:
            return json.loads(SAVED_CLAUDE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def facts_for(self, v: View) -> str:
        a, b, _ = self.period()
        return deal_facts(v, a, b, self.today())

    def portfolio_text(self) -> str:
        return portfolio_facts(self.forecast, list(self.views.values()), self.s.target, self.period()[2])

    # ------------------------------------------------------------------ load and analyse

    def load(self) -> Dataset:
        notes: List[str] = []
        if self.demo:
            deals, acts = crm.load_hubspot_saved(DEMO_DIR / "hubspot")
            ds = Dataset(deals=deals, activities=acts)
        else:
            ds = from_csv_folder(self.s.data_folder)
            notes += ds.notes
            if self.env.get("HUBSPOT_TOKEN"):
                deals, acts = crm.load_hubspot(self.env["HUBSPOT_TOKEN"], notes, [])
                ds.deals += deals
                ds.activities += acts
            if (TOOL_DIR / SF_TOKEN).is_file():
                ds.deals += crm.load_salesforce(self.env, TOOL_DIR / SF_TOKEN, notes)
        ds.notes = notes
        return ds

    def refresh(self) -> None:
        with self.lock:
            self.analysing = True
            try:
                self._refresh()
            finally:
                self.analysing = False

    def refresh_async(self) -> bool:
        if self.analysing:
            return False
        threading.Thread(target=self.refresh, daemon=True).start()
        return True

    def _refresh(self) -> None:
        self.ds = self.load()
        self.notes = list(self.ds.notes)
        self.guard, self.engine = GuardLog(), None
        start, end, label = self.period()
        today = self.today()
        views = views_on(self.ds, today, self.s.stall_days)
        self.views = {v.deal.id: v for v in views}
        self.forecast = roll_up(views, start, end, self.s.simulations)
        self.trend = []
        for i in range(7, -1, -1):
            day = today - timedelta(days=7 * i)
            r = roll_up(views_on(self.ds, day, self.s.stall_days), start, end, self.s.simulations) if i else self.forecast
            self.trend.append({"day": day.isoformat(), "label": f"{day:%b} {day.day}", "commit": r["commit_call"], "best_case": r["best_case_call"],
                               "p10": r["p10"], "p50": r["p50"], "p90": r["p90"], "won": r["won"]})
        jobs = [v for v in views if v.status == "open" and (v.stalled or (v.close_date and start <= v.close_date <= end))]
        mode = self.ai_mode()
        answers: Dict[str, object] = {}
        notes_raw = None
        if mode == "live" and jobs:
            try:
                answers = ai.run_deals(self._engine(), [(v, self.facts_for(v)) for v in jobs], self.ds, self.guard, self.s.user_name, self.batch)
                notes_raw = ai.run_notes(self._engine(), self.ds, self.portfolio_text())
            except Exception as exc:
                self.notes.append(f"Claude could not be reached ({type(exc).__name__}). Showing the rule-based reads.")
            self.ai_note = "Live: Claude wrote the deal reads, call notes and revive drafts; code computed every number."
        elif mode == "saved":
            sv = self.saved()
            answers, notes_raw = dict(sv.get("deals", {})), sv.get("call_notes")
            for v in jobs:
                for a in self.ds.activities_of(v.deal.id):
                    self.guard.scan(f"{v.deal.name} {a.id}", a.text)
            self.ai_note = "Demo: a saved example of Claude's reads and drafts, checked by the same validators as live answers."
        else:
            self.ai_note = "Claude is off: deal reads and drafts are rule-based. Add an API key to .env for Claude's reading of each deal."
        self.reads, self.by_claude = {}, {}
        for v in jobs:
            raw = answers.get(v.deal.id)
            if isinstance(raw, dict) and not ai.deal_problems(raw, v, self.ds, self.facts_for(v)):
                self.reads[v.deal.id], self.by_claude[v.deal.id] = raw, True
            else:
                if raw is not None and mode != "off":
                    self.notes.append(f"{v.deal.name}: Claude's read failed the checks, so the rule-based read is shown.")
                self.reads[v.deal.id], self.by_claude[v.deal.id] = ai.fallback_deal(v, self.ds, self.s.user_name), False
        if isinstance(notes_raw, dict) and not ai.notes_problems(notes_raw, self.ds, self.portfolio_text()):
            self.notes_ai, self.notes_by_claude = notes_raw, True
        else:
            self.notes_ai, self.notes_by_claude = ai.fallback_notes(self.forecast, views, self.s.target), False
        self.usage = self.engine.telemetry.summary() if self.engine else None
        self.ready = True
        self.write_latest()

    # ------------------------------------------------------------------ payloads

    def status(self) -> dict:
        return {"tool": "Forecast Truth", "demo": self.demo, "ai": self.ai_mode(), "ai_note": self.ai_note, "analysing": self.analysing, "ready": self.ready,
                "as_of": f"{self.today():%b} {self.today().day}, {self.today().year}", "period": self.period()[2], "notes": self.notes,
                "has_data": bool(self.ds.deals), "usage": self.usage, "injection_flags": len(self.guard.injection_flags), "sf_status": self.sf_status,
                "connections": [
                    {"id": "hubspot", "name": "HubSpot (read-only private app)", "connected": self.demo or bool(self.env.get("HUBSPOT_TOKEN")),
                     "detail": "Demo: saved HubSpot API responses." if self.demo else ("Token saved in .env." if self.env.get("HUBSPOT_TOKEN") else "Not connected.")},
                    {"id": "salesforce", "name": "Salesforce (read-only, browser sign-in)", "connected": not self.demo and (TOOL_DIR / SF_TOKEN).is_file(),
                     "detail": "Signed in." if not self.demo and (TOOL_DIR / SF_TOKEN).is_file() else "Not connected."},
                    {"id": "files", "name": "CSV import", "connected": any(d.source == "CSV" for d in self.ds.deals), "detail": f"{len(self.ds.deals)} deals loaded."}],
                "templates": sorted(p.name for p in (TOOL_DIR / "templates").glob("*.csv"))}

    def _row(self, v: View) -> dict:
        d = v.deal
        return {"id": d.id, "name": d.name, "company": d.company, "owner": d.owner, "stage": v.stage, "amount": d.amount, "status": v.status,
                "close_date": v.close_date.isoformat() if v.close_date else "", "category": v.category, "category_label": CATEGORY_LABELS.get(v.category, ""),
                "claimed": v.claimed, "real": v.real, "gap": v.gap, "slips": v.slips, "stalled": v.stalled, "buyer_people": v.buyer_people,
                "last_buyer": v.last_buyer.isoformat() if v.last_buyer else "", "days_quiet": (self.now() - v.last_buyer).days if v.last_buyer else None,
                "signals": [{"key": x.key, "label": x.label, "detail": x.detail} for x in v.signals], "url": d.url,
                "in_period": bool(v.close_date and self.period()[0] <= v.close_date <= self.period()[1]),
                "by_claude": self.by_claude.get(d.id, False), "read": (self.reads.get(d.id) or {}).get("read", "")}

    def deals(self) -> List[dict]:
        rows = [self._row(v) for v in self.views.values() if v.status == "open"]
        return sorted(rows, key=lambda r: (not r["in_period"], ["commit", "best_case", "pipeline", "omitted"].index(r["category"]), -r["amount"]))

    def summary(self) -> dict:
        start, end, label = self.period()
        owners: Dict[str, dict] = {}
        for v in self.views.values():
            if v.status == "open" and v.close_date and start <= v.close_date <= end and v.category != "omitted":
                o = owners.setdefault(v.deal.owner or "Unassigned", {"owner": v.deal.owner or "Unassigned", "commit": 0.0, "best_case": 0.0, "truth": 0.0, "deals": 0, "won": 0.0})
                o["deals"] += 1
                o["truth"] += v.deal.amount * v.real
                if v.category == "commit":
                    o["commit"] += v.deal.amount
                if v.category in ("commit", "best_case"):
                    o["best_case"] += v.deal.amount
            if v.status == "won" and v.deal.closed_on and start <= v.deal.closed_on <= end:
                o = owners.setdefault(v.deal.owner or "Unassigned", {"owner": v.deal.owner or "Unassigned", "commit": 0.0, "best_case": 0.0, "truth": 0.0, "deals": 0, "won": 0.0})
                o["won"] += v.deal.amount
        for o in owners.values():
            o["truth"] = round(o["truth"] + o["won"], 2)
            o["call"] = round(o["commit"] + o["won"], 2)
        stalled = [self._row(v) for v in self.views.values() if v.stalled]
        return {"period": label, "start": start.isoformat(), "end": end.isoformat(), "as_of": self.today().isoformat(), "target": self.s.target,
                "forecast": self.forecast, "trend": self.trend, "owners": sorted(owners.values(), key=lambda o: -o["call"]),
                "changes": changes(self.ds, self.today())[:12], "call_notes": self.notes_ai, "notes_by_claude": self.notes_by_claude,
                "stalled_count": len(stalled), "stalled_amount": sum(r["amount"] for r in stalled),
                "biggest_gaps": sorted((r for r in self.deals() if r["in_period"]), key=lambda r: -r["amount"] * r["gap"])[:5]}

    def deal(self, key: str) -> Optional[dict]:
        d = self.ds.deal(key)
        v = self.views.get(d.id) if d else None
        if v is None:
            return None
        flagged = {w.split(" ")[-1] for w, _ in self.guard.injection_flags if w.startswith(d.name)}
        read = self.reads.get(d.id) or ai.fallback_deal(v, self.ds, self.s.user_name)
        risks = []
        for r in read.get("risks", []):
            a = self.ds.activity(r["activity_id"])
            risks.append(dict(r, who=a.who if a else "", when=f"{a.when:%b} {a.when.day}" if a else ""))
        return {"row": self._row(v), "facts": self.facts_for(v), "base": v.base, "next_step": d.next_step,
                "next_step_date": d.next_step_date.isoformat() if d.next_step_date else "", "contacts": d.contacts,
                "factors": [{"key": x.key, "label": x.label, "mult": x.mult, "detail": x.detail, "evidence": x.evidence} for x in v.factors],
                "close_path": [x.isoformat() for x in v.close_path], "stage_history": [[w.isoformat(), s] for w, s in d.stage_history],
                "activity": [a.api() for a in reversed(self.ds.activities_of(d.id))], "read": read.get("read", ""), "risks": risks,
                "next_action": read.get("next_action", ""), "revive": read.get("revive") or {}, "by_claude": self.by_claude.get(d.id, False),
                "flagged": sorted(flagged), "created": d.created.isoformat() if d.created else "", "source": d.source}

    def stalled(self) -> List[dict]:
        out = []
        for v in self.views.values():
            if v.stalled:
                r = self.reads.get(v.deal.id) or ai.fallback_deal(v, self.ds, self.s.user_name)
                out.append(dict(self._row(v), revive=r.get("revive") or {}, next_action=r.get("next_action", "")))
        return sorted(out, key=lambda r: -r["amount"])

    # ------------------------------------------------------------------ Ask

    def ask(self, question: str) -> dict:
        q = (question or "").strip()[:500]
        if not q:
            return {"answer": "Ask a question about your pipeline.", "deals": [], "mode": "none"}
        mode = self.ai_mode()
        if mode == "live":
            try:
                raw, trace, problems = ai.run_ask(self._engine(), self.ds, self.views, self.facts_for, self.portfolio_text(), q, self.guard)
                if not problems:
                    return {"answer": raw["answer"], "deals": self._deal_refs(raw["deal_ids"]), "mode": "claude", "tool_calls": len(trace)}
                lead = f"Claude's answer failed the checks ({problems[0]}), so here are the matching deals:"
            except Exception as exc:
                lead = f"Claude could not answer ({type(exc).__name__}). Here are the matching deals:"
            return self._search(q, lead)
        if mode == "saved":
            norm = " ".join(re.findall(r"[a-z0-9']+", q.lower()))
            for it in self.saved().get("ask", []):
                if " ".join(re.findall(r"[a-z0-9']+", it["question"].lower())) == norm and not ai.ask_problems(it, self.ds, self.portfolio_text()):
                    return {"answer": it["answer"], "deals": self._deal_refs(it["deal_ids"]), "mode": "claude", "saved": True}
            ex = "; ".join(f'"{x["question"]}"' for x in self.saved().get("ask", [])[:3])
            return self._search(q, f"This demo has saved Claude answers for a few questions (try {ex}). Here are the matching deals:")
        return self._search(q, "Claude is off, so here are the matching deals:")

    def _deal_refs(self, ids: List[str]) -> List[dict]:
        return [self._row(self.views[i]) for i in ids if i in self.views]

    def _search(self, q: str, lead: str) -> dict:
        ids = [h["id"] for h in ai.search(self.ds, q)][:6]
        return {"answer": lead if ids else lead.rstrip(":") + ": nothing matched.", "deals": self._deal_refs(ids), "mode": "search"}

    # ------------------------------------------------------------------ import and connect

    def import_files(self, files: Dict[str, str]) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo's data is read-only. Run python3 run.py (without --demo) to import your own."
        bad = [k for k in files if k not in ("deals.csv", "activities.csv")]
        if bad:
            return False, "Unknown file(s): " + ", ".join(bad) + ". Use deals.csv and activities.csv (see the templates)."
        if not files:
            return False, "Choose deals.csv or activities.csv."
        if "deals.csv" not in files and not (self.s.data_folder / "deals.csv").is_file():
            return False, "deals.csv is required first."
        import csv
        import io
        for name, text in files.items():
            required = {"name", "amount", "stage"} if name == "deals.csv" else {"deal_id", "when", "side", "text"}
            try:
                reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
                columns = reader.fieldnames or []
                if not required <= set(columns) or len(columns) != len(set(columns)):
                    return False, name + " has missing or duplicate columns. See the template."
                rows = list(reader)
                if not rows or any(None in row or any(v is None for v in row.values()) for row in rows):
                    return False, name + " needs complete rows. Existing data was kept."
                if name == "deals.csv":
                    ids = [r.get("id", "").strip() or "D-" + str(i) for i, r in enumerate(rows, 2)]
                    if len(ids) != len(set(ids)) or any(not r["name"].strip() for r in rows):
                        return False, "Deal IDs must be unique and names must not be empty."
                if (self.s.data_folder / name).is_symlink():
                    return False, "Import target must not be a symbolic link."
            except (csv.Error, ValueError, TypeError):
                return False, name + " is not valid CSV. Existing data was kept."
        self.s.data_folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (self.s.data_folder / name).write_bytes(text.encode("utf-8"))
        return True, f"Saved {len(files)} file(s). Refreshing."

    def connect_hubspot(self, token: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "Connections are disabled in demo mode."
        token = (token or "").strip()
        if not re.match(r"^pat-[a-z0-9]{2,4}-[A-Za-z0-9-]{20,}$", token):
            return False, "That does not look like a HubSpot private app token (they start with pat-)."
        try:
            detail = crm.hubspot_test(token)
        except Exception as exc:
            return False, f"HubSpot did not accept the token: {exc}"
        save_secrets(first_run.env_file(TOOL_DIR), {"HUBSPOT_TOKEN": token})
        self.env["HUBSPOT_TOKEN"] = token
        return True, detail + " Saved to .env (readable only by you)."

    def connect_salesforce(self, client_id: str, login_url: str = "") -> Tuple[bool, str]:
        if self.demo:
            return False, "Connections are disabled in demo mode."
        client_id = (client_id or "").strip()
        if not re.match(r"^[A-Za-z0-9._]{20,}$", client_id):
            return False, "Paste the Consumer Key of your Salesforce connected app."
        login = (login_url or "https://login.salesforce.com").strip().rstrip("/")
        if not re.match(r"^https://[A-Za-z0-9.-]+\.(salesforce|force)\.com$", login):
            return False, "The login URL must be https://login.salesforce.com, https://test.salesforce.com or your My Domain."
        save_secrets(first_run.env_file(TOOL_DIR), {"SALESFORCE_CLIENT_ID": client_id, "SALESFORCE_LOGIN_URL": login})
        self.env.update(SALESFORCE_CLIENT_ID=client_id, SALESFORCE_LOGIN_URL=login)

        def done(ok: bool, msg: str) -> None:
            self.sf_status = msg
            if ok:
                self.refresh_async()

        self.sf_status = "Waiting for you to sign in to Salesforce in the browser tab that just opened..."
        crm.salesforce_sign_in(client_id, login, TOOL_DIR / SF_TOKEN, done)
        return True, self.sf_status

    def disconnect(self, which: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "Connections are disabled in demo mode."
        if which == "hubspot":
            save_secrets(first_run.env_file(TOOL_DIR), {"HUBSPOT_TOKEN": ""})
            self.env.pop("HUBSPOT_TOKEN", None)
            return True, "HubSpot disconnected; the token was removed from .env."
        if which == "salesforce":
            p = TOOL_DIR / SF_TOKEN
            if p.is_file():
                p.unlink()
            return True, "Salesforce disconnected; the sign-in token was deleted."
        return False, "unknown connection"

    def write_latest(self) -> Path:
        f = self.forecast
        data = {"tool": "forecast-truth", "generated_at": datetime.now(timezone.utc).isoformat(), "as_of": self.today().isoformat(), "demo": self.demo,
                "ai": self.ai_mode(), "period": self.period()[2], "target": self.s.target,
                "forecast": {k: f.get(k) for k in ("won", "commit_call", "best_case_call", "truth_expected", "p10", "p50", "p90", "pipeline_total")},
                "call_notes": self.notes_ai,
                "deals": [{k: r[k] for k in ("id", "name", "owner", "stage", "amount", "close_date", "category", "claimed", "real", "stalled")} for r in self.deals()],
                "claude_usage": self.usage, "injection_flags": len(self.guard.injection_flags)}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path
