"""Auto Time: the application. Loads activity, drafts time entries, keeps your confirmations, drafts invoices."""
from __future__ import annotations

import csv
import html
import io
import json
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, drafting
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .data import Dataset, load_folder, people_from_csv, projects_from_csv, commits_from_csv, tickets_from_csv, events_from_ics

WINDOW_DAYS = 15
STATUSES = ("draft", "confirmed", "rejected")
IMPORTS = {"people": "people.csv", "projects": "projects.csv", "commits": "commits.csv", "tickets": "tickets.csv"}


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


class AutoTime:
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
        sp = DEMO_DIR / "saved_claude.json"
        self.saved = json.loads(sp.read_text(encoding="utf-8")) if (demo and sp.is_file()) else {}
        self.lock = threading.RLock()
        self.ds: Optional[Dataset] = None
        self.assignments: Dict[str, dict] = {}
        self.ai_notes: Dict[str, str] = {}
        self.ai_flags: List[dict] = []
        self.ai_notes_list: List[str] = []
        self.result: Optional[dict] = None
        self.busy = False
        self.state = self._load_state()

    # ------------------------------------------------------------------------------------------- basics

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.saved and not self.no_ai else "off"

    def today(self) -> date:
        try:
            return date.fromisoformat(self.s.today) if self.s.today else date.today()
        except ValueError:
            return date.today()

    def window(self) -> Tuple[date, date]:
        t = self.today()
        return monday(t) - timedelta(days=14), t

    def _state_path(self) -> Path:
        return self.out_dir / ("state_demo.json" if self.demo else "state.json")

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"entries": {}}

    def _save_state(self) -> None:
        target = self._state_path()
        temp = target.with_suffix(".tmp")
        temp.write_bytes(json.dumps(self.state, indent=1).encode("utf-8"))
        temp.replace(target)

    def load(self) -> Dataset:
        ds = load_folder(self.s.data_dir, self.s.utc_offset_hours)
        if not self.demo:
            from .connectors import live

            start, _ = self.window()
            ds.signals += live.fetch_all(self.s, self.env, ds, start)
            ds.signals.sort(key=lambda s: (s.person, s.start, s.id))
        return ds

    # ------------------------------------------------------------------------------------------- analysis

    def analyse(self) -> dict:
        with self.lock:
            self.busy = True
            try:
                self._analyse()
                return self.compose()
            finally:
                self.busy = False

    def refresh_async(self) -> None:
        threading.Thread(target=lambda: self._quiet(self.analyse), daemon=True).start()

    @staticmethod
    def _quiet(fn) -> None:
        try:
            fn()
        except Exception:
            pass

    def _analyse(self) -> None:
        ds = self.ds = self.load()
        start, end = self.window()
        guard = GuardLog()  # every activity text in the window is scanned once, in every mode
        for sig in ds.signals:
            if start <= sig.start.date() <= end:
                guard.scan(f"{sig.person}: {sig.kind} {sig.ref or sig.id}", sig.text)
        notes: List[str] = []
        mode = self.ai_mode()
        analyst = ai.Analyst(self.engine) if self.engine is not None else None
        first = drafting.build(ds, start, end, {}, {})
        by_id = {s.id: s for s in ds.signals}
        items = [by_id[u["signal"]["id"]] for u in first["unassigned"] if u["signal"]["id"] in by_id]
        items_map = {s.id: s for s in items}
        self.assignments = {}
        dropped = 0
        if items:
            raw = None
            if analyst is not None:
                try:
                    raw = analyst.classify(items, ds, GuardLog())
                except Exception as exc:
                    notes.append(f"Claude could not suggest projects ({type(exc).__name__}); those items need a project from you.")
            elif mode == "saved":
                raw = self.saved.get("classify")
            if raw is not None:
                self.assignments = ai.clean_assignments(raw, items_map, ds)
                dropped += sum(1 for a in raw.get("assignments") or [] if a.get("project_id") != "none") - len(self.assignments)
        second = drafting.build(ds, start, end, {k: v["project"] for k, v in self.assignments.items()}, {})
        self.ai_notes = {}
        drafts = second["drafts"]
        dmap = {d["id"]: d for d in drafts}
        if analyst is not None:
            for person in ds.people:
                mine = [d for d in drafts if d["person"] == person.name]
                if not mine or self.engine.cost > self.s.max_cost_usd:
                    continue
                try:
                    self.ai_notes.update(ai.clean_notes(analyst.notes(mine, by_id, GuardLog()), dmap, by_id))
                except Exception as exc:
                    notes.append(f"Claude could not write notes for {person.name} ({type(exc).__name__}); plain notes used.")
        else:
            if mode == "saved":
                raw = {"notes": [{"draft_id": k, "note": v} for k, v in (self.saved.get("notes") or {}).items()]}
                self.ai_notes = ai.clean_notes(raw, dmap, by_id)
                dropped += len(raw["notes"]) - len(self.ai_notes)
        seen = set()
        self.ai_flags = [{"where": w, "phrase": p} for w, p in guard.injection_flags if not ((w, p) in seen or seen.add((w, p)))]
        if self.ai_flags:
            notes.append(f"{len(self.ai_flags)} instruction-like phrase(s) in commit messages, events or tickets were treated as data, not instructions.")
        if dropped:
            notes.append(f"{dropped} AI suggestion(s) failed the evidence checks and were dropped.")
        self.ai_notes_list = notes

    def compose(self) -> dict:
        ds = self.ds
        start, end = self.window()
        built = drafting.build(ds, start, end, {k: v["project"] for k, v in self.assignments.items()}, self.state.get("entries", {}))
        for d in built["drafts"]:
            if d["note_by"] != "edited" and d["id"] in self.ai_notes:
                d["note"], d["note_by"] = self.ai_notes[d["id"]], "claude"
            sug = [self.assignments[i] for i in d["evidence"] if i in self.assignments]
            d["suggested"] = sug[0] if sug and d["auto_project"] == sug[0]["project"] else None
        weeks = []
        w = monday(start)
        while w <= end:
            weeks.append(w.isoformat())
            w += timedelta(days=7)
        used = {i for d in built["drafts"] for i in d["evidence"]}
        res = {
            "app": APP_NAME, "agency": self.s.agency, "you": self.s.you, "currency": self.s.currency, "demo": self.demo, "ai_mode": self.ai_mode(),
            "today": self.today().isoformat(), "start": start.isoformat(), "end": end.isoformat(), "weeks": weeks,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "people": [{"name": p.name, "role": p.role, "day_hours": p.day_hours, "email": p.email} for p in ds.people],
            "projects": [{"id": p.id, "name": p.name, "client": p.client, "billable": p.billable} for p in ds.projects],
            "drafts": built["drafts"], "days": built["days"],
            "unassigned": [u for u in built["unassigned"] if u["signal"]["id"] not in self.assignments],
            "signals": {s.id: {**s.to_json(), "person": s.person} for s in ds.signals if s.id in used},
            "notes": ds.notes + self.ai_notes_list, "injection_flags": self.ai_flags,
            "claude_usage": self.engine.telemetry.summary() if self.engine is not None else None,
        }
        res["summary"] = self._summary(res)
        self.result = res
        self._write_latest(res)
        return res

    def _summary(self, res: dict) -> dict:
        live = [d for d in res["drafts"] if d["status"] != "rejected"]
        return {"entries": len(live), "hours": round(sum(d["hours"] for d in live), 2),
                "confirmed_hours": round(sum(d["hours"] for d in live if d["status"] == "confirmed"), 2),
                "billable_hours": round(sum(d["hours"] for d in live if d["billable"]), 2),
                "needs_project": sum(1 for d in live if d["needs_project"]),
                "gaps": sum(1 for d in res["days"] if d["flags"]),
                "signals": len(self.ds.signals) if self.ds else 0}

    def _write_latest(self, res: dict) -> None:
        start, end = self.window()
        inv = drafting.invoices(res["drafts"], self.ds, start, end, include_drafts=True)
        slim = {"app": APP_NAME, "generated_at": res["generated_at"], "today": res["today"], "demo": res["demo"], "ai_mode": res["ai_mode"],
                "currency": res["currency"], "summary": res["summary"],
                "entries": [{k: d[k] for k in ("id", "person", "date", "project", "project_name", "client", "hours", "billable", "note", "status",
                                                "confidence", "evidence")} for d in res["drafts"]],
                "days_with_gaps": [d for d in res["days"] if d["flags"]],
                "invoices": [{k: i[k] for k in ("client", "number", "hours", "total", "unconfirmed")} for i in inv],
                "notes": res["notes"], "claude_usage": res["claude_usage"], "injection_flags": res["injection_flags"]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(slim, indent=1, ensure_ascii=False).encode("utf-8"))

    def ensure(self) -> dict:
        if self.result is None:
            self.analyse()
        return self.result  # type: ignore[return-value]

    # ------------------------------------------------------------------------------------------- edits

    def edit(self, did: str, body: dict) -> Tuple[bool, str]:
        res = self.ensure()
        d = next((x for x in res["drafts"] if x["id"] == did), None)
        if d is None:
            return False, "unknown entry"
        st = dict(self.state.setdefault("entries", {}).get(did, {}))
        if "status" in body:
            if body["status"] not in STATUSES:
                return False, f"status must be one of {', '.join(STATUSES)}"
            st["status"] = body["status"]
        if "hours" in body:
            try:
                h = float(body["hours"])
            except (TypeError, ValueError):
                return False, "hours must be a number"
            if not 0 <= h <= 16:
                return False, "hours must be between 0 and 16"
            st["hours"] = round(h * 4) / 4
        if "project" in body:
            if body["project"] and self.ds.project(body["project"]) is None:
                return False, "unknown project"
            st["project"] = body["project"]
        if "note" in body:
            st["note"] = str(body["note"])[:300]
        if st.get("status") == "confirmed" and not st.get("project", d["project"]):
            return False, "choose a project before confirming"
        self.state["entries"][did] = st
        self._save_state()
        self.compose()
        return True, "saved"

    def confirm_many(self, person: str, week: str, min_conf: str) -> int:
        res = self.ensure()
        order = {"low": 0, "medium": 1, "high": 2}
        try:
            w0 = date.fromisoformat(week)
        except ValueError:
            return 0
        w1 = w0 + timedelta(days=6)
        n = 0
        for d in res["drafts"]:
            if (not person or d["person"] == person) and w0.isoformat() <= d["date"] <= w1.isoformat() and d["status"] == "draft" \
                    and d["project"] and order[d["confidence"]] >= order.get(min_conf, 2):
                self.state.setdefault("entries", {}).setdefault(d["id"], {})["status"] = "confirmed"
                n += 1
        self._save_state()
        self.compose()
        return n

    # ------------------------------------------------------------------------------------------- invoices and exports

    def invoices(self, start: str, end: str, include_drafts: bool) -> dict:
        self.ensure()
        s0, s1 = self.window()
        try:
            a, b = (date.fromisoformat(start) if start else s0), (date.fromisoformat(end) if end else s1)
        except ValueError:
            a, b = s0, s1
        return {"start": a.isoformat(), "end": b.isoformat(), "include_drafts": include_drafts, "currency": self.s.currency,
                "payment_days": self.s.payment_days, "invoices": drafting.invoices(self.result["drafts"], self.ds, a, b, include_drafts)}

    def export(self, kind: str, body: dict) -> Optional[str]:
        res = self.ensure()
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        if kind == "timesheet":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["Date", "Client", "Project", "Task", "Notes", "Hours", "First name", "Last name", "Billable", "Status"])
            for d in sorted(res["drafts"], key=lambda x: (x["date"], x["person"])):
                if d["status"] == "rejected" or (body.get("confirmed_only") and d["status"] != "confirmed"):
                    continue
                first, _, last = d["person"].partition(" ")
                w.writerow([d["date"], d["client"], d["project_name"], "Delivery", d["note"], d["hours"], first, last,
                            "yes" if d["billable"] else "no", d["status"]])
            name = "timesheet.csv"
            (folder / name).write_bytes(buf.getvalue().encode("utf-8"))
            return f"/exports/{name}"
        if kind == "invoice":
            inv = self.invoices(str(body.get("start", "")), str(body.get("end", "")), bool(body.get("include_drafts", True)))
            match = [i for i in inv["invoices"] if i["client"] == body.get("client")]
            if not match:
                return None
            name = "invoice_" + re.sub(r"[^A-Za-z0-9]+", "_", match[0]["client"]).strip("_").lower() + ".html"
            (folder / name).write_bytes(self.invoice_html(match[0], inv).encode("utf-8"))
            return f"/exports/{name}"
        return None

    def invoice_html(self, inv: dict, meta: dict) -> str:
        cur = self.s.currency
        e = html.escape
        rows = "".join(f"<tr><td>{e(ln['project'])}</td><td>{e(ln['person'])}</td><td class=r>{ln['hours']:g}</td>"
                       f"<td class=r>{cur}{ln['rate']:,.2f}</td><td class=r>{cur}{ln['amount']:,.2f}</td></tr>" for ln in inv["lines"])
        due = (date.fromisoformat(self.today().isoformat()) + timedelta(days=self.s.payment_days)).isoformat()
        draft = (f"<p class=warn>{inv['unconfirmed']} line item(s) include unconfirmed time. Confirm the timesheets before sending.</p>"
                 if inv["unconfirmed"] else "")
        return f"""<!doctype html><html><head><meta charset="utf-8"><title>{e(inv['number'])}</title><style>
body{{font-family:-apple-system,Segoe UI,sans-serif;color:#1d1f23;max-width:820px;margin:40px auto;padding:0 24px}}
h1{{font-size:28px;margin:0}} .muted{{color:#666}} table{{width:100%;border-collapse:collapse;margin-top:24px}}
th,td{{padding:10px 8px;border-bottom:1px solid #ddd;text-align:left}} .r{{text-align:right}} .tot td{{font-weight:700;border-top:2px solid #1d1f23}}
.warn{{background:#fff4dc;padding:10px;border-radius:6px}} .head{{display:flex;justify-content:space-between}}
@media print{{.warn{{display:none}}}}</style></head><body>
<div class=head><div><h1>Invoice (draft)</h1><p class=muted>{e(inv['number'])}</p></div><div class=r><b>{e(self.s.agency)}</b></div></div>
<p><b>Bill to:</b> {e(inv['client'])}<br><b>Period:</b> {e(inv['start'])} to {e(inv['end'])}<br><b>Due:</b> {due}</p>{draft}
<table><tr><th>Project</th><th>Team member</th><th class=r>Hours</th><th class=r>Rate</th><th class=r>Amount</th></tr>{rows}
<tr class=tot><td colspan=2>Total</td><td class=r>{inv['hours']:g}</td><td></td><td class=r>{cur}{inv['total']:,.2f}</td></tr></table>
<p class=muted>Drafted by {APP_NAME} from {"confirmed and unconfirmed timesheets" if inv["unconfirmed"] else "confirmed timesheets"}. Review it, then send it from your own accounting tool.</p></body></html>"""

    def import_file(self, kind: str, text: str, filename: str = "") -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo uses its own made-up data. Run python3 run.py (without --demo) to import your files."
        folder = self.s.data_dir
        if any(p.is_symlink() for p in (folder, *folder.parents)):
            return False, "Import folder must not be a symbolic link."
        folder.mkdir(parents=True, exist_ok=True)
        ds = self.ds or Dataset()
        if kind == "calendar":
            owner = ds.person_by(re.sub(r"\.ics$", "", filename or ""))
            n = len(events_from_ics(text, owner, ds, self.s.utc_offset_hours))
            if not n:
                return False, "No timed events found, or the calendar owner is not in people.csv (name the file after their email, use the person's email followed by .ics)."
            (folder / "calendars").mkdir(exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9@._-]", "_", filename or "calendar.ics")
            target = folder / "calendars" / (safe if safe.endswith(".ics") else safe + ".ics")
            if target.is_symlink() or target.parent.is_symlink():
                return False, "Import target must not be a symbolic link."
            target.write_bytes(text.encode("utf-8"))
        elif kind in IMPORTS:
            parse = {"people": people_from_csv, "projects": projects_from_csv, "commits": lambda t: commits_from_csv(t, ds),
                     "tickets": lambda t: tickets_from_csv(t, ds)}[kind]
            try:
                rows = parse(text)
            except (ValueError, TypeError, AttributeError, csv.Error):
                return False, "Invalid CSV. Check that every row matches the header columns and dates are valid."
            n = len(rows)
            if kind in ("people", "projects"):
                ids = [r.name if kind == "people" else r.id for r in rows]
                if len(set(ids)) != len(ids):
                    return False, "Duplicate names or IDs. Use a unique value for each row."
            if not n:
                return False, "No usable rows found. Check the column names against the template."
            target = folder / IMPORTS[kind]
            if target.is_symlink():
                return False, "Import target must not be a symbolic link."
            target.write_bytes(text.encode("utf-8"))
        else:
            return False, "kind must be people, projects, calendar, commits or tickets"
        self.analyse()
        return True, f"Imported {n} row(s)."

    # ------------------------------------------------------------------------------------------- web API

    def status(self) -> dict:
        s = self.s
        return {"app": APP_NAME, "demo": self.demo, "ai_mode": self.ai_mode(), "busy": self.busy, "ready": self.result is not None,
                "connectors": {"calendar": {"configured": bool(s.calendars)},
                               "github": {"configured": bool(s.github_repos), "token_set": bool(self.env.get("GITHUB_TOKEN"))},
                               "jira": {"configured": bool(s.jira_site and s.jira_projects), "token_set": bool(self.env.get("JIRA_API_TOKEN"))}},
                "templates": sorted(f.name for f in (TOOL_DIR / "templates").glob("*") if f.is_file())}

    def api(self, method: str, parts: List[str], query: dict, body: dict):
        head = parts[0] if parts else ""
        if (method, head) == ("GET", "status"):
            return 200, self.status()
        if (method, head) == ("GET", "timesheets"):
            return 200, self.ensure()
        if (method, head) == ("GET", "invoices"):
            return 200, self.invoices(query.get("start", ""), query.get("end", ""), query.get("include_drafts", "1") not in ("0", "false"))
        if (method, head) == ("POST", "entry") and len(parts) == 2:
            ok, msg = self.edit(parts[1], body)
            return (200, {"ok": True}) if ok else (404 if msg == "unknown entry" else 400, {"error": msg})
        if (method, head) == ("POST", "confirm"):
            return 200, {"ok": True, "confirmed": self.confirm_many(str(body.get("person", "")), str(body.get("week", "")),
                                                                     str(body.get("min_confidence", "high")))}
        if (method, head) == ("POST", "refresh"):
            if self.demo or self.engine is None:
                self.analyse()
            else:
                self.refresh_async()
            return 200, {"ok": True}
        if (method, head) == ("POST", "export") and len(parts) == 2:
            url = self.export(parts[1], body)
            return (200, {"ok": True, "url": url}) if url else (400, {"error": "nothing to export"})
        if (method, head) == ("POST", "import"):
            ok, msg = self.import_file(str(body.get("kind", "")), str(body.get("text", "")), str(body.get("filename", "")))
            return 200, {"ok": ok, "detail": msg}
        return 404, {"error": "unknown API endpoint"}
