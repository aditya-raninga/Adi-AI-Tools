"""The Project Brain application: reads sources, builds the wiki, adds Claude's prose, answers questions, serves the API."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, wiki as wk
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .search import Index, extractive_answer, passages
from .sources import LABEL, Source, load_project


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class BrainApp:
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
        self.data: Dict[str, dict] = {}
        self.warnings: List[str] = []
        self.guard = GuardLog()
        self.refreshing = False
        self.last_refresh = ""
        self.usage: dict = {}
        self.history: Dict[str, List[dict]] = {}

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self._engine is not None:
            return "live"
        if self.demo:
            return "saved"
        if self.env.get("ANTHROPIC_API_KEY") and anthropic_installed():
            return "live"
        return "saved" if self.demo else "off"

    def engine(self) -> Optional[Engine]:
        if self._engine is None and self.ai_mode() == "live":
            self._engine = Engine(self.env["ANTHROPIC_API_KEY"], self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "cache")
        return self._engine

    def saved(self) -> dict:
        try:
            return json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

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
        self.warnings, self.guard = [], GuardLog()
        mode = self.ai_mode()
        saved = self.saved() if mode == "saved" else {}
        data = {}
        for p in self.s.projects:
            sources = load_project(p, self.s, self.env, self.warnings)
            flagged: Dict[str, List[str]] = {}
            for s in sources:
                hits = self.guard.scan(f"{p.name} {s.id}", s.text)
                if hits:
                    flagged[s.id] = hits
            by_id = {s.id: s for s in sources}
            w = wk.build(p, sources, self.now(), flagged)
            claude = None
            if mode == "saved" and p.id in saved:
                raw = saved[p.id].get("briefing") or {}
                claude = raw if not ai.brief_problems(raw, w, by_id) else None
            elif mode == "live" and sources:
                try:
                    raw = ai.run_brief(self.engine(), f"{p.client.name}: {p.name}", w, {k: v for k, v in by_id.items() if k not in flagged}, GuardLog())
                    claude = raw if not ai.brief_problems(raw, w, by_id) else None
                except Exception as exc:
                    self.warnings.append(f"Claude ({p.name}): {type(exc).__name__}: {exc}"[:200])
            data[p.id] = {"project": p, "sources": sources, "by_id": by_id, "flagged": flagged, "wiki": w, "claude": claude,
                          "index": Index(passages(sources, flagged))}
        self.data = data
        self.usage = self._engine.telemetry.summary() if self._engine else {}
        self.last_refresh = self.now().isoformat()
        self._write_latest()

    def _write_latest(self) -> None:
        out = {"tool": "project-brain", "generated_at": self.last_refresh, "demo": self.demo, "ai": self.ai_mode(), "projects": [],
               "claude_usage": self.usage, "injection_flags": [{"where": w, "phrase": ph} for w, ph in self.guard.injection_flags],
               "warnings": self.warnings}
        for pid, d in self.data.items():
            w = d["wiki"]
            out["projects"].append({"id": pid, "name": d["project"].name, "client": d["project"].client.name, "status": w["status"],
                                    "tldr": (d["claude"] or {}).get("tldr") or w["briefing"]["tldr"],
                                    "top_risks": [r["text"] for r in w["risks"][:5]], "recent_decisions": [x["text"] for x in w["decisions"][:5]],
                                    "open_questions": [q["text"] for q in w["questions"]], "sources": len(d["sources"]),
                                    "counts": {k: len(w[k]) for k in ("decisions", "risks", "actions", "questions", "glossary", "people")}})
        (self.out_dir / "latest.json").write_bytes(json.dumps(out, ensure_ascii=False, indent=1).encode("utf-8"))

    # ------------------------------------------------------------------ views

    def project(self, pid: str) -> Optional[dict]:
        if pid in self.data:
            return self.data[pid]
        key = (pid or "").lower()
        return next((d for d in self.data.values() if key and (key in d["project"].name.lower() or key in d["project"].client.name.lower())), None)

    def status(self) -> dict:
        return {"app": "Project Brain", "demo": self.demo, "ai": self.ai_mode(), "user": self.s.user_name, "refreshing": self.refreshing,
                "last_refresh": self.last_refresh, "warnings": self.warnings, "injection_flags": len(self.guard.injection_flags),
                "connections": [{"id": c, "name": n, "connected": self.demo or self.s.enabled(c)} for c, n in
                                (("slack", "Slack"), ("jira", "Jira"), ("gmail", "Gmail / mbox"))] + [{"id": "notes", "name": "Meeting notes", "connected": True}]}

    def projects(self) -> List[dict]:
        out = []
        for pid, d in self.data.items():
            p, st = d["project"], d["wiki"]["status"]
            kinds: Dict[str, int] = {}
            for s in d["sources"]:
                kinds[s.kind] = kinds.get(s.kind, 0) + 1
            out.append({"id": pid, "name": p.name, "client": p.client.name, "summary": p.summary, "rag": st["rag"], "percent": st["percent"],
                        "go_live": p.go_live, "days_to_go_live": st["days_to_go_live"], "sources": kinds})
        return out

    def page(self, pid: str) -> Optional[dict]:
        d = self.project(pid)
        if d is None:
            return None
        w, c, p = d["wiki"], d["claude"] or {}, d["project"]
        brief = dict(w["briefing"])
        brief["tldr_ai"] = c.get("tldr", "")
        brief["advice"] = c.get("advice") or [{"text": x, "source_ids": []} for x in brief["checklist"]]
        brief["who_to_meet"] = c.get("who_to_meet") or [{"name": x["name"], "why": f"{x['role'] or x['org']}; appears in {x['mentions']} source(s), last {x['last_seen']}."}
                                                         for x in brief["meet_first"]]
        return {"id": p.id, "name": p.name, "client": p.client.name, "summary": p.summary, "go_live": p.go_live,
                "overview_summary": c.get("overview_summary", ""), "by_claude": bool(c), "ai": self.ai_mode(), "generated_at": self.last_refresh,
                "status": w["status"], "decisions": w["decisions"], "risks": w["risks"], "actions": w["actions"], "questions": w["questions"],
                "glossary": w["glossary"], "milestones": w["milestones"], "people": w["people"], "timeline": w["timeline"],
                "new_this_week": w["new_this_week"], "briefing": brief,
                "flagged": [{"source_id": k, "phrases": v} for k, v in d["flagged"].items()],
                "source_count": len(d["sources"]), "suggested": self.suggested(p.id)}

    def suggested(self, pid: str) -> List[str]:
        saved = self.saved().get(pid, {}).get("ask", {})
        return [q[:1].upper() + q[1:] + "?" for q in saved][:5] or ["What are the biggest risks?", "What did we decide last?", "Who is the client sponsor?"]

    def sources(self, pid: str, kind: str = "") -> Optional[List[dict]]:
        d = self.project(pid)
        if d is None:
            return None
        return [dict(s.api(), flagged=s.id in d["flagged"]) for s in sorted(d["sources"], key=lambda x: x.when, reverse=True) if not kind or s.kind == kind]

    def source(self, pid: str, sid: str) -> Optional[dict]:
        d = self.project(pid)
        s = d["by_id"].get(sid) if d else None
        if s is None:
            return None
        return dict(s.api(full=True), flagged=d["flagged"].get(sid, []))

    def ask(self, pid: str, question: str) -> Optional[dict]:
        d = self.project(pid)
        if d is None:
            return None
        q = question.strip()[:600]
        if not q:
            return {"answer": "Ask anything about the project.", "citations": [], "mode": "search"}
        hits = d["index"].search(q, 8)
        clean = {k: v for k, v in d["by_id"].items() if k not in d["flagged"]}
        result = None
        mode = self.ai_mode()
        if mode == "saved":
            hit = self.saved().get(d["project"].id, {}).get("ask", {}).get(q.lower().rstrip("?").strip())
            if hit and not ai.ask_problems(hit, clean):
                result = dict(hit, mode="claude")
        elif mode == "live" and hits:
            try:
                raw = ai.run_ask(self.engine(), q, hits, clean, self.guard)
                if raw:
                    result = dict(raw, mode="claude")
            except Exception as exc:
                self.warnings.append(f"Claude (Ask): {type(exc).__name__}"[:200])
        if result is None:
            result = extractive_answer(q, hits)
        for c in result["citations"]:
            s = d["by_id"].get(c["source_id"])
            c["source"] = s.api() if s else None
        result["question"] = q
        self.history.setdefault(d["project"].id, []).insert(0, result)
        del self.history[d["project"].id][20:]
        return result

    def export(self, pid: str) -> Optional[str]:
        pg = self.page(pid)
        if pg is None:
            return None
        L = [f"# {pg['client']}: {pg['name']}", "", f"_Generated by Project Brain from {pg['source_count']} sources on {self.now().date().isoformat()}._", ""]
        st = pg["status"]
        L += ["## Overview", "", pg["overview_summary"] or pg["briefing"]["tldr"], "",
              f"- Status: **{st['rag']}** ({', '.join(st['reasons']) or 'no blockers'})", f"- Done: {st['percent']}% of planned points",
              f"- Go-live: {pg['go_live'] or 'not set'}", ""]
        L += ["## New PM briefing", "", pg["briefing"]["tldr_ai"] or pg["briefing"]["tldr"], ""] + [f"- {a['text']}" for a in pg["briefing"]["advice"]] + [""]
        for title, key, fmt in (("Decisions", "decisions", lambda x: f"- {x['when']}: {x['text']} [{x['source_id']}]"),
                                ("Risks", "risks", lambda x: f"- ({x['severity']}) {x['text']} [{x['source_id']}]"),
                                ("Actions", "actions", lambda x: f"- {x['owner'] + ': ' if x['owner'] else ''}{x['text']}{' (due ' + x['due'] + ')' if x['due'] else ''} [{x['source_id']}]"),
                                ("Open questions", "questions", lambda x: f"- {x['text']} [{x['source_id']}]"),
                                ("People", "people", lambda x: f"- {x['name']} ({x['org']}{', ' + x['role'] if x['role'] else ''})"),
                                ("Glossary", "glossary", lambda x: f"- **{x['term']}**: {x['definition']}"),
                                ("Timeline", "timeline", lambda x: f"- {x['date']}: {x['kind']}: {x['text']}")):
            L += [f"## {title}", ""] + [fmt(x) for x in pg[key]] + [""]
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{pg['id']}-wiki-{self.now().date().isoformat()}.md"
        (folder / name).write_bytes("\n".join(L).encode("utf-8"))
        return f"/exports/{name}"

    # ------------------------------------------------------------------ API

    def handle_api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if not self.data and route != ("GET", "status", 1):
            self.refresh()
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "projects", 1):
            return 200, {"projects": self.projects()}
        if route == ("GET", "wiki", 2):
            pg = self.page(parts[1])
            return (200, pg) if pg else (404, {"error": "no such project"})
        if route == ("GET", "sources", 2):
            rows = self.sources(parts[1], query.get("kind", ""))
            return (200, {"sources": rows}) if rows is not None else (404, {"error": "no such project"})
        if route == ("GET", "source", 3):
            s = self.source(parts[1], parts[2])
            return (200, s) if s else (404, {"error": "no such source"})
        if route == ("GET", "history", 2):
            return 200, {"history": self.history.get(parts[1], [])}
        if route == ("POST", "ask", 2):
            if not isinstance(body.get("question"), str):
                return 400, {"error": "question must be a string"}
            r = self.ask(parts[1], body["question"])
            return (200, r) if r else (404, {"error": "no such project"})
        if route == ("POST", "export", 2):
            url = self.export(parts[1])
            return (200, {"ok": True, "url": url}) if url else (404, {"error": "no such project"})
        if route == ("POST", "refresh", 1):
            self.refresh_async()
            return 200, {"ok": True}
        return 404, {"error": "unknown API endpoint"}


SOURCE_LABELS = LABEL
_unused = Source
