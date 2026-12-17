"""The app: loads tickets, accounts, team and macros; runs triage, scope checks and SLA clocks; keeps your local
changes (status, assignee, priority, notes, replies you logged, drafts); answers the web API; writes output/latest.json.

Everything you change here is local. Nothing is sent to clients and no other system is changed.
"""
from __future__ import annotations

import json
import tempfile
from collections import Counter
from copy import deepcopy
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai
from .claude_engine import GuardLog
from .config import APP_NAME, DEMO_DIR, MY_DATA, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .mail import gmail_fetch, gmail_needs, read_mbox
from .scope import load_accounts
from .tickets import PRIORITIES, SLA_DEFAULT, STATUSES, Msg, Ticket, from_csv, from_json, from_mail, link_accounts, rule_triage, sla

VIEWS = [("triage", "Needs triage"), ("unassigned", "Unassigned"), ("urgent", "Urgent (P1/P2)"), ("sla", "SLA at risk"),
         ("scope", "Scope review"), ("pending", "Waiting on client"), ("open", "All open"), ("solved", "Solved")]


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def _iso(d: Optional[datetime]) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d else ""


class DeskApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, batch: bool = False, client=None, data_dir: Optional[Path] = None):
        self.demo = demo
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = {} if demo else (env or {})
        self.no_ai = no_ai
        self.batch = batch
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = Path(data_dir) if data_dir else (DEMO_DIR if demo else MY_DATA)
        self.state_path = self.out_dir / ("desk-demo.json" if demo else "desk.json")
        try:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.state = {}
        if not isinstance(self.state, dict) or not isinstance(self.state.get("tickets", {}), dict):
            raise ValueError("Invalid desk state. Back up and repair the local desk file before starting.")
        self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")) if demo else {}
        self.writer: Optional[ai.Writer] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (key and anthropic_installed())):
            self.writer = ai.Writer(key, self.s.model, cache_dir=self.out_dir / "cache", client=client)
        self.tickets: List[Ticket] = []
        self.accounts: Dict[str, object] = {}
        self.team: dict = {}
        self.macros: List[dict] = []
        self.triage: Dict[str, dict] = {}
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.refreshing = False
        self._lock = threading.RLock()

    def ai_mode(self) -> str:
        if self.writer is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def _save(self) -> None:
        with tempfile.NamedTemporaryFile(dir=self.out_dir, delete=False) as f:
            f.write(json.dumps(self.state, indent=1, ensure_ascii=False).encode("utf-8"))
        Path(f.name).replace(self.state_path)

    def _json(self, name: str, default):
        for folder in (self.data_dir, DEMO_DIR if name in ("macros.json",) else None):
            if folder and (folder / name).is_file():
                try:
                    data = json.loads((folder / name).read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("expected an object")
                    return data
                except ValueError as exc:
                    self.warnings.append(f"{name} is not valid JSON ({exc}).")
        return default

    # ------------------------------------------------------------------------------ loading

    def refresh(self) -> None:
        with self._lock:
            self.refreshing = True
            try:
                self._refresh()
            finally:
                self.refreshing = False

    def refresh_async(self) -> None:
        if not self.refreshing:
            threading.Thread(target=self.refresh, daemon=True).start()

    def _refresh(self) -> None:
        self.warnings = []
        accts, probs = load_accounts(self.data_dir / "accounts.json")
        self.warnings += probs
        self.accounts = {a.name: a for a in accts}
        self.team = self._json("team.json", {})
        agents, teams = self.team.get("agents", []), self.team.get("teams", {})
        if (not isinstance(agents, list) or not isinstance(teams, dict)
                or any(not isinstance(a, dict) or not isinstance(a.get("name"), str)
                       or not isinstance(a.get("email", ""), str) for a in agents)
                or any(not isinstance(name, str) for name in teams.values())):
            self.warnings.append("Invalid team roster. Check team.json against the template.")
            self.team = {}
        hours, policy = self.team.get("business_hours", {}), self.team.get("sla", {})
        days = hours.get("days", list(range(5))) if isinstance(hours, dict) else None
        if (not isinstance(days, list) or not days or any(day not in range(7) for day in days)
                or not all(isinstance(hours.get(k, 0), int) for k in ("start", "end"))
                or not 0 <= hours.get("start", 9) < hours.get("end", 17) <= 23):
            self.warnings.append("Invalid business hours. Using weekdays 09:00 to 17:00 UTC.")
            self.team.pop("business_hours", None)
        if not isinstance(policy, dict) or any(
                not isinstance(limits, dict) or any(not isinstance(limits.get(k), (float, int))
                    or not 0 < limits[k] <= 8760 for k in ("first_response_hours", "resolution_hours"))
                for limits in policy.values()):
            self.warnings.append("Invalid SLA settings. Using default targets.")
            self.team.pop("sla", None)
        macros = self._json("macros.json", {"macros": []}).get("macros", [])
        self.macros = [m for m in macros if isinstance(m, dict) and all(isinstance(m.get(k), str)
                       for k in ("id", "name", "body"))] if isinstance(macros, list) else []
        if macros != self.macros:
            self.warnings.append("Skipped invalid macros. Check macros.json against the template.")
        tickets: List[Ticket] = []
        if (self.data_dir / "tickets.json").is_file():
            raw = self._json("tickets.json", {}).get("tickets", [])
            if not isinstance(raw, list):
                self.warnings.append("tickets.json needs a tickets list.")
                raw = []
            for n, item in enumerate(raw, 1):
                try:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), (str, int)):
                        raise ValueError
                    tid = str(item["id"]).strip()
                    if tid in ("", ".", "..") or not item.get("messages"):
                        raise ValueError
                    if (any(not isinstance(item.get(k, ""), str) for k in ("subject", "assignee", "channel"))
                            or any(not isinstance(m.get("from_name", ""), str) for m in item["messages"])):
                        raise ValueError
                    if any(not isinstance(m.get(k), str) or not m[k].strip()
                           for m in item["messages"] for k in ("from_email", "when", "body")):
                        raise ValueError
                    tickets += from_json({"tickets": [{**item, "id": tid}]})
                except (AttributeError, KeyError, TypeError, ValueError):
                    self.warnings.append(f"tickets.json entry {n} has invalid ticket or message fields.")
        if self.data_dir.is_dir():
            for p in sorted(self.data_dir.iterdir()):
                try:
                    if p.suffix.lower() == ".csv":
                        got, probs = from_csv(p.read_text(encoding="utf-8", errors="replace"), p.name)
                        tickets += got
                        self.warnings += probs
                    elif p.suffix.lower() == ".mbox":
                        tickets += from_mail(read_mbox(p))
                except Exception as exc:
                    self.warnings.append(f"Could not read {p.name}: {type(exc).__name__}: {exc}")
        if not self.demo and self.s.gmail:
            need = gmail_needs()
            if need:
                self.warnings.append(need)
            else:
                try:
                    tickets += from_mail(gmail_fetch(TOOL_DIR, self.s.gmail_credentials, self.s.gmail_days))
                except Exception as exc:
                    self.warnings.append(f"Gmail: {type(exc).__name__}: {exc}")
        if not tickets and not self.demo:
            self.warnings.append("No tickets yet: drop tickets.csv (see templates/) or a support mailbox .mbox into my_data/, or connect Gmail.")
        counts = Counter(t.id for t in tickets)
        for tid, count in counts.items():
            if count > 1:
                self.warnings.append(f"Duplicate ticket ID {tid}. Skipped all copies. Use unique IDs across sources.")
        tickets = [t for t in tickets if counts[t.id] == 1]
        domains = self.s.team_domains or sorted({a["email"].split("@")[1] for a in self.team.get("agents", []) if "@" in a.get("email", "")})
        # local changes: replies you logged and internal notes become part of the ticket
        for t in tickets:
            st = (self.state.get("tickets") or {}).get(t.id) or {}
            for m in st.get("log", []):
                t.msgs.append(Msg(m["sender"], m.get("addr", ""), datetime.fromisoformat(m["when"].replace("Z", "+00:00")), m["body"], m["side"]))
            t.msgs.sort(key=lambda m: m.when)
            t.status = st.get("status", t.status)
            t.assignee = st.get("assignee", t.assignee)
            if st.get("solved_at"):
                t.solved_at = datetime.fromisoformat(st["solved_at"].replace("Z", "+00:00"))
        link_accounts(tickets, list(self.accounts.values()), domains)
        self.guard = GuardLog()
        for t in tickets:
            for m in t.msgs:
                if m.side == "client":
                    self.guard.scan(f"ticket {t.id} ({t.requester})", m.body)
        self.tickets = sorted(tickets, key=lambda t: t.created, reverse=True)
        self.triage = self._run_triage()
        self.write_latest()

    def _run_triage(self) -> Dict[str, dict]:
        teams = dict(self.team.get("teams") or {})
        answers: Dict[str, object] = {}
        if self.writer is not None and self.tickets:
            try:
                answers = self.writer.triage_all(self.tickets, self.accounts, self.batch)
            except Exception as exc:
                self.warnings.append(f"Claude triage failed ({type(exc).__name__}: {exc}); using the rule-based triage.")
        elif self.ai_mode() == "saved":
            answers = dict(self.saved.get("triage") or {})
        out, dropped = {}, 0
        for t in self.tickets:
            rules = rule_triage(t, self.accounts, teams)
            raw = answers.get(t.id)
            if isinstance(raw, dict) and not ai.triage_problems(raw, t, self.accounts.get(t.account)):
                out[t.id] = {**raw, "assignee": teams.get(raw["team"], ""), "by": "claude", "rules": rules}
            else:
                if raw is not None:
                    dropped += 1
                out[t.id] = {**rules, "rules": dict(rules)}
        if dropped:
            self.warnings.append(f"{dropped} Claude triage answer(s) failed the checks and were replaced by the rule-based triage.")
        return out

    # ------------------------------------------------------------------------------ views

    def ticket_obj(self, tid: str) -> Optional[Ticket]:
        return next((t for t in self.tickets if t.id == tid), None)

    def effective(self, t: Ticket) -> Tuple[str, str]:
        st = (self.state.get("tickets") or {}).get(t.id) or {}
        tri = self.triage.get(t.id) or {}
        return st.get("priority") or tri.get("priority", "P3"), t.assignee or ""

    def row(self, t: Ticket) -> dict:
        tri = self.triage.get(t.id) or {}
        pri, assignee = self.effective(t)
        clocks = sla(t, pri, self.now(), self.team.get("sla") or SLA_DEFAULT, self.team.get("business_hours") or {})
        live = [c for c in (clocks["first_response"], clocks["resolution"]) if not c["done"] and c["state"] != "paused"] if t.status != "solved" else []
        worst = min(live, key=lambda c: c["left_min"]) if live else None
        risky = [f for f in t.scope if f["verdict"] != "in scope"]
        views = []
        if t.status != "solved":
            views.append("open")
            if t.status == "new":
                views.append("triage")
            if not assignee:
                views.append("unassigned")
            if pri in ("P1", "P2"):
                views.append("urgent")
            if worst and worst["state"] in ("breached", "at risk"):
                views.append("sla")
            if risky:
                views.append("scope")
            if t.status == "pending":
                views.append("pending")
        else:
            views.append("solved")
        a = self.accounts.get(t.account)
        return {"id": t.id, "subject": t.subject, "status": t.status, "channel": t.channel, "requester": t.requester, "requester_email": t.requester_email,
                "account": t.account, "tier": getattr(a, "tier", "") if a else "", "created": _iso(t.created), "updated": _iso(t.msgs[-1].when),
                "priority": pri, "type": tri.get("type", ""), "team": tri.get("team", ""), "suggested_assignee": tri.get("assignee", ""),
                "assignee": assignee, "summary": tri.get("summary", ""), "triage_by": tri.get("by", ""), "sla": clocks,
                "sla_next": worst, "scope_flags": len(risky), "suspicious": bool(t.injection) or tri.get("type") == "spam",
                "count": len([m for m in t.msgs if m.side != "note"]), "views": views}

    def queue(self) -> dict:
        rows = [self.row(t) for t in self.tickets]
        order = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
        rows.sort(key=lambda r: (r["status"] == "solved", order.get(r["priority"], 9), (r["sla_next"] or {}).get("left_min", 10 ** 6)))
        counts = [{"id": v, "label": label, "count": sum(1 for r in rows if v in r["views"])} for v, label in VIEWS]
        open_rows = [r for r in rows if r["status"] != "solved"]
        headline = {"open": len(open_rows), "new": sum(1 for r in open_rows if r["status"] == "new"),
                    "breached": sum(1 for r in open_rows if (r["sla_next"] or {}).get("state") == "breached"),
                    "at_risk": sum(1 for r in open_rows if (r["sla_next"] or {}).get("state") == "at risk"),
                    "scope_flags": sum(1 for r in open_rows if r["scope_flags"]), "p1": sum(1 for r in open_rows if r["priority"] == "P1"),
                    "suspicious": sum(1 for r in rows if r["suspicious"])}
        return {"now": _iso(self.now()), "views": counts, "tickets": rows, "headline": headline,
                "agents": [a["name"] for a in self.team.get("agents", [])], "ai": self.ai_mode()}

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.user_name, "now": _iso(self.now()),
                "refreshing": self.refreshing, "warnings": self.warnings, "macros": [{"id": m["id"], "name": m["name"]} for m in self.macros],
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags],
                "claude_usage": self.writer.engine.telemetry.summary() if self.writer else None}

    def ticket(self, tid: str) -> Optional[dict]:
        t = self.ticket_obj(tid)
        if t is None:
            return None
        a = self.accounts.get(t.account)
        out = self.row(t)
        st = (self.state.get("tickets") or {}).get(t.id) or {}
        out.update({"messages": [{"sender": m.sender, "addr": m.addr, "when": _iso(m.when), "side": m.side, "body": m.body} for m in t.msgs],
                    "triage": self.triage.get(t.id), "scope": t.scope, "injection": t.injection, "draft": st.get("draft"),
                    "account_info": ({"name": a.name, "tier": a.tier, "lead": a.lead, "monthly_value": a.monthly_value, "project": a.project, "sow": a.sow,
                                      "contacts": a.contacts, "open_tickets": [r["id"] for r in (self.row(x) for x in self.tickets if x.account == a.name and x.status != "solved")]}
                                     if a else None)})
        return out

    # ------------------------------------------------------------------------------ actions (local only)

    def _st(self, tid: str) -> dict:
        return self.state.setdefault("tickets", {}).setdefault(tid, {})

    def update(self, tid: str, body: dict) -> Tuple[bool, str]:
        with self._lock:
            return self._update(tid, body)

    def _update(self, tid: str, body: dict) -> Tuple[bool, str]:
        t = self.ticket_obj(tid)
        if t is None:
            return False, "unknown ticket"
        st = deepcopy(self.state.get("tickets", {}).get(tid, {}))
        if "status" in body:
            if body["status"] not in STATUSES:
                return False, f"status must be one of {', '.join(STATUSES)}"
            st["status"] = body["status"]
            if body["status"] == "solved" and t.status != "solved":
                st["solved_at"] = _iso(self.now())
            elif body["status"] != "solved":
                st.pop("solved_at", None)
        if "assignee" in body:
            names = [a["name"] for a in self.team.get("agents", [])]
            if body["assignee"] and body["assignee"] not in names:
                return False, "unknown agent"
            st["assignee"] = body["assignee"]
        if "priority" in body:
            if body["priority"] not in PRIORITIES:
                return False, "priority must be P1, P2, P3 or P4"
            st["priority"] = body["priority"]
        if body.get("apply_triage"):
            tri = self.triage.get(tid) or {}
            st["assignee"] = tri.get("assignee", "")
            if t.status == "new" and st.get("status", "new") == "new":
                st["status"] = "open"
        log_start = len(st.get("log", []))
        for kind in ("note", "reply"):
            text = body.get(kind)
            if isinstance(text, str) and text.strip():
                agent = body.get("agent") or self.s.user_name or "You"
                st.setdefault("log", []).append({"sender": agent, "addr": "", "when": _iso(self.now()), "body": text.strip()[:20000],
                                                 "side": "note" if kind == "note" else "team"})
                if kind == "reply" and st.get("status", t.status) == "new":
                    st["status"] = "open"
        # Local changes must not trigger another Gmail download or paid triage pass.
        self.state.setdefault("tickets", {})[tid] = st
        self._save()
        t.status = st.get("status", t.status)
        t.assignee = st.get("assignee", t.assignee)
        t.solved_at = datetime.fromisoformat(st["solved_at"].replace("Z", "+00:00")) if st.get("solved_at") else None
        for m in st.get("log", [])[log_start:]:
            t.msgs.append(Msg(m["sender"], "", datetime.fromisoformat(m["when"].replace("Z", "+00:00")), m["body"], m["side"]))
        t.msgs.sort(key=lambda m: m.when)
        self.write_latest()
        return True, ""

    def draft(self, tid: str, macro: str = "") -> Optional[dict]:
        with self._lock:
            return self._draft(tid, macro)

    def _draft(self, tid: str, macro: str) -> Optional[dict]:
        t = self.ticket_obj(tid)
        if t is None:
            return None
        a = self.accounts.get(t.account)
        tri = self.triage.get(tid) or {}
        agent = (self.s.user_name or "The team")
        pri, owner = self.effective(t)
        tri = {**tri, "priority": pri, "assignee": owner}
        targets = self.team.get("sla", {}).get(pri) or SLA_DEFAULT[pri]
        info = {"hours": targets["first_response_hours"]}
        out: Optional[dict] = None
        notes: List[str] = []
        if macro:
            m = next((x for x in self.macros if x["id"] == macro), None)
            if m is None:
                return None
            out = {"body": ai.fill_macro(m["body"], t, a, agent, tri, info), "mode": "macro", "macro": m["name"]}
        elif self.writer is not None:
            try:
                body, problems = self.writer.draft(t, a, agent)
                if not problems:
                    out = {"body": body, "mode": "claude"}
                else:
                    notes.append("Claude's draft failed the checks twice (" + "; ".join(problems[:2]) + "); a macro is shown instead.")
            except Exception as exc:
                notes.append(f"Claude could not draft this ({type(exc).__name__}: {exc}); a macro is shown instead.")
        elif self.ai_mode() == "saved":
            body = (self.saved.get("drafts") or {}).get(tid)
            if body and not ai.draft_problems(body, t, a, agent):
                out = {"body": body, "mode": "saved"}
            else:
                notes.append("No saved Claude draft for this ticket in the demo, so the best-fitting macro is shown. Live drafts require leaving demo mode.")
        if out is None:
            risky = any(f["verdict"] in ("out of scope", "over limit") for f in t.scope)
            mid = "change" if risky else "ack"
            m = next((x for x in self.macros if x["id"] == mid), None) or (self.macros[0] if self.macros else {"body": "Hi {{requester.first}},\n\nThanks, we're on it.\n\n{{agent.name}}", "name": "Acknowledge"})
            out = {"body": ai.fill_macro(m["body"], t, a, agent, tri, info), "mode": "macro", "macro": m.get("name", "")}
        out.update({"notes": notes, "sent": False})
        self._st(tid)["draft"] = out
        self._save()
        return out

    # ------------------------------------------------------------------------------ output

    def write_latest(self) -> None:
        q = self.queue()
        data = {"tool": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "generated_at": q["now"], "headline": q["headline"], "views": q["views"],
                "tickets": [{k: r[k] for k in ("id", "subject", "account", "requester", "status", "priority", "type", "team", "assignee", "summary", "scope_flags")}
                            | {"sla": (r["sla_next"] or {}).get("state", "solved" if r["status"] == "solved" else "")} for r in q["tickets"]],
                "scope_creep": [{"ticket": t.id, "account": t.account, **{k: f[k] for k in ("verdict", "clause", "quote", "asked_by")}}
                                for t in self.tickets for f in t.scope if f["verdict"] != "in scope"],
                "claude_usage": self.writer.engine.telemetry.summary() if self.writer else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags], "warnings": self.warnings}
        (self.out_dir / ("latest-demo.json" if self.demo else "latest.json")).write_bytes(json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
