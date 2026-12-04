"""The app: loads mail and accounts, runs the triage, keeps your local state (done, snoozed, reminders, edited drafts),
answers the web API and writes output/latest.json.

Local state only: marking a thread done or snoozed never touches your real mailbox.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai
from .claude_engine import GuardLog
from .config import APP_NAME, DEMO_DIR, MY_DATA, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .mail import Mail, gmail_fetch, gmail_needs, read_csv_text, read_mbox
from .env import save_private
from .triage import SPLITS, Analysis, analyse, load_accounts, splits_of


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def _iso(dt: Optional[datetime]) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else ""


class InboxApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, batch: bool = False, client=None, data_dir: Optional[Path] = None):
        self.demo = demo
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = env or {}
        self.no_ai = no_ai
        self.batch = batch
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = Path(data_dir) if data_dir else (DEMO_DIR if demo else MY_DATA)
        self.state_path = self.out_dir / ("state-demo.json" if demo else "state.json")
        self.state = self._load_state()
        self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")) if demo else {}
        self.writer: Optional[ai.Writer] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            self.writer = ai.Writer(key, self.s.model, cache_dir=self.out_dir / "cache", client=client)
        self.an: Optional[Analysis] = None
        self.triage: Dict[str, dict] = {}
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.sources: List[dict] = []
        self.refreshing = False
        self.last_refresh: Optional[datetime] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------------------ mode, clock, state

    def ai_mode(self) -> str:
        if self.writer is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        save_private(self.state_path, json.dumps(self.state, indent=1, ensure_ascii=False))

    def tstate(self, key: str) -> dict:
        return (self.state.get("threads") or {}).get(key) or {}

    # ------------------------------------------------------------------------------ loading

    def load_mail(self) -> List[Mail]:
        mails: List[Mail] = []
        self.sources = []
        folder = self.data_dir
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                try:
                    if p.suffix.lower() == ".mbox":
                        got = read_mbox(p)
                        mails += got
                        self.sources.append({"name": p.name, "kind": "mbox", "messages": len(got)})
                    elif p.suffix.lower() == ".csv" and p.name != "accounts.csv":
                        got, probs = read_csv_text(p.read_text(encoding="utf-8", errors="replace"), p.name)
                        mails += got
                        self.warnings += probs
                        self.sources.append({"name": p.name, "kind": "csv", "messages": len(got)})
                except Exception as exc:
                    self.warnings.append(f"Could not read {p.name}: {type(exc).__name__}: {exc}")
        if not self.demo and self.s.gmail:
            need = gmail_needs()
            if need:
                self.warnings.append(need)
            else:
                try:
                    got = gmail_fetch(TOOL_DIR, self.s.gmail_credentials, self.s.gmail_days)
                    mails += got
                    self.sources.append({"name": "Gmail (read-only)", "kind": "gmail", "messages": len(got)})
                except Exception as exc:
                    self.warnings.append(f"Gmail: {type(exc).__name__}: {exc}")
        return list({m.id: m for m in mails}.values())

    def refresh(self) -> None:
        with self._lock:
            self.refreshing = True
            try:
                self.warnings = []
                accounts, probs = load_accounts(self.data_dir / "accounts.json")
                self.warnings += probs
                if not accounts and not self.demo:
                    self.warnings.append("No accounts yet: copy templates/accounts_template.json to my_data/accounts.json and fill in your clients.")
                mails = self.load_mail()
                if not mails and not self.demo:
                    self.warnings.append("No mail yet: drop an .mbox export or a CSV into my_data/, import one in the app, or connect Gmail.")
                an = analyse(mails, accounts, self.s.team_domains, self.s.user_email, self.now(), self.s.follow_up_days)
                self.guard = GuardLog()
                for t in an.threads:
                    for m in t.msgs:
                        self.guard.scan(f"{t.subject} (from {m.sender})", f"{m.subject}\n{m.body}")
                self.triage = self._run_triage(an)
                self.an = an
                self.last_refresh = datetime.now(timezone.utc)
                self.write_latest()
            finally:
                self.refreshing = False

    def refresh_async(self) -> None:
        if self.refreshing:
            return
        threading.Thread(target=self.refresh, daemon=True).start()

    def _run_triage(self, an: Analysis) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        answers: Dict[str, object] = {}
        if self.writer is not None and an.threads:
            try:
                answers = self.writer.triage_all(an, batch=self.batch)
            except Exception as exc:
                self.warnings.append(f"Claude triage failed ({type(exc).__name__}: {exc}); using the rule-based triage.")
        elif self.ai_mode() == "saved":
            answers = {x["thread_id"]: x for x in self.saved.get("triage", [])}
        dropped = 0
        for t in an.threads:
            a = an.account(t.account) if t.account else None
            raw = answers.get(t.id)
            if isinstance(raw, dict):
                raw = {k: v for k, v in raw.items() if k != "thread_id"}
                if not ai.triage_problems(raw, t, a):
                    out[t.key] = {**raw, "by": "claude"}
                    continue
                dropped += 1
            elif isinstance(raw, Exception):
                dropped += 1
            out[t.key] = ai.rule_triage(t)
        if dropped:
            self.warnings.append(f"{dropped} Claude triage answer(s) failed the checks and were replaced by the rule-based triage.")
        return out

    # ------------------------------------------------------------------------------ API views

    def status(self) -> dict:
        usage = self.writer.engine.telemetry.summary() if self.writer else None
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.user_name, "now": _iso(self.now()),
                "refreshing": self.refreshing, "last_refresh": _iso(self.last_refresh), "sources": self.sources,
                "warnings": self.warnings, "gmail": {"enabled": self.s.gmail, "read_only": True},
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags], "claude_usage": usage}

    def _snoozed(self, key: str) -> bool:
        until = self.tstate(key).get("snooze_until")
        return bool(until) and until > _iso(self.now())

    def _row(self, t, accounts) -> dict:
        st = self.tstate(t.key)
        tri = self.triage.get(t.key) or {}
        last_client = next((m for m in reversed(t.msgs) if m.side == "client"), None)
        who = (last_client or t.last)
        a = accounts.get(t.account)
        return {"key": t.key, "id": t.id, "subject": t.subject, "account": t.account, "kind": t.kind,
                "account_risk": a.risk if a else "", "from": who.sender, "from_addr": who.addr, "last_when": _iso(t.last.when),
                "last_side": t.last_side, "count": len(t.msgs), "snippet": t.last.body[:160], "score": t.score, "bucket": t.bucket,
                "reasons": t.reasons, "needs_reply": t.needs_reply, "waiting_days": t.waiting_days, "follow_up": t.follow_up,
                "signals": t.signals, "scope_flags": len([f for f in t.scope if f["verdict"] != "in scope"]),
                "promises_overdue": len([p for p in t.promises if p["status"] == "overdue"]), "suspicious": t.suspicious,
                "summary": tri.get("summary", ""), "category": tri.get("category", ""), "triage_by": tri.get("by", ""),
                "done": bool(st.get("done")), "snoozed": self._snoozed(t.key), "snooze_until": st.get("snooze_until", ""),
                "remind": bool(st.get("remind")), "has_draft": t.key in (self.state.get("drafts") or {}),
                "splits": splits_of(t, accounts)}

    def inbox(self) -> dict:
        if self.an is None:
            return {"ready": False, "splits": [], "threads": [], "accounts": []}
        accounts = {a.name: a for a in self.an.accounts}
        rows = [self._row(t, accounts) for t in self.an.threads]
        counts = []
        for sid, label in SPLITS:
            live = [r for r in rows if sid in r["splits"] and not r["done"] and not r["snoozed"]]
            counts.append({"id": sid, "label": label, "count": len(live)})
        counts.append({"id": "snoozed", "label": "Snoozed", "count": sum(1 for r in rows if r["snoozed"] and not r["done"])})
        counts.append({"id": "done", "label": "Done", "count": sum(1 for r in rows if r["done"])})
        accts = []
        for a in sorted(self.an.accounts, key=lambda a: ({"Red": 0, "Amber": 1, "Green": 2}.get(a.risk, 3), a.name)):
            open_n = sum(1 for r in rows if r["account"] == a.name and not r["done"] and r["kind"] in ("client", "prospect") and r["needs_reply"])
            accts.append({"name": a.name, "kind": a.kind, "risk": a.risk, "risk_score": a.risk_score, "risk_reasons": a.risk_reasons,
                          "open": open_n, "project": a.project.get("name", ""), "status": a.project.get("status", "")})
        open_rows = [r for r in rows if not r["done"] and not r["snoozed"]]
        headline = {"needs_reply": sum(1 for r in open_rows if r["needs_reply"]),
                    "urgent": sum(1 for r in open_rows if r["bucket"] == "urgent"),
                    "scope_flags": sum(r["scope_flags"] for r in rows),
                    "given_away": sum(1 for t in self.an.threads for f in t.scope if f["given_away"]),
                    "promises_overdue": sum(r["promises_overdue"] for r in rows),
                    "follow_ups": sum(1 for r in open_rows if "follow_ups" in r["splits"]),
                    "suspicious": sum(1 for r in rows if r["suspicious"])}
        return {"ready": True, "now": _iso(self.now()), "splits": counts, "threads": rows, "accounts": accts, "headline": headline,
                "ai": self.ai_mode()}

    def thread(self, key: str) -> Optional[dict]:
        if self.an is None:
            return None
        t = self.an.thread(key)
        if t is None:
            return None
        accounts = {a.name: a for a in self.an.accounts}
        a = accounts.get(t.account)
        row = self._row(t, accounts)
        row.update({
            "messages": [{"id": m.id, "sender": m.sender, "addr": m.addr, "to": m.to, "when": _iso(m.when), "side": m.side, "body": m.body,
                          "url": m.url if m.url.startswith("https://") else ""} for m in t.msgs],
            "triage": self.triage.get(t.key) or {}, "scope": t.scope, "promises": t.promises, "injection": t.injection,
            "account_info": ({"name": a.name, "kind": a.kind, "risk": a.risk, "risk_score": a.risk_score, "risk_reasons": a.risk_reasons,
                              "project": a.project, "sow": a.sow, "tickets": a.tickets, "contacts": a.contacts, "lead": a.lead,
                              "monthly_value": a.monthly_value} if a else None),
            "draft": (self.state.get("drafts") or {}).get(t.key)})
        return row

    # ------------------------------------------------------------------------------ actions

    def set_state(self, key: str, action: str, until: str = "") -> Tuple[bool, str]:
        if self.an is None or self.an.thread(key) is None:
            return False, "unknown thread"
        t = self.an.thread(key)
        threads = self.state.setdefault("threads", {})
        st = threads.setdefault(t.key, {})
        now = self.now()
        if action == "done":
            st["done"] = True
        elif action == "undone":
            st.pop("done", None)
        elif action == "snooze":
            presets = {"later": now + timedelta(hours=4), "tomorrow": (now + timedelta(days=1)).replace(hour=9, minute=0),
                       "monday": (now + timedelta(days=(7 - now.weekday()) or 7)).replace(hour=9, minute=0),
                       "next_week": (now + timedelta(days=7)).replace(hour=9, minute=0)}
            if until in presets:
                when = presets[until]
            else:
                try:
                    when = datetime.fromisoformat(until.replace("Z", "+00:00"))
                    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
                except ValueError:
                    return False, "until must be later, tomorrow, monday, next_week or an ISO date-time"
            st["snooze_until"] = _iso(when)
        elif action == "unsnooze":
            st.pop("snooze_until", None)
        elif action == "remind":
            st["remind"] = True
        elif action == "unremind":
            st.pop("remind", None)
        else:
            return False, "unknown action"
        self._save_state()
        self.write_latest()
        return True, ""

    def draft(self, key: str, regenerate: bool = False) -> Optional[dict]:
        if self.an is None:
            return None
        t = self.an.thread(key)
        if t is None:
            return None
        drafts = self.state.setdefault("drafts", {})
        if t.key in drafts and not regenerate:
            return drafts[t.key]
        out: Optional[dict] = None
        notes: List[str] = []
        if self.writer is not None:
            try:
                raw, trace, problems = self.writer.draft(t, self.an, self.s.user_name)
                if not problems:
                    out = {**raw, "mode": "claude", "trace": [{"tool": x["tool"], "input": x["input"]} for x in trace]}
                else:
                    notes.append("Claude's draft failed the checks twice (" + "; ".join(problems[:3]) + "), so a plain draft is shown.")
            except Exception as exc:
                notes.append(f"Claude could not draft this ({type(exc).__name__}: {exc}); a plain draft is shown.")
        elif self.ai_mode() == "saved":
            raw = (self.saved.get("drafts") or {}).get(t.id)
            if raw and not ai.draft_problems(raw, t, self.an, self.s.user_name):
                out = {**raw, "mode": "saved"}
            elif raw:
                notes.append("The saved draft failed the checks, so a plain draft is shown.")
            else:
                notes.append("No saved Claude draft for this thread in the demo; add an API key for live drafts. This is the plain draft.")
        if out is None:
            out = ai.template_draft(t, self.an, self.s.user_name)
        out["notes"] = notes
        out["sent"] = False
        drafts[t.key] = out
        self._save_state()
        return out

    def save_draft(self, key: str, subject: str, body: str) -> bool:
        if self.an is None or self.an.thread(key) is None:
            return False
        t = self.an.thread(key)
        drafts = self.state.setdefault("drafts", {})
        cur = drafts.get(t.key) or {"mode": "yours", "facts": []}
        cur.update({"subject": subject[:300], "body": body[:20000], "edited": True, "sent": False})
        drafts[t.key] = cur
        self._save_state()
        return True

    def import_text(self, name: str, text: str) -> Tuple[bool, str]:
        """Saves an imported .mbox or .csv into my_data/ (never in the demo), then re-reads everything."""
        if self.demo:
            return False, "Import is off in the demo. Run without --demo to use your own mail."
        if self.refreshing:
            return False, "Mail is refreshing. Try the import again when it finishes."
        import re as _re
        safe = _re.sub(r"[^A-Za-z0-9._-]", "_", Path(name or "import").name)[:80]
        if not safe.lower().endswith((".mbox", ".csv")):
            return False, "Import a .mbox export or a CSV in the template's format."
        if safe.lower().endswith(".csv"):
            try:
                got, probs = read_csv_text(text, safe)
            except Exception:
                return False, "Could not read this CSV. Use the message template and check the file format."
            if probs or not got:
                return False, probs[0] if probs else "No messages found. Check the CSV template."
        self.data_dir.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.TemporaryDirectory(prefix="inbox-import-") as tmp:
            candidate = Path(tmp) / safe
            save_private(candidate, text)
            if safe.lower().endswith(".mbox") and not read_mbox(candidate):
                return False, "No readable messages found. Choose an mbox export with dated messages."
        target = self.data_dir / safe
        if target.is_symlink():
            return False, "Choose a different file name."
        if target.exists():
            return False, "A file with that name already exists. Rename the export before importing."
        save_private(target, text)
        self.refresh()
        return True, f"Imported {safe}."

    # ------------------------------------------------------------------------------ output

    def write_latest(self) -> None:
        if self.an is None:
            return
        inbox = self.inbox()
        top = [{k: r[k] for k in ("key", "subject", "account", "from", "bucket", "score", "summary", "category", "reasons", "follow_up")}
               for r in inbox["threads"] if r["needs_reply"] and not r["done"]][:10]
        scope = [{"thread": t.subject, "account": t.account, **{k: f[k] for k in ("verdict", "clause", "quote", "asked_by", "asked_on", "response", "given_away")}}
                 for t in self.an.threads for f in t.scope if f["verdict"] != "in scope"]
        promises = [{"thread": t.subject, "account": t.account, **{k: p[k] for k in ("text", "who", "made_on", "due", "status")}}
                    for t in self.an.threads for p in t.promises if p["status"] != "kept"]
        data = {"tool": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "generated_at": _iso(self.now()), "headline": inbox["headline"],
                "splits": inbox["splits"], "accounts": inbox["accounts"], "top_threads": top, "scope_creep": scope, "promises": promises,
                "follow_ups": [{k: r[k] for k in ("key", "subject", "account", "follow_up")} for r in inbox["threads"] if "follow_ups" in r["splits"]],
                "claude_usage": self.writer.engine.telemetry.summary() if self.writer else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags], "warnings": self.warnings}
        save_private(self.out_dir / "latest.json", json.dumps(data, indent=1, ensure_ascii=False))
