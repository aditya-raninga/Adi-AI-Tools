"""Project Concierge's engine: loads the workspace (clients, projects, records), answers client chats through the brain,
keeps conversations and the escalation queue in a local file, works out the admin numbers, and serves the web app's API.

Optional Claude and Jira connections use external services. A project manager's reply typed in the admin view is stored locally and
shown in that client's widget; escalations are a local queue."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import brain, jira
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_NOW, MODEL_PRICES, Settings, demo_settings, load_settings, output_dir

KEY = "ANTHROPIC_API_KEY"
SUGGESTIONS = ["Where is my project?", "When is the next milestone?", "Do we have any unpaid invoices?", "Which tickets are waiting for us?"]
PM_REPLIES = {
    "New change request": "Thanks! I've scoped this and sent you an estimate by email; nothing changes until you approve it.",
    "Question about price or terms": "Thanks for asking. I'll go through the options with you on our next call.",
    "Client asked for a person / sounded unhappy": "I'm sorry for the trouble. I've called you to talk it through and I'll send a written plan today.",
    "Assistant could not answer (knowledge gap)": "Good question. Here's the answer, and we've added it to the help articles.",
}


def anthropic_installed() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("anthropic") is not None
    except Exception:
        return False


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def write_json(path: Path, data) -> None:
    """Replace the file only once a complete private copy is on disk."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
    Path(tmp.name).replace(path)


def check_ids(ws: dict) -> None:
    """Ambiguous IDs can route a question or a citation to the wrong record."""
    users, clients, records = set(), set(), set()

    def add(row, seen, kind):
        key = row.get("id")
        if not isinstance(key, str) or not key.strip() or key.casefold() in seen:
            raise ValueError(f"Missing or duplicate {kind} ID in workspace")
        seen.add(key.casefold())

    for row in ws.get("faq", []):
        add(row, records, "record")
    for client in ws.get("clients", []):
        add(client, clients, "client")
        add(client["project"], records, "record")
        for user in client.get("users", []):
            add(user, users, "user")
            if not re.fullmatch(r"[A-Za-z0-9_-]+", user["id"]):
                raise ValueError("Use letters, digits, _ or - for portal user IDs")
        for key in ("milestones", "tickets", "invoices", "meetings", "updates", "kb"):
            for row in client.get(key, []):
                add(row, records, "record")


class App:
    def __init__(self, demo: bool = False, no_ai: bool = False, env: Optional[dict] = None, settings_path: Optional[Path] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo, self.no_ai, self.env, self.client = demo, no_ai, {} if demo else dict(env or {}), client
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or Path("settings.ini"))
        self.port = self.s.port
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.files_dir = self.out_dir / "files"
        self.store = self.out_dir / ("conversations-demo.json" if demo else "conversations.json")
        self.ws: dict = {"agency": self.s.agency, "pms": {}, "faq": [], "clients": []}
        self.convs: List[dict] = []
        self.warnings: List[str] = []
        self.guard = GuardLog()
        self.engine: Optional[Engine] = None
        self.saved: Dict[str, dict] = {}
        self.lock = threading.RLock()
        self.generated_at = ""
        self._seeding = False

    # ------------------------------------------------------------------ setup

    def now(self) -> datetime:
        return DEMO_NOW if self.demo else datetime.now(timezone.utc)

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.client is not None or self.env.get(KEY):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache", client=self.client)
        return self.engine

    def check_lines(self) -> List[Tuple[bool, str]]:
        f = self.s.workspace_file
        out = [(f.is_file(), f"Workspace file: {f.name}" if f.is_file() else
                "No workspace yet. Copy templates/workspace_template.json to my_data/workspace.json and fill it in (or try --demo).")]
        if self.s.jira_project_map:
            ok = all(self.env.get(k) for k in ("JIRA_SITE", "JIRA_EMAIL", "JIRA_API_TOKEN"))
            out.append((ok, "Jira (read-only): " + ", ".join(f"{k}={v}" for k, v in jira.parse_map(self.s.jira_project_map).items())
                        + ("" if ok else ", but JIRA_SITE, JIRA_EMAIL or JIRA_API_TOKEN is missing from .env")))
        return out

    def refresh(self) -> None:
        with self.lock:
            self.warnings = []
            try:
                self.ws = json.loads(self.s.workspace_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                self.ws = {"agency": self.s.agency, "pms": {}, "faq": [], "clients": []}
                if not self.demo:
                    self.warnings.append(f"Could not read {self.s.workspace_file.name}: {type(exc).__name__}. The admin view opens empty.")
            if self.s.agency:
                self.ws["agency"] = self.s.agency
            self.ws.setdefault("now", iso(self.now()))
            if not self.demo:
                self.ws["now"] = iso(self.now())
            check_ids(self.ws)
            if not self.demo and self.s.jira_project_map:
                self._jira()
                check_ids(self.ws)
            if self.demo:
                self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")).get("answers", {})
            self.convs = self._load()
            if self.demo and not self.convs:
                self._seed()
            self.generated_at = iso(datetime.now(timezone.utc))
            self.write_latest()

    def _jira(self) -> None:
        for cid, key in jira.parse_map(self.s.jira_project_map).items():
            c = self.find_client(cid)
            if c is None:
                self.warnings.append(f"Jira mapping names client '{cid}', which is not in the workspace.")
                continue
            try:
                tickets = jira.fetch(self.env, key)
            except ValueError as exc:
                self.warnings.append(f"Jira ({key}): {exc}")
                continue
            known = {t["id"] for t in c.get("tickets", [])}
            c.setdefault("tickets", []).extend(t for t in tickets if t["id"] not in known)

    def _load(self) -> List[dict]:
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot read {self.store.name}. Restore a valid backup before continuing.") from exc
        if not isinstance(data, list) or any(not isinstance(c, dict) or not c.get("id") for c in data):
            raise ValueError(f"Invalid conversation file: {self.store.name}. Restore a backup.")
        for c in data:
            owner, _ = self.find_user(c["user_id"])
            if not owner or owner["id"] != c["client_id"] or c.get("project_id", owner["project"]["id"]) != owner["project"]["id"]:
                raise ValueError("Conversation history belongs to a different workspace. Back it up and use matching IDs.")
        return data

    def _save(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        write_json(self.store, self.convs)

    # ------------------------------------------------------------------ lookups

    def find_client(self, cid: str) -> Optional[dict]:
        return next((c for c in self.ws.get("clients", []) if c["id"] == cid), None)

    def find_user(self, uid: str) -> Tuple[Optional[dict], Optional[dict]]:
        for c in self.ws.get("clients", []):
            for u in c.get("users", []):
                if u["id"] == uid:
                    return c, u
        return None, None

    def scope_for(self, uid: str) -> Optional[brain.Scope]:
        c, u = self.find_user(uid)
        return brain.Scope(self.ws, c, u) if c else None

    def conv(self, cid: str) -> Optional[dict]:
        return next((c for c in self.convs if c["id"] == cid), None)

    # ------------------------------------------------------------------ answering

    def answer(self, scope: brain.Scope, q: str, history: List[dict]) -> dict:
        """Pre-checks, then Claude (live), a saved answer (demo), or the built-in engine; the leak filter runs on all of them."""
        pre = brain.precheck(scope, self.ws, q)
        if pre:
            for f in pre["flags"]:
                self.guard.injection_flags.append((f"{scope.client['name']} chat", f))
            return pre
        out = None
        mode = self.ai_mode()
        if self._seeding:  # replaying demo history never calls Claude: saved answers or the built-in engine only
            mode = "saved" if self.demo else "off"
        key = f"{scope.client['id']}|{q.strip().lower()}"
        if mode == "saved" and key in self.saved:
            raw = self.saved[key]
            if not brain.problems(dict(raw, escalation_reason=""), scope, self.ws):
                out = brain.finalize(dict(raw, escalation_reason=""), scope, self.ws, "saved", brain.TOPIC.get(brain.intent(q), "Other"))
        elif mode == "live":
            try:
                out, bad = brain.claude_answer(self._engine(), scope, self.ws, q, history)
                if out is None:
                    fb = brain.rules_answer(scope, self.ws, q)
                    fb["flags"].append("Claude's answer failed the checks; the built-in answer was used"
                                       + (" (blocked: it mentioned another client)" if any(b.startswith("LEAK") for b in bad) else ""))
                    out = fb
            except Exception as exc:
                out = brain.rules_answer(scope, self.ws, q)
                out["flags"].append(f"Claude unavailable ({type(exc).__name__}); built-in answer used")
        if out is None:
            out = brain.rules_answer(scope, self.ws, q)
        lk = brain.leaks(out["answer"] + " " + json.dumps(out["citations"]), self.ws, scope.client["id"])
        if lk:  # defence in depth: never show another client's data, whatever produced the answer
            out = brain.result("refuse", brain.REFUSE_OTHER.format(agency=scope.agency), [], "Security", scope,
                               flags=[f"Blocked an answer that mentioned another client ({lk[0]})"])
        for f in out["flags"]:
            if f.startswith(("Blocked", "Prompt", "Asked about")):
                self.guard.injection_flags.append((f"{scope.client['name']} chat", f))
        return out

    def chat(self, uid: str, message: str, conv_id: str = "", at: Optional[datetime] = None) -> Tuple[int, dict]:
        scope = self.scope_for(uid)
        if scope is None:
            return 404, {"error": "unknown portal user"}
        message = (message or "").strip()[:2000]
        if not message:
            return 400, {"error": "message is empty"}
        with self.lock:
            c = self.conv(conv_id) if conv_id else None
            if conv_id and c is None:
                return 404, {"error": "unknown conversation"}
            if c is not None and c["user_id"] != uid:
                return 403, {"error": "that conversation belongs to someone else"}
            when = at or self.now()
            if c is None:
                c = {"id": "C-" + hashlib.sha1(f"{uid}|{iso(when)}|{message}|{len(self.convs)}".encode("utf-8")).hexdigest()[:8],
                     "user_id": uid, "project_id": scope.client["project"]["id"], "user": scope.user["name"], "client_id": scope.client["id"], "client": scope.client["name"],
                     "started": iso(when), "messages": [], "status": "resolved", "csat": None, "flags": [], "topic": "", "escalation": None}
                self.convs.append(c)
            out = self.answer(scope, message, c["messages"])
            if not self.demo and out["action"] == "escalate":
                out["answer"] = f"I’ve added your question to the local queue for {scope.pm.get('name', 'your project manager')}."
                out["citations"] = []
            c["messages"].append({"role": "client", "text": message, "at": iso(when)})
            c["messages"].append({"role": "assistant", "text": out["answer"], "at": iso(when + timedelta(seconds=2)), "action": out["action"],
                                  "citations": out["citations"], "mode": out["mode"]})
            c["topic"] = c["topic"] or out["topic"]
            c["flags"] += [f for f in out["flags"] if f not in c["flags"]]
            if out["action"] == "escalate" and (c.get("escalation") or {}).get("status") != "open":
                c["escalation"] = {"reason": out["escalation"]["reason"], "at": iso(when), "status": "open", "summary": self.handoff(scope, c, message)}
                c["status"] = "escalated"
            elif out["action"] == "refuse" and c["status"] == "resolved" and len(c["messages"]) == 2:
                c["status"] = "refused"
            c["updated"] = iso(when)
            if not self._seeding:
                self._save()
                self.write_latest()
            return 200, {"reply": c["messages"][-1], "conversation": self.conv_view(c)}

    def handoff(self, scope: brain.Scope, c: dict, message: str) -> str:
        p = scope.client["project"]
        ms = [m for m in sorted(scope.of("milestone"), key=lambda m: m["due"]) if m["status"] != "Done"]
        open_inv = [i for i in scope.of("invoice") if i["status"] != "Paid"]
        bits = [f"{scope.user['name']} ({scope.user.get('title', '')}, {scope.client['name']}) wrote: \"{message[:300]}\"",
                f"Project: {p['name']}, {p['status'].lower()}, {p['phase']}."]
        if ms:
            bits.append(f"Next milestone: {ms[0]['title']} due {brain.short_date(ms[0]['due'])}.")
        if open_inv:
            bits.append("Open invoices: " + ", ".join(f"{i['id']} {brain.money(i['amount'])} ({i['status'].lower()})" for i in open_inv) + ".")
        return " ".join(bits)

    def _seed(self) -> None:
        """Demo only: replays two weeks of client questions through the answer engine, so the admin view has real history."""
        hist = json.loads((DEMO_DIR / "history.json").read_text(encoding="utf-8"))["conversations"]
        self._seeding = True
        try:
            self._replay(hist)
        finally:
            self._seeding = False
        self._save()

    def _replay(self, hist: List[dict]) -> None:
        for h in hist:
            at = datetime.strptime(h["date"] + " " + h["time"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            cid = ""
            for i, msg in enumerate(h["messages"]):
                code, out = self.chat(h["user"], msg, cid, at + timedelta(minutes=2 * i))
                cid = out["conversation"]["id"]
            c = self.conv(cid)
            c["csat"] = h.get("csat")
            if c.get("escalation") and at < DEMO_NOW - timedelta(days=1):
                reply = PM_REPLIES.get(c["escalation"]["reason"], "Thanks, I've picked this up.")
                pm = brain.Scope(self.ws, self.find_client(c["client_id"]), {}).pm.get("name", "Your project manager")
                c["messages"].append({"role": "pm", "text": reply, "at": iso(at + timedelta(hours=3)), "author": pm})
                c["escalation"].update(status="resolved", resolved=iso(at + timedelta(hours=3)), by=pm)

    # ------------------------------------------------------------------ admin

    def conv_view(self, c: dict) -> dict:
        return {k: c.get(k) for k in ("id", "user_id", "user", "client_id", "client", "started", "updated", "status", "csat", "flags", "topic",
                                      "escalation", "messages")}

    def conv_row(self, c: dict) -> dict:
        first = next((m["text"] for m in c["messages"] if m["role"] == "client"), "")
        last = c["messages"][-1] if c["messages"] else {}
        return {"id": c["id"], "user": c["user"], "client": c["client"], "client_id": c["client_id"], "started": c["started"],
                "updated": c.get("updated", c["started"]), "status": c["status"], "csat": c["csat"], "topic": c["topic"], "flags": c["flags"],
                "first": first[:160], "last_role": last.get("role", ""), "turns": sum(1 for m in c["messages"] if m["role"] == "client"),
                "escalation": c.get("escalation"), "mode": next((m.get("mode") for m in c["messages"] if m["role"] == "assistant"), "")}

    def admin(self) -> dict:
        cs = sorted(self.convs, key=lambda c: c.get("updated", c["started"]), reverse=True)
        n = len(cs)
        resolved = sum(1 for c in cs if c["status"] == "resolved")
        escalated = sum(1 for c in cs if c.get("escalation"))
        refused = sum(1 for c in cs if c["status"] == "refused")
        rated = [c for c in cs if c["csat"] in ("up", "down")]
        flagged = [c for c in cs if any(f.startswith(("Prompt", "Asked about", "Blocked")) for f in c["flags"])]
        gaps = [c for c in cs if "Knowledge gap" in c["flags"]]
        end = self.now().date()
        days = [(end - timedelta(days=i)) for i in range(13, -1, -1)]
        series = []
        for d in days:
            day = [c for c in cs if c["started"][:10] == d.isoformat()]
            series.append({"date": d.isoformat(), "resolved": sum(1 for c in day if c["status"] == "resolved"),
                           "escalated": sum(1 for c in day if c.get("escalation")), "refused": sum(1 for c in day if c["status"] == "refused")})
        topics: Dict[str, int] = {}
        for c in cs:
            topics[c["topic"] or "Other"] = topics.get(c["topic"] or "Other", 0) + 1
        handled = n - refused
        return {
            "kpis": {"conversations": n, "resolution_rate": round(100 * resolved / handled) if handled else 0, "resolved": resolved,
                     "escalated": escalated, "open_escalations": sum(1 for c in cs if c.get("escalation") and c["escalation"]["status"] == "open"),
                     "refused": refused, "csat": round(100 * sum(1 for c in rated if c["csat"] == "up") / len(rated)) if rated else None,
                     "rated": len(rated), "blocked": len(flagged), "gaps": len(gaps), "clients": len(self.ws.get("clients", []))},
            "series": series, "topics": sorted(({"topic": k, "count": v} for k, v in topics.items()), key=lambda x: -x["count"]),
            "escalations": [self.conv_row(c) for c in cs if c.get("escalation")],
            "conversations": [self.conv_row(c) for c in cs],
            "flagged": [self.conv_row(c) for c in flagged], "gaps": [self.conv_row(c) for c in gaps],
            "clients": [self.client_card(c) for c in self.ws.get("clients", [])],
        }

    def client_card(self, c: dict) -> dict:
        p = c["project"]
        mine = [x for x in self.convs if x["client_id"] == c["id"]]
        return {"id": c["id"], "name": c["name"], "project": p["name"], "status": p["status"], "phase": p["phase"],
                "users": [u["name"] for u in c.get("users", [])], "conversations": len(mine),
                "open_escalations": sum(1 for x in mine if x.get("escalation") and x["escalation"]["status"] == "open"),
                "articles": len(c.get("kb", []))}

    def knowledge(self) -> dict:
        return {"faq": self.ws.get("faq", []),
                "clients": [{"id": c["id"], "name": c["name"], "articles": c.get("kb", []),
                             "records": {k: len(c.get(k, [])) for k in ("milestones", "tickets", "invoices", "meetings", "updates")}}
                            for c in self.ws.get("clients", [])]}

    def resolve(self, cid: str, note: str) -> bool:
        c = self.conv(cid)
        if not c or (c.get("escalation") or {}).get("status") != "open":
            return False
        c["escalation"].update(status="resolved", resolved=iso(self.now()), note=(note or "")[:500])
        c["status"] = "escalated"
        self._save()
        self.write_latest()
        return True

    def pm_reply(self, cid: str, text: str) -> bool:
        c = self.conv(cid)
        text = (text or "").strip()[:2000]
        if not c or not text:
            return False
        scope = brain.Scope(self.ws, self.find_client(c["client_id"]), {})
        c["messages"].append({"role": "pm", "text": text, "at": iso(self.now()), "author": scope.pm.get("name", "Project manager")})
        c["updated"] = iso(self.now())
        self._save()
        self.write_latest()
        return True

    def set_csat(self, cid: str, uid: str, value: str) -> bool:
        c = self.conv(cid)
        if not c or c["user_id"] != uid or value not in ("up", "down"):
            return False
        c["csat"] = value
        self._save()
        self.write_latest()
        return True

    def escalate(self, cid: str, uid: str) -> bool:
        c = self.conv(cid)
        if not c or c["user_id"] != uid:
            return False
        if (c.get("escalation") or {}).get("status") != "open":
            scope = self.scope_for(uid)
            last = next((m["text"] for m in reversed(c["messages"]) if m["role"] == "client"), "")
            c["escalation"] = {"reason": "Client pressed 'Talk to a person'", "at": iso(self.now()), "status": "open",
                               "summary": self.handoff(scope, c, last)}
            c["status"] = "escalated"
            c["updated"] = iso(self.now())
            pm = scope.pm.get("name", "your project manager")
            c["messages"].append({"role": "assistant", "text": f"I've added this conversation to the queue for {pm}.",
                                  "at": iso(self.now()), "action": "escalate", "citations": [], "mode": "rules"})
            self._save()
            self.write_latest()
        return True

    # ------------------------------------------------------------------ portal (the client widget)

    def portal_users(self) -> List[dict]:
        return [{"id": u["id"], "name": u["name"], "title": u.get("title", ""), "client": c["name"], "client_id": c["id"]}
                for c in self.ws.get("clients", []) for u in c.get("users", [])]

    def portal(self, uid: str) -> Optional[dict]:
        scope = self.scope_for(uid)
        if scope is None:
            return None
        p = scope.client["project"]
        ms = sorted(scope.of("milestone"), key=lambda m: m["due"])
        mine = sorted((c for c in self.convs if c["user_id"] == uid), key=lambda c: c.get("updated", c["started"]))
        return {"agency": scope.agency, "user": scope.user, "client": scope.client["name"],
                "project": {k: p.get(k) for k in ("id", "name", "phase", "status", "start", "end", "summary")},
                "pm": {k: scope.pm.get(k) for k in ("name", "email", "role")},
                "milestones": ms, "suggestions": SUGGESTIONS, "conversation": self.conv_view(mine[-1]) if mine else None}

    # ------------------------------------------------------------------ status and latest.json

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "agency": self.ws.get("agency", ""),
                "now": iso(self.now()), "generated_at": self.generated_at, "warnings": self.warnings,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags],
                "claude_usage": self.engine.telemetry.summary() if self.engine else None}

    def write_latest(self) -> Path:
        a = self.admin()
        data = {"tool": "project-concierge", "generated_at": self.generated_at, "demo": self.demo, "ai": self.ai_mode(), "kpis": a["kpis"],
                "topics": a["topics"], "escalations": a["escalations"], "conversations": a["conversations"], "clients": a["clients"],
                "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        write_json(path, data)
        return path

    # ------------------------------------------------------------------ the HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        # Serialize read snapshots and mutations served by the threaded HTTP server.
        with self.lock:
            code, result = self._dispatch(method, parts, body)
            return code, copy.deepcopy(result)

    def _dispatch(self, method: str, parts: List[str], body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "admin", 1):
            return 200, self.admin()
        if route == ("GET", "knowledge", 1):
            return 200, self.knowledge()
        if method == "GET" and parts[:1] == ["conversations"] and len(parts) == 2:
            c = self.conv(parts[1])
            return (200, self.conv_view(c)) if c else (404, {"error": "no such conversation"})
        if method == "POST" and parts[:1] == ["conversations"] and len(parts) == 3:
            if parts[2] == "resolve":
                return (200, {"ok": True}) if self.resolve(parts[1], str(body.get("note", ""))) else (404, {"error": "no open escalation there"})
            if parts[2] == "reply":
                return (200, {"ok": True, "conversation": self.conv_view(self.conv(parts[1]))}) if self.pm_reply(parts[1], str(body.get("text", ""))) \
                    else (400, {"error": "unknown conversation or empty reply"})
            return 404, {"error": "unknown action"}
        if route == ("GET", "portal", 1):
            return 200, {"users": self.portal_users(), "agency": self.ws.get("agency", "")}
        if method == "GET" and parts[:1] == ["portal"] and len(parts) == 2:
            p = self.portal(parts[1])
            return (200, p) if p else (404, {"error": "unknown portal user"})
        if route == ("POST", "chat", 1):
            return self.chat(str(body.get("user_id", "")), str(body.get("message", "")), str(body.get("conversation_id", "") or ""))
        if method == "POST" and parts[:1] == ["chat"] and len(parts) == 3:
            uid = str(body.get("user_id", ""))
            if parts[2] == "csat":
                return (200, {"ok": True}) if self.set_csat(parts[1], uid, str(body.get("value", ""))) else (400, {"error": "cannot rate that"})
            if parts[2] == "escalate":
                return (200, {"ok": True, "conversation": self.conv_view(self.conv(parts[1]))}) if self.escalate(parts[1], uid) \
                    else (400, {"error": "cannot escalate that"})
        return 404, {"error": "unknown API endpoint"}
