"""Profit Guard: the application. Loads data, runs the numbers and Claude's jobs, and answers the web API."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, calc
from .claude_engine import Engine, GuardLog, Tool, system_blocks
from .config import APP_NAME, DEMO_DIR, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .data import Dataset, load_folder, norm, parse_date, projects_from_csv, people_from_csv, entries_from_csv, invoices_from_csv, messages_from_csv

CO_STATES = ("open", "sent", "approved", "billed", "waived")
IMPORT_KINDS = {"projects": "projects.csv", "people": "people.csv", "time_entries": "time_entries.csv", "invoices": "invoices.csv",
                "messages": "messages.csv"}


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def co_id(pid: str, message_id: str, quote: str) -> str:
    return "CO-" + hashlib.sha1(f"{pid}|{message_id}|{ai.nrm(quote)}".encode("utf-8")).hexdigest()[:5].upper()


class ProfitGuard:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo = demo
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = env or {}
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            self.engine = Engine(key or "test", self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "cache", client=client, max_tokens=8000)
        saved_path = DEMO_DIR / "saved_claude.json"
        self.saved = json.loads(saved_path.read_text(encoding="utf-8")) if (demo and saved_path.is_file()) else {}
        self.lock = threading.RLock()
        self.result: Optional[dict] = None
        self.ds: Optional[Dataset] = None
        self.rates: Optional[calc.Rates] = None
        self.scope: List[dict] = []
        self.busy = False
        self.error = ""
        self.state = self._load_state()

    # ------------------------------------------------------------------------------------------- basics

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.saved and not self.no_ai else "off"

    def as_of(self) -> date:
        return parse_date(self.s.as_of) or date.today()

    def _state_path(self) -> Path:
        return self.out_dir / ("state_demo.json" if self.demo else "state.json")

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"co": {}}

    def _save_state(self) -> None:
        self._state_path().write_bytes(json.dumps(self.state, indent=1).encode("utf-8"))

    def load(self) -> Dataset:
        folder = self.s.data_dir
        ds = load_folder(folder)
        if not self.demo:
            from .connectors import timesheets

            since = self.as_of() - timedelta(days=180)
            extra = []
            if self.s.connectors.get("harvest"):
                extra += timesheets.load_harvest(self.env.get("HARVEST_TOKEN", ""), self.s.harvest_account, since, ds.projects, ds.notes)
            if self.s.connectors.get("clockify"):
                extra += timesheets.load_clockify(self.env.get("CLOCKIFY_API_KEY", ""), self.s.clockify_workspace, since, ds.projects, ds.notes)
            if extra:
                ds.entries = extra  # a live timesheet connection replaces the time_entries.csv file
        return ds

    # ------------------------------------------------------------------------------------------- analysis

    def analyse(self) -> dict:
        with self.lock:
            self.busy = True
            try:
                self.result = self._analyse()
                self.error = ""
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                self.busy = False
            return self.result

    def refresh_async(self) -> None:
        threading.Thread(target=self._safe_analyse, daemon=True).start()

    def _safe_analyse(self) -> None:
        try:
            self.analyse()
        except Exception:
            pass

    def _analyse(self) -> dict:
        ds = self.ds = self.load()
        rates = self.rates = calc.Rates(ds)
        as_of = self.as_of()
        guard = GuardLog()
        mode = self.ai_mode()
        analyst = ai.Analyst(self.engine) if self.engine is not None else None
        notes = list(ds.notes)
        dropped = 0
        spent_note = False

        def budget_ok() -> bool:
            nonlocal spent_note
            if self.engine is None:
                return False
            if self.engine.cost > self.s.max_cost_usd:
                if not spent_note:
                    notes.append(f"Claude stopped at the {self.s.max_cost_usd:.2f} USD cost cap; the rest used the rule-based version.")
                    spent_note = True
                return False
            return True

        # 1. scope read
        scope: List[dict] = []
        for p in ds.projects:
            if not any(m.project == p.id for m in ds.messages):
                continue
            items: List[dict] = []
            if analyst is not None and budget_ok():
                try:
                    items, d = ai.clean_scope(analyst.scope(p.id, ds, rates.roles, guard), p.id, ds, rates.roles)
                    dropped += d
                except Exception as exc:
                    notes.append(f"Claude could not read the scope for {p.name} ({type(exc).__name__}); used the rule-based read.")
                    items = ai.scope_without_ai(p.id, ds, rates.roles)
            else:
                for m in ds.messages:
                    if m.project == p.id:
                        guard.scan(f"{p.name}: message {m.id} from {m.sender}", m.text)
                raw = (self.saved.get("scope") or {}).get(p.id) if mode == "saved" else None
                if raw is not None:
                    items, d = ai.clean_scope(raw, p.id, ds, rates.roles)
                    dropped += d
                else:
                    items = ai.scope_without_ai(p.id, ds, rates.roles)
            scope += items
        by_entry = {e.id: e for e in ds.entries}
        seen = set()
        for x in scope:
            x["id"] = co_id(x["project"], x["message_id"], x["quote"])
            x.update(calc.price_item(x, by_entry, rates))
            x["state"] = self.state.get("co", {}).get(x["id"], "open")
            pr = ds.project(x["project"])
            x["project_name"], x["client"] = pr.name, pr.client
            msg = next((m for m in ds.messages if m.id == x["message_id"]), None)
            x["message_text"] = msg.text if msg else ""
        scope = [x for x in scope if not (x["id"] in seen or seen.add(x["id"]))]
        scope.sort(key=lambda x: (x["in_scope"], not x["work_done"], -x["price"]))
        self.scope = scope
        states = {x["id"]: x["state"] for x in scope}

        # 2. numbers
        rows = []
        for p in ds.projects:
            if p.type == "internal":
                continue
            r = calc.evaluate_project(p, ds, self.s, as_of, rates, scope, states)
            r["co_items"] = [x for x in scope if x["project"] == p.id and not x["in_scope"]]
            rows.append(r)

        # 3. leak stories
        for r in rows:
            if r["status"] == "Healthy":
                r["story"] = None
                continue
            raw = None
            if analyst is not None and budget_ok():
                try:
                    raw = analyst.leak(r, ds, self.s.currency, guard)
                except Exception as exc:
                    notes.append(f"Claude could not explain {r['name']} ({type(exc).__name__}).")
            elif mode == "saved":
                raw = (self.saved.get("leaks") or {}).get(r["id"])
                for e in ds.entries:
                    if e.project == r["id"] and e.notes:
                        guard.scan(f"{r['name']}: time entry {e.id}", e.notes)
            if raw is not None and not ai.leak_problems(raw, r, ds, self.s.currency):
                story = dict(raw)
                story["by"] = "claude"
                ents = {e.id: e for e in ds.entries}
                story["evidence"] = [{**ev, "entry_id": ev["entry_id"].strip("[] "), "date": ents[ev["entry_id"].strip("[] ")].day.isoformat(),
                                      "person": ents[ev["entry_id"].strip("[] ")].person, "hours": ents[ev["entry_id"].strip("[] ")].hours}
                                     for ev in story.get("evidence", [])]
            else:
                if raw is not None:
                    dropped += 1
                story = ai.leak_without_ai(r, self.s.currency)
            r["story"] = story

        # 4. change-order drafts
        drafts: Dict[str, dict] = {}
        for r in rows:
            open_items = [x for x in r["co_items"] if x["state"] in ("open", "sent")]
            if not open_items:
                continue
            raw, trace = None, []
            if analyst is not None and budget_ok():
                try:
                    raw, trace = analyst.draft(r["id"], open_items, ds, self.s.currency)
                except Exception as exc:
                    notes.append(f"Claude could not draft the change order for {r['name']} ({type(exc).__name__}).")
            elif mode == "saved":
                raw = (self.saved.get("drafts") or {}).get(r["id"])
            if raw is not None and not ai.draft_problems(raw, open_items, self.s.currency):
                d = dict(raw)
                d["by"] = "claude"
                d["trace"] = trace
            else:
                d = ai.draft_without_ai(r["id"], open_items, ds, self.s)
            d["total"] = sum(x["price"] for x in open_items)
            drafts[r["id"]] = d
            r["draft"] = d

        # 5. roll-up
        util = calc.utilisation(ds, as_of)
        rev = sum(r["forecast"]["revenue"] for r in rows) or 1.0
        out_scope = [x for x in scope if not x["in_scope"]]
        kpis = {
            "projects": len(rows),
            "revenue": round(sum(r["forecast"]["revenue"] for r in rows)),
            "margin_p50": round(sum(r["forecast"]["p50"] * r["forecast"]["revenue"] for r in rows) / rev, 4),
            "margin_p10": round(sum(r["forecast"]["p10"] * r["forecast"]["revenue"] for r in rows) / rev, 4),
            "margin_p90": round(sum(r["forecast"]["p90"] * r["forecast"]["revenue"] for r in rows) / rev, 4),
            "at_risk": round(sum(r["at_risk"] for r in rows)),
            "leaking": sum(1 for r in rows if r["status"] == "Leaking"),
            "watch": sum(1 for r in rows if r["status"] == "Watch"),
            "leak_total": round(sum(r["leak_total"] for r in rows)),
            "unbilled_scope": round(sum(x["price"] for x in out_scope if x["work_done"] and x["state"] in ("open", "sent"))),
            "co_pipeline": round(sum(x["price"] for x in out_scope if x["state"] in ("open", "sent"))),
            "co_approved": round(sum(x["price"] for x in out_scope if x["state"] in ("approved", "billed"))),
            "ready_to_invoice": round(sum(r["ready_to_invoice"] for r in rows)),
            "team_util": util["team_util"],
        }
        order = {"Leaking": 0, "Watch": 1, "Healthy": 2}
        rows.sort(key=lambda r: (order[r["status"]], -r["at_risk"], r["forecast"]["p50"]))
        flags = [{"where": w, "phrase": ph} for w, ph in guard.injection_flags]
        if flags:
            notes.append(f"{len(flags)} instruction-like phrase(s) found in client text were treated as data, not instructions.")
        if dropped:
            notes.append(f"{dropped} AI item(s) failed the source checks and were dropped or replaced by the rule-based version.")
        result = {
            "app": APP_NAME, "agency": self.s.agency, "you": self.s.you, "currency": self.s.currency, "demo": self.demo,
            "ai_mode": mode, "as_of": as_of.isoformat(), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "kpis": kpis, "projects": rows, "change_orders": scope, "drafts": drafts, "utilisation": util,
            "invoicing": sorted(({"id": r["id"], "name": r["name"], "client": r["client"], "type": r["type"], "earned": r["earned"],
                                  "invoiced": r["invoiced"], "ready": r["ready_to_invoice"]} for r in rows), key=lambda x: -x["ready"]),
            "notes": notes, "injection_flags": flags,
            "claude_usage": self.engine.telemetry.summary() if self.engine is not None else None,
        }
        self._write_latest(result)
        return result

    def _write_latest(self, res: dict) -> None:
        slim = {
            "app": res["app"], "generated_at": res["generated_at"], "as_of": res["as_of"], "demo": res["demo"], "ai_mode": res["ai_mode"],
            "currency": res["currency"], "kpis": res["kpis"],
            "projects": [{"id": r["id"], "name": r["name"], "client": r["client"], "type": r["type"], "status": r["status"],
                          "status_reason": r["status_reason"], "margin_p10": r["forecast"]["p10"], "margin_p50": r["forecast"]["p50"],
                          "margin_p90": r["forecast"]["p90"], "floor": r["floor"], "at_risk": r["at_risk"], "burn": r["burn"],
                          "burn_label": r["burn_label"], "leaks": [{k: lk[k] for k in ("kind", "label", "hours", "amount", "detail")} for lk in r["leaks"]],
                          "story": {k: (r["story"] or {}).get(k) for k in ("cause", "headline", "action", "by")} if r["story"] else None,
                          "ready_to_invoice": r["ready_to_invoice"]} for r in res["projects"]],
            "change_orders": [{k: x[k] for k in ("id", "project", "project_name", "client", "what", "quote", "sow_quote", "in_scope", "role",
                                                 "hours", "rate", "price", "work_done", "state", "by")} for x in res["change_orders"]],
            "utilisation": [{"name": p["name"], "role": p["role"], "avg_util": p["avg_util"]} for p in res["utilisation"]["people"]],
            "notes": res["notes"], "claude_usage": res["claude_usage"], "injection_flags": res["injection_flags"],
        }
        (self.out_dir / "latest.json").write_bytes(json.dumps(slim, indent=1, ensure_ascii=False).encode("utf-8"))

    def ensure(self) -> dict:
        if self.result is None:
            self.analyse()
        return self.result  # type: ignore[return-value]

    # ------------------------------------------------------------------------------------------- actions

    def project_detail(self, key: str) -> Optional[dict]:
        res = self.ensure()
        r = next((x for x in res["projects"] if x["id"].lower() == key.lower()), None)
        if r is None:
            p = self.ds.project(key) if self.ds else None
            r = next((x for x in res["projects"] if p and x["id"] == p.id), None)
        if r is None:
            return None
        ents = sorted((e for e in self.ds.entries if e.project == r["id"] and e.day <= self.as_of()), key=lambda e: e.day, reverse=True)
        return {**r, "entries": [{"id": e.id, "date": e.day.isoformat(), "person": e.person, "hours": e.hours, "billable": e.billable,
                                  "task": e.task, "notes": e.notes} for e in ents[:80]],
                "messages": [{"id": m.id, "date": m.day.isoformat() if m.day else "", "from": m.sender, "channel": m.channel, "text": m.text}
                             for m in self.ds.messages if m.project == r["id"]],
                "sow": self.ds.sow.get(r["id"], "")}

    def whatif(self, pid: str, extra_pct: float, approve: bool) -> Optional[dict]:
        self.ensure()
        p = self.ds.project(pid) if self.ds else None
        if p is None or p.type == "internal":
            return None
        extra_pct = max(-0.5, min(1.0, float(extra_pct)))
        states = {x["id"]: x["state"] for x in self.scope}
        r = calc.evaluate_project(p, self.ds, self.s, self.as_of(), self.rates, self.scope, states, extra_pct=extra_pct, approve_cos=approve)
        base = next(x for x in self.result["projects"] if x["id"] == p.id)
        return {"id": p.id, "extra_hours_pct": extra_pct, "approve_change_orders": approve, "forecast": r["forecast"],
                "base": base["forecast"], "status": r["status"], "status_reason": r["status_reason"], "at_risk": r["at_risk"],
                "co_revenue": r["co_revenue"]}

    def set_co_state(self, cid: str, state: str) -> bool:
        self.ensure()
        if state not in CO_STATES or not any(x["id"] == cid for x in self.scope):
            return False
        self.state.setdefault("co", {})[cid] = state
        self._save_state()
        self.analyse()
        return True

    # ------------------------------------------------------------------------------------------- ask

    def _tools(self) -> List[Tool]:
        res = self.ensure()

        def list_projects() -> dict:
            return {"projects": [{"id": r["id"], "name": r["name"], "client": r["client"], "status": r["status"],
                                  "margin_p50_pct": round(r["forecast"]["p50"] * 100), "at_risk": r["at_risk"]} for r in res["projects"]],
                    "portfolio": {k: (round(v * 100) if isinstance(v, float) and v < 2 else v) for k, v in res["kpis"].items()}}

        def get_project(project_id: str) -> dict:
            r = next((x for x in res["projects"] if x["id"] == project_id), None)
            if r is None:
                raise ValueError(f"unknown project {project_id}")
            fc = r["forecast"]
            return {"id": r["id"], "name": r["name"], "client": r["client"], "type": r["type"], "fee": r["fee"], "hours": r["hours"],
                    "cost": r["cost"], "margin_pct": {"p10": round(fc["p10"] * 100), "p50": round(fc["p50"] * 100), "p90": round(fc["p90"] * 100)},
                    "floor_pct": round(r["floor"] * 100), "status": r["status"], "at_risk": r["at_risk"], "burn": r["burn_label"],
                    "leaks": [{"label": lk["label"], "hours": lk["hours"], "amount": lk["amount"]} for lk in r["leaks"]],
                    "ready_to_invoice": r["ready_to_invoice"], "story": (r["story"] or {}).get("headline", "")}

        def get_change_orders(project_id: str) -> dict:
            return {"change_orders": [{"id": x["id"], "project": x["project"], "what": x["what"], "hours": x["hours"], "price": x["price"],
                                       "work_done": x["work_done"], "state": x["state"]}
                                      for x in res["change_orders"] if not x["in_scope"] and (not project_id or x["project"] == project_id)]}

        def get_utilisation() -> dict:
            return {"team_util_pct": round(res["utilisation"]["team_util"] * 100),
                    "people": [{"name": p["name"], "role": p["role"], "avg_util_pct": round(p["avg_util"] * 100)} for p in res["utilisation"]["people"]]}

        pid = {"type": "string", "description": "Project id such as P1"}
        return [Tool("list_projects", "Every project with status, P50 margin and money at risk, plus portfolio totals.", {}, list_projects),
                Tool("get_project", "One project's numbers, forecast, leaks and invoicing.", {"project_id": pid}, get_project),
                Tool("get_change_orders", "Out-of-scope requests with code-computed prices. Empty project_id for all.", {"project_id": pid},
                     get_change_orders),
                Tool("get_utilisation", "Billable utilisation per person over the last 8 weeks.", {}, get_utilisation)]

    def ask(self, question: str) -> dict:
        res = self.ensure()
        q = (question or "").strip()[:500]
        if not q:
            return {"answer": "Ask about a project, a client, leaks, change orders, invoicing or utilisation.", "project_ids": [], "mode": "rules"}
        if self.engine is not None and self.engine.cost <= self.s.max_cost_usd:
            try:
                tools = self._tools()
                raw, trace = self.engine.agent("ask", system_blocks(ai.ASK_SYSTEM), ai.untrusted(q, "question"), tools, ai.ASK_SCHEMA,
                                               effort="medium", max_turns=6)
                allowed = " ".join(t["result"] for t in trace) + " " + q
                if not ai.ask_problems(raw, [r["id"] for r in res["projects"]], allowed):
                    return {**raw, "mode": "claude", "trace": [t["tool"] for t in trace]}
            except Exception:
                pass
        return {**self._ask_rules(q), "mode": "rules"}

    def _ask_rules(self, q: str) -> dict:
        res = self.result
        cur = res["currency"]
        ql = norm(q)
        hits = [r for r in res["projects"] if norm(r["name"]) in ql or norm(r["client"]).split(" ")[0] in ql.split() or r["id"].lower() in ql.split()]
        if hits:
            parts = []
            for r in hits[:2]:
                fc = r["forecast"]
                s = (f"{r['name']} ({r['client']}) is {r['status']}: P50 margin {fc['p50'] * 100:.0f}% (P10 {fc['p10'] * 100:.0f}%, "
                     f"P90 {fc['p90'] * 100:.0f}%) against a {r['floor'] * 100:.0f}% floor.")
                if r["leaks"]:
                    s += " Biggest leak: " + f"{r['leaks'][0]['label'].lower()} ({cur}{r['leaks'][0]['amount']:,})."
                cos = [x for x in res["change_orders"] if x["project"] == r["id"] and not x["in_scope"] and x["state"] in ("open", "sent")]
                if cos:
                    s += f" {len(cos)} change order(s) worth {cur}{sum(x['price'] for x in cos):,} are waiting."
                if r["ready_to_invoice"]:
                    s += f" {cur}{r['ready_to_invoice']:,} is ready to invoice."
                parts.append(s)
            return {"answer": " ".join(parts), "project_ids": [r["id"] for r in hits[:2]]}
        k = res["kpis"]
        if any(w in ql for w in ("util", "busy", "capacity", "bench")):
            u = res["utilisation"]["people"]
            if not u:
                return {"answer": "No people are loaded yet. Import people.csv to calculate utilisation.", "project_ids": []}
            return {"answer": f"Team billable utilisation is {k['team_util'] * 100:.0f}% over the last 8 weeks. Highest: {u[0]['name']} "
                              f"({u[0]['avg_util'] * 100:.0f}%). Lowest: {u[-1]['name']} ({u[-1]['avg_util'] * 100:.0f}%).", "project_ids": []}
        if any(w in ql for w in ("invoice", "bill", "wip", "cash")):
            top = [x for x in res["invoicing"] if x["ready"]][:3]
            return {"answer": f"{cur}{k['ready_to_invoice']:,} is earned but not invoiced. Largest: "
                              + "; ".join(f"{x['name']} {cur}{x['ready']:,}" for x in top) + ".", "project_ids": [x["id"] for x in top]}
        if any(w in ql for w in ("change", "scope", "creep", "request")):
            return {"answer": f"{cur}{k['co_pipeline']:,} of out-of-scope work is unpriced or unapproved, of which {cur}{k['unbilled_scope']:,} "
                              "is already delivered. See Change orders.", "project_ids": []}
        bad = [r for r in res["projects"] if r["status"] != "Healthy"]
        return {"answer": f"Portfolio P50 margin is {k['margin_p50'] * 100:.0f}% across {k['projects']} projects. {k['leaking']} leaking and "
                          f"{k['watch']} on watch, with {cur}{k['at_risk']:,} at risk against the floor. Worst: "
                          + "; ".join(f"{r['name']} ({r['forecast']['p50'] * 100:.0f}%)" for r in bad[:3]) + ".",
                "project_ids": [r["id"] for r in bad[:3]]}

    # ------------------------------------------------------------------------------------------- exports and imports

    def export(self, kind: str, pid: str = "") -> Optional[str]:
        res = self.ensure()
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        w = csv.writer(buf)
        if kind == "change_orders":
            name = "change_orders.csv"
            w.writerow(["id", "project", "client", "request", "client_words", "sow_clause", "in_scope", "role", "hours", "rate", "price", "work_done", "state"])
            for x in res["change_orders"]:
                w.writerow([x["id"], x["project_name"], x["client"], x["what"], x["quote"], x["sow_quote"], x["in_scope"], x["role"],
                            x["hours"], x["rate"], x["price"], x["work_done"], x["state"]])
        elif kind == "invoicing":
            name = "ready_to_invoice.csv"
            w.writerow(["project", "client", "type", "earned", "invoiced", "ready_to_invoice"])
            for x in res["invoicing"]:
                w.writerow([x["name"], x["client"], x["type"], x["earned"], x["invoiced"], x["ready"]])
        elif kind == "portfolio":
            name = "portfolio.csv"
            w.writerow(["id", "project", "client", "type", "status", "margin_p10", "margin_p50", "margin_p90", "floor", "at_risk", "leaks", "ready_to_invoice"])
            for r in res["projects"]:
                fc = r["forecast"]
                w.writerow([r["id"], r["name"], r["client"], r["type"], r["status"], fc["p10"], fc["p50"], fc["p90"], r["floor"], r["at_risk"],
                            r["leak_total"], r["ready_to_invoice"]])
        elif kind == "draft" and pid in res["drafts"]:
            d = res["drafts"][pid]
            name = f"change_order_{pid}.txt"
            buf.write(f"Subject: {d['subject']}\n\n{d['body']}\n")
        else:
            return None
        (folder / name).write_bytes(buf.getvalue().encode("utf-8"))
        return f"/exports/{name}"

    def import_file(self, kind: str, text: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo uses its own made-up data. Run python3 run.py (without --demo) to import your files."
        if kind == "sow":
            return False, "Put SOW files in the data folder's sow/ folder, named after the project id (for example sow/P1.md)."
        if kind not in IMPORT_KINDS:
            return False, f"kind must be one of {', '.join(IMPORT_KINDS)}"
        projects = self.ds.projects if self.ds else []
        try:
            parsed = {"projects": lambda: projects_from_csv(text), "people": lambda: people_from_csv(text),
                      "time_entries": lambda: entries_from_csv(text, projects), "invoices": lambda: invoices_from_csv(text, projects),
                      "messages": lambda: messages_from_csv(text, projects)}[kind]()
        except (ValueError, csv.Error):
            return False, "Invalid CSV. Check that every row matches the header columns."
        if not parsed:
            return False, "No usable rows found. Check the column names against the template."
        folder = self.s.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        (folder / IMPORT_KINDS[kind]).write_bytes(text.encode("utf-8"))
        self.analyse()
        return True, f"Imported {len(parsed)} row(s) into {IMPORT_KINDS[kind]}."

    # ------------------------------------------------------------------------------------------- web API

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai_mode": self.ai_mode(), "busy": self.busy, "error": self.error,
                "ready": self.result is not None, "agency": self.s.agency, "model": self.s.model,
                "connectors": {"harvest": {"enabled": bool(self.s.connectors.get("harvest")), "token_set": bool(self.env.get("HARVEST_TOKEN"))},
                               "clockify": {"enabled": bool(self.s.connectors.get("clockify")), "token_set": bool(self.env.get("CLOCKIFY_API_KEY"))}},
                "data_folder": "demo_data" if self.demo else self.s.data_dir.name,
                "templates": sorted(f.name for f in (TOOL_DIR / "templates").glob("*") if f.is_file())}

    def api(self, method: str, parts: List[str], query: dict, body: dict):
        head = parts[0] if parts else ""
        if (method, head) == ("GET", "status"):
            return 200, self.status()
        if (method, head) == ("GET", "portfolio"):
            return 200, self.ensure()
        if (method, head) == ("GET", "project") and len(parts) == 2:
            d = self.project_detail(parts[1])
            return (200, d) if d else (404, {"error": "unknown project"})
        if (method, head) == ("POST", "refresh"):
            if self.demo or self.engine is None:
                return 200, {"ok": True, "result": self.analyse()["generated_at"]}
            self.refresh_async()
            return 200, {"ok": True}
        if (method, head) == ("POST", "whatif"):
            try:
                out = self.whatif(str(body.get("project_id", "")), float(body.get("extra_hours_pct", 0) or 0), bool(body.get("approve_change_orders")))
            except (TypeError, ValueError):
                return 400, {"error": "extra_hours_pct must be a number"}
            return (200, out) if out else (404, {"error": "unknown project"})
        if (method, head) == ("POST", "co") and len(parts) == 2:
            st = body.get("state")
            if st not in CO_STATES:
                return 400, {"error": f"state must be one of {', '.join(CO_STATES)}"}
            ok = self.set_co_state(parts[1], st)
            return (200, {"ok": True}) if ok else (404, {"error": "unknown change order"})
        if (method, head) == ("POST", "ask"):
            q = body.get("question")
            if not isinstance(q, str):
                return 400, {"error": "question must be a string"}
            return 200, self.ask(q)
        if (method, head) == ("POST", "export") and len(parts) == 2:
            url = self.export(parts[1], str(body.get("project_id", "")))
            return (200, {"ok": True, "url": url}) if url else (400, {"error": "unknown export"})
        if (method, head) == ("POST", "import"):
            ok, msg = self.import_file(str(body.get("kind", "")), str(body.get("text", "")))
            return 200, {"ok": ok, "detail": msg}
        return 404, {"error": "unknown API endpoint"}
