"""The Account Health engine shared by the web app and the MCP server: load data, score, ask Claude, keep play state."""
from __future__ import annotations

import json
import csv
import os
import re
import threading
import tempfile
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, KEY, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .connectors import slack
from .env import load_env, save_secrets
from .models import CSV_FILES, Dataset, from_csv_folder, from_json, link_contacts, read_csv_text
from .scoring import PART_LABELS, PARTS, PLAYS, WEEKS, AccountResult, make_weeks, score_all, typical_reply_hours

SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class PlayState:
    """Started save plays and their checked steps, in one local JSON file. Nothing leaves this computer."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {"plays": {}}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(json.dumps(self.data, indent=2, ensure_ascii=False).encode("utf-8"))

    @property
    def plays(self) -> Dict[str, dict]:
        return self.data.setdefault("plays", {})


class AccountHealth:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, batch: bool = False,
                 env: Optional[Dict[str, str]] = None, claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.settings_path = Path(settings_path) if settings_path else TOOL_DIR / "settings.ini"
        self.no_ai = no_ai
        self.batch = batch
        self.claude_client = claude_client
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = dict(env) if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop(KEY, None)
        self.s: Settings = demo_settings() if demo else load_settings(self.settings_path)
        self.state = PlayState(self.out_dir / ("state-demo.json" if demo else "state.json"))
        if demo and not self.state.path.exists():
            self._seed_demo_plays()
        self.lock = threading.Lock()
        self.ds = Dataset()
        self.results: List[AccountResult] = []
        self.narratives: Dict[str, dict] = {}
        self.by_claude: Dict[str, bool] = {}
        self.guard = GuardLog()
        self.engine: Optional[Engine] = None
        self.usage: Optional[dict] = None
        self.notes: List[str] = []
        self.ai_note = ""
        self.analysing = False
        self.ready = False
        self.last_run: Optional[datetime] = None

    # ------------------------------------------------------------------ clock and mode

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def now_text(self) -> str:
        return f"Today is {self.now():%b %d, %Y}."

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.claude_client is not None:
            return "live"
        if self.demo:
            return "saved"
        if self.env.get(KEY) and anthropic_installed():
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache",
                                 client=self.claude_client)
        return self.engine

    def saved(self) -> dict:
        try:
            return json.loads(SAVED_CLAUDE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------------ data

    def load(self) -> Dataset:
        notes: List[str] = []
        folder = self.s.data_folder
        if (folder / "data.json").is_file():
            ds = from_json(json.loads((folder / "data.json").read_text(encoding="utf-8")))
        else:
            ds = from_csv_folder(folder)
        notes += ds.notes
        if self.demo:
            ds.events += slack.load_saved(DEMO_DIR / "slack", ds.accounts)
        elif self.s.slack_enabled or self.env.get("SLACK_TOKEN"):
            token = self.env.get("SLACK_TOKEN", "")
            if token:
                ds.events += slack.load_live(token, ds.accounts, self.now() - timedelta(days=7 * (WEEKS + 5)), notes)
        link_contacts(ds)
        ds.events.sort(key=lambda e: e.when)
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
        self.guard = GuardLog()
        self.engine = None
        self.results = score_all(self.ds, self.now(), self.s.weights, self.s.thresholds)
        owner = self.s.user_name
        mode = self.ai_mode()
        self.narratives, self.by_claude = {}, {}
        answers: Dict[str, object] = {}
        if mode == "live" and self.results:
            est = self._estimate()
            if est > self.s.max_cost_usd:
                self.notes.append(f"Claude was skipped: the estimated cost (${est:.2f}) is above max_cost_usd (${self.s.max_cost_usd:.2f}) in settings.ini.")
            else:
                try:
                    answers = ai.run_accounts(self._engine(), self.results, self.ds, self.now_text(), self.guard, owner, self.batch)
                except Exception as exc:  # one failure never stops the app
                    self.notes.append(f"Claude could not be reached ({type(exc).__name__}). Showing the rule-based summaries.")
            self.ai_note = "Live: Claude wrote the summaries, risks, play choice and drafts; code computed every score."
        elif mode == "saved":
            answers = dict(self.saved().get("accounts", {}))
            for r in self.results:  # the saved example still goes through the guard, like a live run
                for e in self.ds.events_of(r.account.id):
                    self.guard.scan(f"{r.account.name} {e.id}", e.text)
            self.ai_note = "Demo: a saved example of Claude's summaries and drafts, checked by the same validators as live answers."
        else:
            self.ai_note = "Claude is off: summaries and drafts are rule-based. Add an API key to .env for Claude's reading of each account."
        for r in self.results:
            raw = answers.get(r.account.id)
            if isinstance(raw, dict) and not ai.account_problems(raw, r, self.ds, self.now_text()):
                self.narratives[r.account.id], self.by_claude[r.account.id] = raw, True
            else:
                if raw is not None and mode != "off":
                    self.notes.append(f"{r.account.name}: Claude's answer failed the checks, so the rule-based summary is shown.")
                self.narratives[r.account.id], self.by_claude[r.account.id] = ai.fallback_account(r, self.ds, owner), False
        self.usage = self.engine.telemetry.summary() if self.engine else None
        self.last_run = datetime.now(timezone.utc)
        self.ready = True
        self.write_latest()

    def _estimate(self) -> float:
        chars = sum(len(e.text) + 80 for e in self.ds.events[-60 * max(1, len(self.ds.accounts)):]) + 4000 * len(self.ds.accounts)
        p_in, p_out = MODEL_PRICES.get(self.s.model, (2.0, 10.0))
        return (chars / 4 * p_in + 1500 * len(self.ds.accounts) * p_out) / 1e6

    # ------------------------------------------------------------------ API payloads

    def status(self) -> dict:
        return {"tool": "Account Health", "demo": self.demo, "ai": self.ai_mode(), "ai_note": self.ai_note, "analysing": self.analysing,
                "ready": self.ready, "as_of": self.now().strftime("%b %d, %Y"), "user_name": self.s.user_name,
                "last_run": self.last_run.isoformat() if self.last_run else "", "notes": self.notes,
                "has_data": bool(self.ds.accounts), "usage": self.usage, "injection_flags": len(self.guard.injection_flags),
                "connections": [{"id": "slack", "name": "Slack (shared channels, read-only)", "connected": bool(self.env.get("SLACK_TOKEN")) or self.demo,
                                 "detail": "Demo: saved channel files." if self.demo else ("Token saved in .env." if self.env.get("SLACK_TOKEN") else "Not connected.")},
                                {"id": "files", "name": "CSV / JSON import", "connected": bool(self.ds.accounts),
                                 "detail": f"{len(self.ds.accounts)} accounts, {len(self.ds.events)} messages loaded."}],
                "templates": sorted(p.name for p in (TOOL_DIR / "templates").glob("*.csv"))}

    def _row(self, r: AccountResult) -> dict:
        a = r.account
        n = self.narratives.get(a.id, {})
        return {"id": a.id, "name": a.name, "arr": a.arr, "csm": a.csm, "segment": a.segment, "score": r.score, "baseline": r.baseline,
                "change": r.change, "status": r.status, "trend": r.trend(), "renewal": a.renewal.isoformat() if a.renewal else "",
                "days_to_renewal": r.days_to_renewal, "alerts": len(r.alerts), "high_alerts": sum(1 for x in r.alerts if x.severity == "high"),
                "parts": {k: r.parts[k].health for k in PARTS}, "last_contact": r.last_contact.isoformat() if r.last_contact else "",
                "summary": n.get("summary", ""), "priority": r.priority, "top_play": r.plays[0]["name"] if r.plays else "",
                "single_threaded": any(x.kind == "single-threaded" for x in r.alerts)}

    def portfolio(self) -> dict:
        rows = [self._row(r) for r in self.results]
        total = sum(r["arr"] for r in rows)
        risk = sum(r["arr"] for r in rows if r["status"] == "At risk")
        watch = sum(r["arr"] for r in rows if r["status"] == "Watch")
        scored = [r["score"] for r in rows if r["score"] is not None]
        weeks = make_weeks(self.now().date(), WEEKS)
        trend = []
        for i in range(WEEKS - 1, -1, -1):
            vals = [(x.scores.get(i), x.account.arr or 1) for x in self.results if x.scores.get(i) is not None]
            trend.append(round(sum(v * w for v, w in vals) / sum(w for _, w in vals), 1) if vals else None)
        renewals = sorted((r for r in rows if r["days_to_renewal"] is not None and 0 <= r["days_to_renewal"] <= 90), key=lambda r: r["days_to_renewal"])
        digest = self._digest(rows)
        return {"as_of": self.now().strftime("%b %d, %Y"), "rows": rows, "digest": digest,
                "kpis": {"accounts": len(rows), "arr": total, "arr_at_risk": risk, "arr_watch": watch,
                         "avg_health": round(sum(scored) / len(scored), 1) if scored else None,
                         "at_risk": sum(1 for r in rows if r["status"] == "At risk"), "watch": sum(1 for r in rows if r["status"] == "Watch"),
                         "healthy": sum(1 for r in rows if r["status"] == "Healthy"),
                         "alerts": sum(r["alerts"] for r in rows), "renewals_90": len(renewals), "renewal_arr_90": sum(r["arr"] for r in renewals)},
                "trend": trend, "trend_labels": [w.label for w in reversed(weeks)], "renewals": renewals[:6],
                "csms": sorted({r["csm"] for r in rows if r["csm"]})}

    def _digest(self, rows: List[dict]) -> str:
        if not rows:
            return "No accounts loaded yet. Import your accounts to get started."
        bad = [r for r in rows if r["status"] == "At risk"]
        drops = [r for r in rows if (r["change"] or 0) <= -self.s.thresholds["drop_alert"]]
        ups = [r for r in rows if (r["change"] or 0) >= 8]
        parts = []
        if bad:
            parts.append(f"{len(bad)} account(s) at risk worth ${sum(r['arr'] for r in bad):,.0f} a year: " + ", ".join(r["name"] for r in bad) + ".")
        if drops:
            parts.append("Falling below their own normal: " + ", ".join(f"{r['name']} ({r['change']:+.0f})" for r in drops) + ".")
        if ups:
            parts.append("Recovering: " + ", ".join(f"{r['name']} ({r['change']:+.0f})" for r in ups) + ".")
        return " ".join(parts) or "Every account is at or above its own normal this week."

    def result(self, key: str) -> Optional[AccountResult]:
        a = self.ds.account(key)
        return next((r for r in self.results if a and r.account.id == a.id), None)

    def account(self, key: str) -> Optional[dict]:
        r = self.result(key)
        if r is None:
            return None
        a = r.account
        events = self.ds.events_of(a.id)
        n = self.narratives.get(a.id, {})
        contacts = {c.id: c for c in self.ds.contacts_of(a.id)}
        timeline = [dict(e.api(), tone=_tone_word(e)) for e in events]
        for t in self.ds.tickets:
            if t.account == a.id:
                timeline.append({"id": t.id, "kind": "ticket", "when": t.opened.isoformat(), "who": t.priority, "side": "client",
                                 "subject": t.title, "text": t.text or t.title, "status": "closed" if t.closed else "open",
                                 "closed": t.closed.isoformat() if t.closed else ""})
        for i in self.ds.invoices:
            if i.account == a.id:
                late = (i.paid or self.now().date()) > i.due
                timeline.append({"id": i.number, "kind": "invoice", "when": f"{(i.issued or i.due).isoformat()}T09:00:00+00:00", "who": "Finance",
                                 "side": "team", "subject": f"Invoice {i.number}: ${i.amount:,.0f}",
                                 "text": f"Due {i.due:%b %d}." + (f" Paid {i.paid:%b %d}." if i.paid else " Not paid yet."),
                                 "status": "paid" if i.paid else ("overdue" if late else "open")})
        timeline.sort(key=lambda x: x["when"], reverse=True)
        flagged = {w.split(" ")[-1] for w, _ in self.guard.injection_flags if w.startswith(a.name)}
        play_keys = {k: v for k, v in self.state.plays.items() if v.get("account") == a.id}
        draft = dict(n.get("draft") or {})
        to = contacts.get(draft.get("contact_id", ""))
        draft["to"] = f"{to.name} <{to.email}>" if to else ""
        return {"row": self._row(r), "summary": n.get("summary", ""), "by_claude": self.by_claude.get(a.id, False),
                "risks": [dict(x, when=(self.ds.event(x["event_id"]).when.strftime("%b %d") if self.ds.event(x["event_id"]) else ""),
                               who=(self.ds.event(x["event_id"]).who if self.ds.event(x["event_id"]) else "")) for x in n.get("risks", [])],
                "play_id": n.get("play_id", ""), "play_reason": n.get("play_reason", ""), "draft": draft,
                "parts": [{"id": k, "label": PART_LABELS[k], "health": r.parts[k].health, "reason": r.parts[k].reason, "evidence": r.parts[k].evidence,
                           "history": [r.weeks[i][k].health for i in range(WEEKS - 1, -1, -1)]} for k in PARTS],
                "people": [{"id": p.id, "name": p.name, "title": p.title, "role": p.role, "email": p.email, "touches_30": p.touches_30,
                            "touches_90": p.touches_90, "share": p.share, "last": p.last.isoformat() if p.last else "",
                            "days_since": (self.now() - p.last).days if p.last else None, "tone": p.tone, "leaving": p.leaving, "senior": p.senior}
                           for p in r.people],
                "alerts": [vars(x) for x in r.alerts], "plays": r.plays, "active_plays": play_keys, "timeline": timeline,
                "reply_hours": typical_reply_hours(events), "flagged_events": sorted(flagged), "domains": a.domains}

    def alerts(self) -> List[dict]:
        out = []
        for r in self.results:
            for x in r.alerts:
                out.append(dict(vars(x), account_name=r.account.name, arr=r.account.arr, score=r.score, status=r.status, csm=r.account.csm))
        order = {"high": 0, "medium": 1}
        return sorted(out, key=lambda x: (order[x["severity"]], -x["arr"]))

    # ------------------------------------------------------------------ plays

    def plays(self) -> dict:
        names = {r.account.id: r.account.name for r in self.results}
        active = []
        for key, p in self.state.plays.items():
            if p.get("account") not in names:
                continue
            active.append(dict(p, key=key, account_name=names[p["account"]], done_steps=sum(1 for x in p["steps"] if x["done"]),
                               total_steps=len(p["steps"])))
        started = {(p["account"], p["play"]) for p in self.state.plays.values()}
        suggested = [{"account": r.account.id, "account_name": r.account.name, "status": r.status, "score": r.score, "arr": r.account.arr, **pl}
                     for r in self.results for pl in r.plays[:1] if (r.account.id, pl["id"]) not in started]
        active.sort(key=lambda p: p.get("started", ""), reverse=True)
        return {"suggested": suggested, "active": active, "library": [{"id": k, **v} for k, v in PLAYS.items()]}

    def start_play(self, account: str, play_id: str) -> Tuple[bool, str]:
        r = self.result(account)
        if r is None:
            return False, "unknown account"
        if play_id not in PLAYS:
            return False, "unknown play"
        key = f"{r.account.id}:{play_id}"
        with self.state.lock:
            if key in self.state.plays and self.state.plays[key]["status"] == "active":
                return True, key
            today = self.now().date()
            self.state.plays[key] = {"account": r.account.id, "play": play_id, "name": PLAYS[play_id]["name"], "goal": PLAYS[play_id]["goal"],
                                     "status": "active", "started": today.isoformat(), "owner": r.account.csm,
                                     "steps": [{"text": s, "done": False, "due": (today + timedelta(days=3 * (i + 1))).isoformat()}
                                               for i, s in enumerate(PLAYS[play_id]["steps"])]}
            self.state.save()
        return True, key

    def _seed_demo_plays(self) -> None:
        """The demo opens with some plays already under way, as a real team's board would."""
        for acc, pid, done_steps, status, ago in (("kestrel", "billing-cleanup", 2, "active", 9), ("copperline", "multi-thread", 1, "active", 6),
                                                  ("ostrander", "recovery-plan", 4, "done", 60), ("marigold", "renewal-prep", 1, "dropped", 40)):
            start = self.now().date() - timedelta(days=ago)
            self.state.plays[f"{acc}:{pid}"] = {
                "account": acc, "play": pid, "name": PLAYS[pid]["name"], "goal": PLAYS[pid]["goal"], "status": status, "started": start.isoformat(),
                "owner": "", "steps": [{"text": t, "done": i < done_steps, "due": (start + timedelta(days=3 * (i + 1))).isoformat()}
                                       for i, t in enumerate(PLAYS[pid]["steps"])]}

    def set_step(self, key: str, step: int, done: bool) -> bool:
        with self.state.lock:
            p = self.state.plays.get(key)
            if not p or not (0 <= step < len(p["steps"])):
                return False
            p["steps"][step]["done"] = bool(done)
            if all(s["done"] for s in p["steps"]):
                p["status"] = "done"
            elif p["status"] == "done":
                p["status"] = "active"
            self.state.save()
        return True

    def close_play(self, key: str, status: str) -> bool:
        if status not in ("done", "dropped", "active"):
            return False
        with self.state.lock:
            if key not in self.state.plays:
                return False
            self.state.plays[key]["status"] = status
            self.state.save()
        return True

    # ------------------------------------------------------------------ Ask

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:500]
        if not question:
            return {"answer": "Ask a question about your accounts.", "citations": [], "mode": "none"}
        mode = self.ai_mode()
        if mode == "live":
            try:
                raw, trace, problems = ai.run_ask(self._engine(), self.ds, self.results, question, self.guard)
                if not problems:
                    return {"answer": raw["answer"], "citations": self._cites(raw["citations"]), "mode": "claude", "tool_calls": len(trace)}
                note = "Claude's answer failed the checks (" + problems[0] + "), so here is what the search found:"
            except Exception as exc:
                note = f"Claude could not answer ({type(exc).__name__}). Here is what the search found:"
            return self._search_answer(question, note)
        if mode == "saved":
            q = _qnorm(question)
            for item in self.saved().get("ask", []):
                if _qnorm(item["question"]) == q:
                    corpus = "\n".join(ai.facts_text(r) for r in self.results)
                    if not ai.ask_problems(item, self.ds, corpus):
                        return {"answer": item["answer"], "citations": self._cites(item["citations"]), "mode": "claude", "saved": True}
            ex = "; ".join(f'"{x["question"]}"' for x in self.saved().get("ask", [])[:3])
            return self._search_answer(question, f"This demo has saved Claude answers for a few questions (try {ex}). For anything else, here is what the search found:")
        return self._search_answer(question, "Claude is off, so here are the messages that match:")

    def _cites(self, ids: List[str]) -> List[dict]:
        names = {a.id: a.name for a in self.ds.accounts}
        out = []
        for i in ids:
            e = self.ds.event(i)
            if e:
                out.append({"id": e.id, "account": names.get(e.account, e.account), "account_id": e.account, "when": e.when.strftime("%b %d, %Y"),
                            "who": e.who, "text": e.text})
        return out

    def _search_answer(self, question: str, lead: str) -> dict:
        hits = ai.search(self.ds, question)[:6]
        return {"answer": lead if hits else lead.rstrip(":") + ": nothing matched.", "citations": self._cites([h["id"] for h in hits]), "mode": "search"}

    # ------------------------------------------------------------------ import and connect

    def import_files(self, files: Dict[str, str]) -> Tuple[bool, str]:
        """Saves uploaded CSV text (accounts, contacts, events, invoices, tickets) or one data.json into the data folder."""
        if self.demo:
            return False, "The demo's data is read-only. Run python3 run.py (without --demo) to import your own."
        allowed = {k + ".csv" for k in CSV_FILES} | {"data.json"}
        if not files or set(files) - allowed:
            return False, "Use only the exact file names from the templates, or data.json."
        if "data.json" in files and len(files) != 1:
            return False, "Import data.json separately from CSV files."
        folder = self.s.data_folder
        if folder.is_symlink() or any((folder / name).is_symlink() for name in allowed):
            return False, "Import destinations must not be symbolic links."
        try:
            with tempfile.TemporaryDirectory(prefix="account-health-import-") as tmp:
                candidate = Path(tmp)
                for name in allowed:
                    src = folder / name
                    if src.is_file():
                        shutil.copy2(src, candidate / name)
                if "data.json" in files:
                    raw = json.loads(files["data.json"])
                    if not isinstance(raw, dict) or not isinstance(raw.get("accounts"), list):
                        raise ValueError("data.json needs an accounts list")
                    ds = from_json(raw)
                else:
                    if (folder / "data.json").exists():
                        return False, "data.json is active. Move it out of the data folder before importing CSV files."
                    if "accounts.csv" not in files and not (candidate / "accounts.csv").is_file():
                        return False, "accounts.csv is required first."
                    for name, text in files.items():
                        import io
                        table = list(csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True))
                        need = CSV_FILES[name[:-4]][:2]
                        if not table or any(k not in [h.strip().lower() for h in table[0]] for k in need):
                            raise ValueError(name + " needs columns " + ", ".join(need))
                        if any(len(row) != len(table[0]) for row in table[1:] if row):
                            raise ValueError(name + " has a row that does not match its header")
                        (candidate / name).write_bytes(text.encode("utf-8"))
                    ds = from_csv_folder(candidate)
                    if ds.notes:
                        raise ValueError(ds.notes[0])
                for collection, key in ((ds.accounts, "id"), (ds.contacts, "id"), (ds.events, "id"), (ds.tickets, "id")):
                    ids = [getattr(item, key) for item in collection]
                    if len(ids) != len(set(ids)):
                        raise ValueError("Duplicate record IDs or account names")
                known = {a.id for a in ds.accounts}
                if any(item.account not in known for group in (ds.contacts, ds.events, ds.invoices, ds.tickets) for item in group):
                    raise ValueError("A record refers to an unknown account")
                # Validate the full candidate before replacing any category.
                score_all(ds, self.now(), self.s.weights, self.s.thresholds)
                folder.mkdir(parents=True, exist_ok=True)
                for name, text in files.items():
                    (folder / name).write_bytes(text.encode("utf-8"))
        except (ValueError, KeyError, TypeError, AttributeError, OSError, csv.Error) as exc:
            return False, "Import rejected: " + str(exc)
        return True, f"Imported {len(ds.accounts)} accounts. Refreshing."

    def connect_slack(self, token: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "Slack connections are disabled in demo mode."
        token = (token or "").strip()
        if not re.match(r"^xox[bp]-[A-Za-z0-9-]{10,}$", token):
            return False, "That does not look like a Slack token (they start with xoxb- or xoxp-)."
        try:
            detail = slack.test(token)
        except slack.SlackError as exc:
            return False, f"Slack did not accept the token: {exc}"
        save_secrets(first_run.env_file(TOOL_DIR), {"SLACK_TOKEN": token})
        self.env["SLACK_TOKEN"] = token
        return True, detail + " Saved to .env (readable only by you)."

    def disconnect_slack(self) -> Tuple[bool, str]:
        if self.demo:
            return False, "Slack connections are disabled in demo mode."
        save_secrets(first_run.env_file(TOOL_DIR), {"SLACK_TOKEN": ""})
        self.env.pop("SLACK_TOKEN", None)
        return True, "Disconnected. The token was removed from .env."

    # ------------------------------------------------------------------ summary file

    def write_latest(self) -> Path:
        p = self.portfolio()
        data = {"tool": "account-health", "generated_at": datetime.now(timezone.utc).isoformat(), "as_of": p["as_of"], "demo": self.demo,
                "ai": self.ai_mode(), "digest": p["digest"], "kpis": p["kpis"],
                "accounts": [{k: r[k] for k in ("id", "name", "score", "baseline", "change", "status", "arr", "days_to_renewal", "alerts", "top_play", "summary")}
                             for r in p["rows"]],
                "alerts": [{k: a[k] for k in ("account_name", "severity", "title", "detail")} for a in self.alerts()],
                "claude_usage": self.usage, "injection_flags": len(self.guard.injection_flags)}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path


def _qnorm(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", (q or "").lower()))


def _tone_word(e) -> str:
    from .scoring import tone

    if e.side != "client" or e.kind == "meeting":
        return ""
    t = tone(e.text)
    return "negative" if t <= -2 else "cool" if t < 0 else "positive" if t > 0 else ""
