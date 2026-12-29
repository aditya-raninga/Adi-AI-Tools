"""The Autopilot PM application: starts cadence runs (live or recorded replay), keeps their logs, serves the API."""
from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import agent
from .claude_engine import Engine
from .config import CADENCES, DEMO_DIR, MODEL_PRICES, TOOL_DIR, Settings, load_settings, output_dir

SELF = TOOL_DIR.name


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def brief_markdown(snap: dict) -> str:
    b = snap.get("brief") or {}
    lines = [f"# {snap.get('title', 'Autopilot run')}", "", f"_Run {snap['id']} ({snap['mode']}), started {snap['started']}._", "",
             f"**{b.get('headline', '')}**", ""]
    lines += [f"- {x['text']}" for x in b.get("bullets", [])]
    if b.get("gaps"):
        lines += ["", "## Gaps", ""] + [f"- {g}" for g in b["gaps"]]
    lines += ["", "## Steps", ""]
    for e in snap.get("events", []):
        if e["type"] == "result":
            lines.append(f"- {e.get('step')} {e.get('server')}.{e.get('tool')}: {'ok' if e.get('ok') else 'failed'}: {e.get('summary', '')}")
    return "\n".join(lines) + "\n"


class AutopilotApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[Dict[str, str]] = None,
                 out_dir: Optional[Path] = None, engine: Optional[Engine] = None, settings: Optional[Settings] = None, speed: float = 1.0):
        self.demo = demo
        self.s = settings or load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = env or {}
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        (self.out_dir / "runs").mkdir(parents=True, exist_ok=True)
        self._engine = engine
        self.speed = speed
        self.runs: Dict[str, agent.Run] = {}
        self.order: List[str] = []
        self.lock = threading.Lock()
        self._restore_history()

    def _restore_history(self) -> None:
        """Restore completed local logs so a restart does not hide saved briefs."""
        for path in sorted((self.out_dir / "runs").glob("*.json"), reverse=True)[:20]:
            try:
                snap = json.loads(path.read_text(encoding="utf-8"))
                rid = snap["id"]
                if (not isinstance(rid, str) or rid != path.stem or snap["cadence"] not in CADENCES
                        or snap["mode"] not in ("live", "replay") or snap["status"] not in ("done", "failed")
                        or not isinstance(snap["events"], list)):
                    continue
                run = agent.Run(rid, snap["cadence"], snap["mode"])
                run.events, run.status = snap["events"], snap["status"]
                run.started, run.brief = snap["started"], snap.get("brief")
                run.usage = snap.get("claude_usage") or {}
                run.guard.injection_flags = [(f["where"], f["phrase"]) for f in snap.get("injection_flags", [])]
                self.runs[rid] = run
                self.order.append(rid)
            except (OSError, ValueError, KeyError, TypeError):
                continue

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
        return self._engine if self.ai_mode() == "live" else None

    def recorded(self, cadence: str) -> Optional[dict]:
        path = DEMO_DIR / "recorded" / f"{cadence}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------------ runs

    def start(self, cadence: str, mode: str = "live", wait: bool = False) -> agent.Run:
        if cadence not in CADENCES:
            raise ValueError("cadence must be monday, midweek or friday")
        if mode not in ("live", "replay"):
            raise ValueError("mode must be live or replay")
        rec = self.recorded(cadence) if mode == "replay" else None
        if mode == "replay" and rec is None:
            raise ValueError("no recorded run for that cadence")
        run = agent.Run(datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2), cadence, mode)
        with self.lock:
            self.runs[run.id] = run
            self.order.insert(0, run.id)
        if mode == "replay":
            target = lambda: agent.replay(run, rec, self.speed, on_done=self._finished)  # noqa: E731
        else:
            eng = self.engine()
            target = lambda: agent.execute(run, self.s, self.demo, SELF, engine=eng, planner="claude" if eng else "rules",  # noqa: E731
                                           on_done=self._finished)
        if wait:
            target()
        else:
            threading.Thread(target=target, daemon=True).start()
        return run

    def _finished(self, run: agent.Run) -> None:
        snap = run.snapshot()
        (self.out_dir / "runs" / f"{run.id}.json").write_bytes(json.dumps(snap, ensure_ascii=False, indent=1, default=str).encode("utf-8"))
        exports = self.out_dir / "exports"
        exports.mkdir(parents=True, exist_ok=True)
        (exports / f"brief-{run.cadence}-{run.id}.md").write_bytes(brief_markdown(snap).encode("utf-8"))
        b = snap.get("brief") or {}
        latest = {"tool": "autopilot-pm", "generated_at": run.started, "demo": self.demo, "ai": self.ai_mode(), "run_id": run.id,
                  "cadence": run.cadence, "mode": run.mode, "status": run.status, "headline": b.get("headline", ""),
                  "bullets": [x["text"] for x in b.get("bullets", [])], "gaps": b.get("gaps", []),
                  "calls": sum(1 for e in snap["events"] if e["type"] == "result" and e.get("ok")),
                  "siblings_used": sorted({e["server"] for e in snap["events"] if e["type"] == "result"}),
                  "claude_usage": snap.get("claude_usage") or {}, "injection_flags": snap.get("injection_flags") or []}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, ensure_ascii=False, indent=1).encode("utf-8"))

    def run_view(self, rid: str, since: int = 0) -> Optional[dict]:
        run = self.runs.get(rid)
        if run is None:
            return None
        evs = run.since(since)
        return {"id": run.id, "cadence": run.cadence, "title": CADENCES[run.cadence]["title"], "mode": run.mode, "status": run.status,
                "events": evs, "next": since + len(evs), "brief": run.brief if run.status != "running" else None,
                "injection_flags": len(run.guard.injection_flags)}

    def history(self) -> List[dict]:
        out = []
        for rid in self.order[:20]:
            r = self.runs[rid]
            out.append({"id": rid, "cadence": r.cadence, "title": CADENCES[r.cadence]["title"], "mode": r.mode, "status": r.status, "started": r.started,
                        "calls": sum(1 for e in r.events if e["type"] == "result" and e.get("ok"))})
        return out

    def siblings(self) -> List[dict]:
        rows = []
        known: Dict[str, dict] = {}
        for rid in self.order:
            for e in self.runs[rid].events:
                if e["type"] == "connect" and e.get("server") not in known:
                    known[e["server"]] = e
        for c in CADENCES:
            rec = self.recorded(c) or {}
            for e in rec.get("events", []):
                if e["type"] == "connect" and e.get("server") not in known:
                    known[e["server"]] = dict(e, recorded=True)
        for sb in agent.discover(self.s, SELF):
            e = known.get(sb.folder)
            rows.append({"folder": sb.folder, "name": sb.name, "number": sb.number, "present": True,
                         "status": ("connected" if e and e.get("ok") else "failed" if e else "not yet contacted"),
                         "tools": (e or {}).get("tools") or [], "detail": (e or {}).get("summary", "")})
        present = {r["folder"] for r in rows}
        for f, e in known.items():
            if f not in present:
                rows.append({"folder": f, "name": f[3:].replace("-", " ").title(), "number": int(f[:2]), "present": False, "status": "missing",
                             "tools": e.get("tools") or [], "detail": "In the recorded demo, but not installed here."})
        return sorted(rows, key=lambda r: r["number"])

    def status(self) -> dict:
        return {"app": "Autopilot PM", "demo": self.demo, "ai": self.ai_mode(), "siblings_found": len(agent.discover(self.s, SELF)),
                "cadences": [{"id": k, "title": v["title"], "when": v["when"], "goal": v["goal"], "recorded": self.recorded(k) is not None}
                             for k, v in CADENCES.items()]}

    # ------------------------------------------------------------------ API

    def handle_api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "siblings", 1):
            return 200, {"siblings": self.siblings()}
        if route == ("GET", "runs", 1):
            return 200, {"runs": self.history()}
        if route == ("POST", "run", 1):
            try:
                run = self.start(str(body.get("cadence", "")), str(body.get("mode", "live")))
            except ValueError as exc:
                return 400, {"error": str(exc)}
            return 200, {"id": run.id}
        if route == ("GET", "run", 2):
            try:
                since = max(0, int(query.get("since", "0")))
            except ValueError:
                return 400, {"error": "since must be a number"}
            v = self.run_view(parts[1], since)
            return (200, v) if v else (404, {"error": "no such run"})
        if route == ("POST", "export", 2):
            r = self.runs.get(parts[1])
            if r is None or r.status == "running":
                return 404, {"error": "no finished run with that id"}
            name = f"brief-{r.cadence}-{r.id}.md"
            return 200, {"ok": True, "url": f"/exports/{name}"}
        return 404, {"error": "unknown API endpoint"}
