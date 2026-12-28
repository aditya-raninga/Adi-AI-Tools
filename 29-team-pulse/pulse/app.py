"""The Team Pulse application: loads sources, computes signals, adds Claude's wording, serves the API."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import agenda as ag
from . import ai
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, MODEL_PRICES, TOOL_DIR, WEEKS, Settings, demo_settings, load_settings, output_dir
from .signals import COMPONENT_LABEL, WEIGHTS, analyse
from .sources import load_all

PRIVACY = {
    "collected": [
        "Jira: who each ticket is assigned to, its points, status changes into and out of Blocked, labels and project.",
        "Slack: who posted and when (to count after-hours share per week). Message text is dropped on read.",
        "Slack recognition channel: the text of public kudos, because it is praise meant to be seen.",
        "Calendar: meeting hours and days off per person per week (imported CSV).",
        "Check-ins: a 1-5 energy and workload answer per week, only for people who chose to share them with you.",
    ],
    "never": [
        "No keystrokes, screenshots, app usage, mouse activity or online status.",
        "No message content outside the recognition channel; no DMs.",
        "No per-hour timelines: everything is rolled up per week.",
        "No performance scores or rankings. The load index measures how much is landing on someone, not how well they work.",
        "No changes or messages are sent to Jira or Slack. Live Claude sends computed person facts and selected recognition to Anthropic.",
    ],
    "principles": [
        "Show people their own signals. Everything here is something you could share with the person it is about.",
        "Use it to start a conversation in a 1:1, never as evidence in a review.",
        "Team-level check-in averages are hidden unless at least three people answered.",
    ],
}


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class PulseApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False,
                 env: Optional[Dict[str, str]] = None, out_dir: Optional[Path] = None, engine: Optional[Engine] = None):
        self.demo = demo
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = env or {}
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._engine = engine
        self.lock = threading.Lock()
        self.analysis: Optional[dict] = None
        self.agendas: Dict[str, List[dict]] = {}
        self.claude: Dict[str, dict] = {}
        self.headline = ""
        self.loaded: List[str] = []
        self.warnings: List[str] = []
        self.guard = GuardLog()
        self.refreshing = False
        self.last_refresh = ""
        self.usage: dict = {}
        self.state = self._load_state()

    # ------------------------------------------------------------------ plumbing

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.demo:
            return "saved"
        if self._engine is not None or (self.env.get("ANTHROPIC_API_KEY") and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def engine(self) -> Optional[Engine]:
        if self._engine is None and self.ai_mode() == "live":
            self._engine = Engine(self.env["ANTHROPIC_API_KEY"], self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "cache")
        return self._engine

    def _state_path(self) -> Path:
        return self.out_dir / ("state-demo.json" if self.demo else "state.json")

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"done": {}, "notes": {}}

    def _save_state(self) -> None:
        self._state_path().write_bytes(json.dumps(self.state, ensure_ascii=False, indent=1).encode("utf-8"))

    # ------------------------------------------------------------------ refresh

    def refresh(self) -> None:
        with self.lock:
            self.refreshing = True
            try:
                self._refresh()
            finally:
                self.refreshing = False

    def refresh_async(self) -> None:
        threading.Thread(target=self.refresh, daemon=True).start()

    def _refresh(self) -> None:
        now = self.now()
        since = now - timedelta(weeks=WEEKS + 1)
        src = load_all(self.s.data_folder, self.s.jira, self.s.slack, self.env, since, self.s.timezone_offset_hours, demo=self.demo)
        self.loaded, self.warnings = src.loaded, list(src.warnings)
        self.guard = GuardLog()
        an = analyse(src, now, self.s.t, WEEKS)
        for r in an["recognition"]:
            r["flagged"] = bool(self.guard.scan(f"recognition {r['id']}", r["text"]))
        self.analysis = an
        clean_recs = [r for r in an["recognition"] if not r["flagged"]]
        self.agendas = {p["id"]: ag.build_agenda(p, an["flags"], an["goals"], clean_recs, src.one_on_ones.get(p["id"]) or {})
                        for p in an["people"]}
        self.one_on_ones = src.one_on_ones
        self.claude, self.headline = {}, ""
        facts = {p["id"]: ai.person_facts(p, an["flags"], self.agendas[p["id"]], an["goals"], clean_recs) for p in an["people"]}
        keys = {i["key"] for p in an["people"] for i in p["open_issues"]} | {k for p in an["people"] for m in p["series"] for k in m["done_keys"] + m["blocked_keys"]}
        mode = self.ai_mode()
        if mode == "saved":
            saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["team"]
            self.claude = ai.clean_team(saved, facts, keys)
            self.headline = saved.get("headline", "")
        elif mode == "live":
            try:
                raw = ai.run_team_pass(self.engine(), facts, keys, GuardLog())
                self.claude = ai.clean_team(raw, facts, keys)
                self.headline = raw.get("headline", "") if not ai.BANNED.search(raw.get("headline") or "") else ""
            except Exception as exc:  # Claude problems never stop the app; the plain version is shown
                self.warnings.append(f"Claude: {type(exc).__name__}: {exc}"[:200])
        if not self.headline:
            self.headline = self._plain_headline()
        self.usage = self._engine.telemetry.summary() if self._engine else {}
        self.last_refresh = now.isoformat()
        self._write_latest()

    def _plain_headline(self) -> str:
        an = self.analysis or {}
        hi = [f for f in an.get("flags", []) if f["severity"] == "high"]
        names = []
        for f in hi:
            if f["name"] not in names:
                names.append(f["name"])
        if not names:
            return "The team looks steady this week."
        return f"{len(names)} {'person needs' if len(names) == 1 else 'people need'} support this week: " + ", ".join(names[:3]) + "."

    def _write_latest(self) -> None:
        an = self.analysis or {}
        data = {"tool": "team-pulse", "generated_at": self.last_refresh, "demo": self.demo, "ai": self.ai_mode(),
                "headline": self.headline, "team": an.get("team", {}).get("current", {}),
                "bands": an.get("team", {}).get("bands", {}),
                "people": [{"id": p["id"], "name": p["name"], "role": p["role"], "load_index": p["load_index"], "band": p["band"],
                            "trend": p["trend"], "flags": [f["headline"] for f in an["flags"] if f["person"] == p["id"]]}
                           for p in an.get("people", [])],
                "flags": [{k: f[k] for k in ("id", "person", "name", "kind", "severity", "headline", "detail")} for f in an.get("flags", [])],
                "claude_usage": self.usage, "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags],
                "warnings": self.warnings}
        (self.out_dir / "latest.json").write_bytes(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))

    # ------------------------------------------------------------------ views

    def status(self) -> dict:
        return {"app": "Team Pulse", "demo": self.demo, "ai": self.ai_mode(), "team_name": self.s.team_name, "lead": self.s.lead_name,
                "refreshing": self.refreshing, "last_refresh": self.last_refresh, "sources": self.loaded, "warnings": self.warnings,
                "connections": [{"id": "jira", "name": "Jira", "connected": "jira.json" in self.loaded or any("Jira" in x for x in self.loaded)},
                                {"id": "slack", "name": "Slack", "connected": "slack.json" in self.loaded or any("Slack" in x for x in self.loaded)},
                                {"id": "files", "name": "CSV / JSON files", "connected": bool(self.loaded)}],
                "injection_flags": len(self.guard.injection_flags)}

    def _person_card(self, p: dict) -> dict:
        an = self.analysis or {}
        c = self.claude.get(p["id"], {})
        return {k: p[k] for k in ("id", "name", "role", "initials", "load_index", "band", "trend", "days_since_break", "next_one_on_one",
                                  "shares_checkins", "recognition_total", "last_recognised")} | {
            "spark": [m["load_index"] for m in p["series"]],
            "signals": {"open_points": p["current"]["open_points"], "capacity": p["current"]["capacity"],
                        "after_hours_pct": int(round(p["current"]["after_hours_share"] * 100)), "blocked_days": p["current"]["blocked_days"],
                        "meeting_hours": p["current"]["meeting_hours"], "projects": p["current"]["projects_active"]},
            "flags": [{k: f[k] for k in ("id", "kind", "severity", "headline")} for f in an["flags"] if f["person"] == p["id"]],
            "support_note": c.get("support_note", ""),
        }

    def overview(self) -> dict:
        an = self.analysis or {}
        return {"headline": self.headline, "ai": self.ai_mode(), "generated_at": self.last_refresh, "latest_week": an.get("latest_week", ""),
                "people": [self._person_card(p) for p in an.get("people", [])], "flags": an.get("flags", []),
                "team": an.get("team", {}), "weights": WEIGHTS, "component_labels": COMPONENT_LABEL,
                "upcoming": sorted([{"id": p["id"], "name": p["name"], "date": p["next_one_on_one"], "band": p["band"],
                                     "items": len(self.agendas.get(p["id"], []))} for p in an.get("people", []) if p["next_one_on_one"]],
                                   key=lambda x: x["date"])}

    def person(self, pid: str) -> Optional[dict]:
        an = self.analysis or {}
        p = next((x for x in an.get("people", []) if x["id"] == pid), None)
        if p is None:
            return None
        c = self.claude.get(pid, {})
        items = []
        for it in self.agendas.get(pid, []):
            items.append({**it, "text": c.get("talking_points", {}).get(it["id"], it["text"]), "plain_text": it["text"],
                          "by_claude": it["id"] in c.get("talking_points", {}), "done": bool(self.state["done"].get(it["id"]))})
        if c.get("order"):
            rank = {iid: i for i, iid in enumerate(c["order"])}
            items.sort(key=lambda x: rank.get(x["id"], 999))
        recs = [r for r in an["recognition"] if pid in r["to"]]
        return {**self._person_card(p), "series": p["series"], "current": p["current"], "open_issues": p["open_issues"],
                "last_break": p["last_break"], "capacity_points": p["capacity_points"],
                "flags_full": [f for f in an["flags"] if f["person"] == pid],
                "agenda": items, "agenda_opener": c.get("agenda_opener", ""),
                "recognition": recs, "recognition_draft": c.get("recognition_draft") or ag.recognition_draft(p, [r for r in an["recognition"] if not r.get("flagged")]),
                "recognition_by_claude": bool(c.get("recognition_draft")),
                "goals": [g for g in an["goals"] if g["person"] == pid],
                "one_on_one": (getattr(self, "one_on_ones", {}) or {}).get(pid, {}),
                "note": self.state["notes"].get(pid, "")}

    def recognition(self) -> dict:
        an = self.analysis or {}
        quiet = [f for f in an.get("flags", []) if f["kind"] == "unrecognised"]
        counts = {p["id"]: p["recognition_total"] for p in an.get("people", [])}
        return {"feed": an.get("recognition", []), "quiet": quiet,
                "counts": [{"id": p["id"], "name": p["name"], "count": counts[p["id"]], "last": p["last_recognised"]} for p in an.get("people", [])]}

    def ask(self, question: str) -> dict:
        an = self.analysis or {}
        q = question.strip()[:500]
        if not q:
            return {"answer": "Ask about your team's load, blockers, recognition or a person.", "citations": [], "mode": "search"}
        mode = self.ai_mode()
        if mode == "saved":
            saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")).get("ask", {})
            hit = saved.get(q.lower().rstrip("?").strip())
            if hit and not ai.ask_problems(hit, an):
                return self._cited(hit, "claude")
        elif mode == "live":
            try:
                raw = ai.run_ask(self.engine(), q, an, self.guard)
                if raw:
                    return self._cited(raw, "claude")
            except Exception as exc:
                self.warnings.append(f"Claude (Ask): {type(exc).__name__}"[:200])
        return ag.answer(q, an)

    def _cited(self, raw: dict, mode: str) -> dict:
        an = self.analysis or {}
        lookup = {f["id"]: {"id": f["id"], "label": f["name"], "detail": f["headline"]} for f in an["flags"]}
        lookup.update({p["id"]: {"id": p["id"], "label": p["name"], "detail": f"load index {p['load_index']} ({p['band']})"} for p in an["people"]})
        lookup.update({r["id"]: {"id": r["id"], "label": r["from"], "detail": r["text"][:120]} for r in an["recognition"]})
        return {"answer": raw["answer"], "citations": [lookup[c] for c in raw.get("citations") or [] if c in lookup], "mode": mode}

    def set_done(self, item_id: str, done: bool) -> bool:
        if not any(it["id"] == item_id for items in self.agendas.values() for it in items):
            return False
        if done:
            self.state["done"][item_id] = True
        else:
            self.state["done"].pop(item_id, None)
        self._save_state()
        return True

    def set_note(self, pid: str, text: str) -> bool:
        if pid not in self.agendas:
            return False
        self.state["notes"][pid] = text[:5000]
        self._save_state()
        return True

    def export_agenda(self, pid: str) -> Optional[str]:
        p = self.person(pid)
        if p is None:
            return None
        an = self.analysis or {}
        raw = next(x for x in an["people"] if x["id"] == pid)
        md = ag.agenda_markdown(raw, p["agenda"], self.state["done"], p["note"], self.now().date().isoformat())
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"one-on-one-{pid}-{self.now().date().isoformat()}.md"
        (folder / name).write_bytes(md.encode("utf-8"))
        return f"/exports/{name}"

    # ------------------------------------------------------------------ API

    def handle_api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if self.analysis is None and route != ("GET", "status", 1):
            self.refresh()
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "overview", 1):
            return 200, self.overview()
        if route == ("GET", "person", 2):
            p = self.person(parts[1])
            return (200, p) if p else (404, {"error": "no such person"})
        if route == ("GET", "recognition", 1):
            return 200, self.recognition()
        if route == ("GET", "privacy", 1):
            return 200, PRIVACY
        if route == ("POST", "refresh", 1):
            self.refresh_async()
            return 200, {"ok": True}
        if route == ("POST", "agenda", 2):
            if not isinstance(body.get("done"), bool):
                return 400, {"error": "done must be true or false"}
            return 200, {"ok": self.set_done(parts[1], body["done"])}
        if route == ("POST", "note", 2):
            if not isinstance(body.get("text"), str):
                return 400, {"error": "text must be a string"}
            return 200, {"ok": self.set_note(parts[1], body["text"])}
        if route == ("POST", "export", 2):
            url = self.export_agenda(parts[1])
            return (200, {"ok": True, "url": url}) if url else (404, {"error": "no such person"})
        if route == ("POST", "ask", 1):
            if not isinstance(body.get("question"), str):
                return 400, {"error": "question must be a string"}
            return 200, self.ask(body["question"])
        return 404, {"error": "unknown API endpoint"}
