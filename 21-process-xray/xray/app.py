"""Process X-Ray's application object: loads the event log, runs the analysis, talks to Claude, answers the API."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import first_run, insights
from .claude_engine import ClaudeError, Engine, GuardLog, scan_injection
from .config import (APP_NAME, DEMO_FIXTURE, DEMO_NOW, DEMO_PROJECTS, MODEL_PRICES, SAVED_CLAUDE, TOOL_DIR, Settings, load_settings,
                     output_dir, update_ini)
from .connectors import jira
from .env import load_env, save_secrets
from .first_run import env_file
from .mining import EventLog, Model, analyse, case_detail, from_csv

FILTER_KEYS = ("client", "type", "priority", "team", "variant", "since", "until")


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class App:
    NAME = APP_NAME

    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False,
                 env: Optional[Dict[str, str]] = None, out_dir: Optional[Path] = None, client: Any = None):
        self.demo = demo
        self.settings_path = settings_path or (TOOL_DIR / "settings.ini")
        self.s: Settings = load_settings(None if demo else self.settings_path)
        self.no_ai = no_ai
        self.env = dict(env if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent]))
        if demo:
            # A normal demo never spends API credit or exposes configured connections.
            self.env.pop("ANTHROPIC_API_KEY", None)
            self.env.pop(jira.SECRET, None)
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop("ANTHROPIC_API_KEY", None)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.my_data = TOOL_DIR / "my_data"
        self._client = client
        self._engine: Optional[Engine] = None
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.log = EventLog()
        self.source = "none"
        self.warnings: List[str] = []
        self.model = Model(list(self.s.flow), list(self.s.optional), list(self.s.side))
        self.now = DEMO_NOW if demo else datetime.now(timezone.utc)
        self._explain_cache: Dict[str, dict] = {}
        self.last_trace: List[dict] = []

    # ------------------------------------------------------------------ setup

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self._client is not None:
            return "live"
        if self.demo:
            return "saved"
        return "live" if self.env.get("ANTHROPIC_API_KEY") and anthropic_installed() else "off"

    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = Engine(self.env.get("ANTHROPIC_API_KEY", ""), self.s.model, MODEL_PRICES,
                                  cache_dir=self.out_dir / "claude_cache", client=self._client)
        return self._engine

    def budget_ok(self) -> bool:
        return self._engine is None or self._engine.cost < self.s.max_cost_usd

    def load(self) -> None:
        with self.lock:
            self.warnings = []
            if self.demo:
                self.log = jira.from_fixture(DEMO_FIXTURE, DEMO_PROJECTS)
                self.source = "demo"
            else:
                csv_path = self.my_data / "event_log.csv"
                if csv_path.is_file():
                    try:
                        self.log, skipped = from_csv(csv_path.read_text(encoding="utf-8", errors="replace"), "csv")
                        self.source = "csv"
                        if skipped:
                            self.warnings.append(f"{len(skipped)} row(s) of event_log.csv were skipped (missing case, activity or time).")
                    except ValueError as exc:
                        self.warnings.append(str(exc))
                elif self.jira_ready():
                    self._fetch_jira()
            self.guard = GuardLog()
            insights.scan_all(self.log, self.guard)
            self._explain_cache = {}
            self.write_latest(retain_explanation=False)

    def jira_ready(self) -> bool:
        return bool(self.s.jira_site and self.s.jira_email and self.s.jira_projects and self.env.get(jira.SECRET))

    def _fetch_jira(self) -> None:
        try:
            self.log = jira.fetch(self.s.jira_site, self.s.jira_email, self.env.get(jira.SECRET, ""), self.s.jira_projects,
                                  self.s.jira_days, self.s.project_names)
            self.source = "jira"
        except Exception as exc:
            self.warnings.append(jira.friendly(exc))

    # ------------------------------------------------------------------ analysis

    def analysis(self, filters: Optional[Dict[str, str]] = None) -> dict:
        with self.lock:
            f = {k: v for k, v in (filters or {}).items() if k in FILTER_KEYS and v}
            result = analyse(self.log, self.model, self.now, f) if self.log.cases else None
        return result or {}

    def explain(self, filters: Optional[Dict[str, str]] = None) -> dict:
        f = {k: v for k, v in (filters or {}).items() if k in FILTER_KEYS and v}
        key = json.dumps(f, sort_keys=True) + json.dumps(self.model.api())
        if key in self._explain_cache:
            return self._explain_cache[key]
        result = self.analysis(f)
        if not result or not result.get("summary", {}).get("cases"):
            return {"mode": "none", "headline": "", "findings": [], "recommendations": []}
        mode, note = self.ai_mode(), ""
        answer: Optional[dict] = None
        if mode == "live" and self.budget_ok():
            try:
                answer, ok = insights.run_explain(self.engine(), result, self.log, self.guard)
                if not ok:
                    answer, note = None, "Claude's findings failed the number checks twice, so the rule-based findings are shown."
            except (ClaudeError, Exception) as exc:  # any API problem: fall back, never break the page
                answer, note = None, f"Claude was not available ({type(exc).__name__}); showing the rule-based findings."
        elif mode == "saved" and not f and self.model == Model(self.s.flow, self.s.optional, self.s.side):
            saved = json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")).get("explain")
            if saved and not insights.explain_problems(saved, result, self.log):
                answer = saved
            else:
                note = "The saved example no longer matches the data, so the rule-based findings are shown."
        if answer is None:
            answer = insights.rule_findings(result)
            used = "rules"
            if mode == "saved" and not note:
                note = "Demo: Claude's saved X-Ray covers the whole log with the default flow. For this view, the rule-based findings are shown."
        else:
            used = "claude" if mode == "live" else "saved"
        out = insights.decorate(answer, result)
        out.update({"mode": used, "note": note, "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]})
        self._explain_cache[key] = out
        if not f:
            self.write_latest(out)
        return out

    def ask(self, question: str, filters: Optional[Dict[str, str]] = None) -> dict:
        question = (question or "").strip()[:500]
        if not question:
            return {"answer": "Type a question about the process.", "cases": [], "mode": "search"}
        result = self.analysis(filters)
        if not result:
            return {"answer": "No event log is loaded yet.", "cases": [], "mode": "search"}
        mode = self.ai_mode()
        if mode == "live" and self.budget_ok():
            try:
                raw, trace, problems = insights.run_ask(self.engine(), question, result, self.log, self.guard)
                self.last_trace = trace
                if not problems:
                    extra = [t["result"] for t in trace]
                    out = insights.decorate({"answer": raw.get("answer", ""), "cases": raw.get("cases", [])}, result, extra)
                    out.update({"mode": "claude", "tool_calls": len(trace)})
                    self.write_latest()
                    return out
            except Exception:
                pass
            out = insights.decorate(insights.search_answer(question, result), result)
            out["note"] = "Claude's answer failed the checks, so the matching computed facts are shown."
            return out
        if mode == "saved" and not any((filters or {}).values()) and self.model == Model(self.s.flow, self.s.optional, self.s.side):
            for item in json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")).get("ask", []):
                if item["question"].strip().lower() == question.lower():
                    base = self.analysis({})
                    if not insights.ask_problems({"answer": item["answer"], "cases": item["cases"]}, base, self.log):
                        out = insights.decorate({"answer": item["answer"], "cases": item["cases"]}, base)
                        out.update({"mode": "claude", "saved": True})
                        return out
        out = insights.decorate(insights.search_answer(question, result), result)
        if mode == "saved":
            qs = "; ".join(f'"{x["question"]}"' for x in json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")).get("ask", []))
            out["note"] = f"The demo has saved Claude answers for {qs}. For other questions Claude is off, so the matching computed facts are shown."
        return out

    # ------------------------------------------------------------------ status and output

    def status(self) -> dict:
        s = self.analysis({}).get("summary", {}) if self.log.cases else {}
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "source": self.source, "cases": s.get("cases", 0),
                "warnings": self.warnings, "model": self.model.api(),
                "jira": {"site": self.s.jira_site, "email": self.s.jira_email, "projects": self.s.jira_projects,
                         "token_saved": bool(self.env.get(jira.SECRET)), "ready": self.jira_ready()},
                "usage": self._engine.telemetry.summary() if self._engine else None,
                "injection_flags": len(self.guard.injection_flags)}

    def write_latest(self, explanation: Optional[dict] = None, retain_explanation: bool = True) -> Path:
        result = self.analysis({}) if self.log.cases else {}
        data = {"tool": APP_NAME, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo,
                "source": self.source, "ai": self.ai_mode(), "summary": result.get("summary", {}),
                "bottlenecks": [a for a in result.get("activities", []) if a["name"] in result.get("bottlenecks", [])],
                "rework_loops": result.get("loops", []), "deviations": result.get("deviations", [])[:10],
                "drivers": result.get("drivers", []), "variants": [{k: v[k] for k in ("id", "steps", "cases", "share", "median_days", "conforming")}
                                                                   for v in result.get("variants", [])[:10]],
                "model": self.model.api(),
                "claude_usage": self._engine.telemetry.summary() if self._engine else None,
                "injection_flags": len(self.guard.injection_flags)}
        if explanation is not None:
            data["xray"] = {"mode": explanation.get("mode"), "headline": explanation.get("headline"),
                            "findings": [{k: f.get(k) for k in ("title", "detail", "activity", "severity", "evidence_cases")} for f in explanation.get("findings", [])]}
        elif retain_explanation:
            old = self.out_dir / "latest.json"
            try:
                prev = json.loads(old.read_text(encoding="utf-8")) if old.is_file() else {}
                if prev.get("source") == self.source and prev.get("xray"):
                    data["xray"] = prev["xray"]
            except ValueError:
                pass
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=1, ensure_ascii=False, default=str).encode("utf-8"))
        return path

    # ------------------------------------------------------------------ changes from the page

    def set_model(self, flow: List[str], optional: List[str], side: List[str]) -> Tuple[bool, str]:
        flow = [str(x).strip()[:60] for x in flow if str(x).strip()]
        if len(flow) < 2:
            return False, "The intended flow needs at least two steps."
        if len(set(flow)) != len(flow):
            return False, "Each step can appear once in the intended flow."
        with self.lock:
            self.model = Model(flow, [x for x in optional if x in flow and x not in (flow[0], flow[-1])],
                               [str(x).strip()[:60] for x in side if str(x).strip() and x not in flow])
            self._explain_cache = {}
        if not self.demo:
            update_ini(self.settings_path, "process", {"intended_flow": " > ".join(flow), "optional_steps": ", ".join(self.model.optional),
                                                       "side_states": ", ".join(self.model.side)})
        self.write_latest(retain_explanation=False)
        return True, "Intended flow updated."

    def import_csv(self, text: str) -> Tuple[bool, str]:
        try:
            log, skipped = from_csv(text or "", "csv")
        except ValueError as exc:
            return False, str(exc)
        with self.lock:
            was_demo = self.demo
            self.log, self.source, self.demo = log, "csv", False
            if was_demo:
                self.no_ai = True
            self.now = datetime.now(timezone.utc)
            self.my_data.mkdir(parents=True, exist_ok=True)
            pending = self.my_data / "event_log.csv.pending"
            pending.write_bytes(text.encode("utf-8"))
            pending.replace(self.my_data / "event_log.csv")
            acts = {e.activity for c in log.cases.values() for e in c.events}
            if not set(self.model.flow) <= acts:  # a different process: start from the most common path
                counts: Dict[tuple, int] = {}
                for c in log.cases.values():
                    counts[tuple(c.trace)] = counts.get(tuple(c.trace), 0) + 1
                top = max(counts.items(), key=lambda kv: kv[1])[0]
                flow = list(dict.fromkeys(top))
                self.model = Model(flow, [], [])
            update_ini(self.settings_path, "process", {"intended_flow": " > ".join(self.model.flow),
                       "optional_steps": ", ".join(self.model.optional), "side_states": ", ".join(self.model.side)})
            self.guard = GuardLog()
            insights.scan_all(self.log, self.guard)
            self._explain_cache = {}
        self.write_latest(retain_explanation=False)
        n = len(log.cases)
        return True, f"Loaded {n} case(s) and {log.n_events} event(s)" + (f"; skipped {len(skipped)} incomplete row(s)." if skipped else ".")

    def connect_jira(self, fields: Dict[str, str]) -> Tuple[bool, str]:
        site, email = jira.site_of(fields.get("site", "")), (fields.get("email") or "").strip()
        token = (fields.get("token") or "").strip() or self.env.get(jira.SECRET, "")
        projects = [p.strip().upper() for p in (fields.get("projects") or "").split(",") if p.strip()]
        if self.demo:
            return False, "The demo cannot connect to Jira. Run python3 run.py (without --demo) to use your own data."
        ok, detail = jira.test(site, email, token)
        if not ok:
            return ok, detail
        if fields.get("token"):
            save_secrets(env_file(TOOL_DIR), {jira.SECRET: token})
            self.env[jira.SECRET] = token
        update_ini(self.settings_path, "jira", {"site": site, "email": email, "projects": ", ".join(projects)})
        self.s = load_settings(self.settings_path)
        if not projects:
            return True, detail + " Now list the project keys to analyse."
        with self.lock:
            self._fetch_jira()
            self.guard = GuardLog()
            insights.scan_all(self.log, self.guard)
            self._explain_cache = {}
        self.write_latest(retain_explanation=False)
        return (not self.warnings), (self.warnings[-1] if self.warnings else f"{detail} Loaded {len(self.log.cases)} issue(s).")

    # ------------------------------------------------------------------ HTTP API

    def handle(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        # Keep a request's facts and findings on the same data/model revision.
        with self.lock:
            return self._handle(method, parts, query, body)

    def _handle(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        route = (method, parts[0] if parts else "", len(parts))
        filters = {k: query.get(k, "") for k in FILTER_KEYS}
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "analysis", 1):
            return 200, self.analysis(filters)
        if route == ("GET", "case", 2):
            d = case_detail(self.log, parts[1], self.model, self.now)
            if d is None:
                return 404, {"error": "no such case"}
            d["summary_flags"] = scan_injection(d["summary"])
            return 200, d
        if route == ("GET", "xray", 1):
            return 200, self.explain(filters)
        if route == ("POST", "ask", 1):
            q = body.get("question")
            if not isinstance(q, str):
                return 400, {"error": "question must be a string"}
            f = body.get("filters") if isinstance(body.get("filters"), dict) else {}
            return 200, self.ask(q, {k: str(v) for k, v in f.items()})
        if route == ("POST", "model", 1):
            flow, opt, side = body.get("flow"), body.get("optional") or [], body.get("side") or []
            if not isinstance(flow, list) or not isinstance(opt, list) or not isinstance(side, list):
                return 400, {"error": "flow, optional and side must be lists"}
            ok, detail = self.set_model(flow, opt, side)
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "import", 1):
            text = body.get("csv")
            if not isinstance(text, str):
                return 400, {"error": "csv must be a string"}
            ok, detail = self.import_csv(text)
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "connect", 2) and parts[1] == "jira":
            fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
            ok, detail = self.connect_jira({k: str(v) for k, v in fields.items()})
            return 200, {"ok": ok, "detail": detail}
        return 404, {"error": "unknown API endpoint"}
