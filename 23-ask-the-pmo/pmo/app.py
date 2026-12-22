"""Ask the PMO's application object: builds the local database, answers questions, keeps the dashboard, serves the API."""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import ask, db, first_run
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_TODAY, MODEL_PRICES, SAVED_CLAUDE, TOOL_DIR, Settings, load_settings, output_dir, update_ini
from .connectors import jira
from .env import load_env, save_secrets
from .first_run import env_file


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
        # The public demo always replays saved answers. Only explicitly injected
        # clients (offline evals or the opt-in live suite) can use the AI path.
        if demo and client is None:
            self.env.pop("ANTHROPIC_API_KEY", None)
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop("ANTHROPIC_API_KEY", None)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.my_data = TOOL_DIR / "my_data"
        self._client = client
        self._engine: Optional[Engine] = None
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.counts: Dict[str, int] = {}
        self.warnings: List[str] = []
        self.history: List[dict] = []
        self.today = DEMO_TODAY if demo else date.today().isoformat()
        self.db_path = self.out_dir / "demo.db" if demo else self.my_data / "pmo.db"
        self.csv_dir = DEMO_DIR / "csv" if demo else self.my_data / "csv"
        self.pins_path = self.out_dir / ("dashboard-demo.json" if demo else "dashboard.json")
        self.saved = json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")) if demo else {"pairs": [], "default_pins": []}

    # ------------------------------------------------------------------ setup

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.demo and self._client is None:
            return "saved"
        if self._client is not None or (self.env.get("ANTHROPIC_API_KEY") and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = Engine(self.env.get("ANTHROPIC_API_KEY", ""), self.s.model, MODEL_PRICES,
                                  cache_dir=self.out_dir / "claude_cache", client=self._client)
        return self._engine

    def load(self) -> None:
        with self.lock:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.demo and self.s.jira_site and self.s.jira_projects and self.env.get(jira.SECRET) and not (self.csv_dir / "issues.csv").is_file():
                self._pull_jira()
            self.counts = db.build(self.db_path, self.csv_dir)
            self.guard = GuardLog()
            for t, cols in db.SCHEMA.items():  # scan the free-text columns for instructions aimed at the model
                for c, ty, _ in cols:
                    if ty == "TEXT" and c in ("next_step", "name", "company"):
                        for r in db.run_query(self.db_path, f"SELECT {cols[0][0]}, {c} FROM {t}", 100000)["rows"]:
                            if isinstance(r[1], str):
                                self.guard.scan(f"{t} {r[0]}", r[1])
        self.write_latest()

    def _pull_jira(self) -> None:
        try:
            issues = jira.fetch(self.s.jira_site, self.s.jira_email, self.env[jira.SECRET], self.s.jira_projects)
            self.csv_dir.mkdir(parents=True, exist_ok=True)
            (self.csv_dir / "issues.csv").write_bytes(jira.to_csv(issues).encode("utf-8"))
        except Exception as exc:
            self.warnings.append(jira.friendly(exc))

    def has_data(self) -> bool:
        return any(self.counts.values())

    # ------------------------------------------------------------------ answering

    def _answer(self, question: str, sql: str, title: str, chart: dict, insight: str, mode: str, res: dict, note: str = "",
                assumptions: str = "") -> dict:
        spans = ask.decorate(insight or ask.describe(res, chart), res)
        out = {"question": question, "sql": res["sql"], "title": title, "chart": chart, "columns": res["columns"], "rows": res["rows"],
               "truncated": res["truncated"], "tables": res["tables"], "mode": mode if insight else "rules", "note": note,
               "assumptions": assumptions, "checks": ["one statement", "SELECT only", "read-only connection", "tables: " + ", ".join(res["tables"])],
               **spans}
        self.history = ([{k: out[k] for k in ("question", "title", "sql", "insight", "mode")}] + self.history)[:20]
        self.write_latest()
        return out

    def ask(self, question: str) -> dict:
        q = (question or "").strip()[:500]
        if not q:
            return {"error": "Type a question."}
        mode = self.ai_mode()
        if mode == "live" and (self._engine is None or self._engine.cost < self.s.max_cost_usd):
            try:
                live = ask.run_live(self.engine(), q, self.db_path, self.guard, self.today, self.s.max_rows)
                note = "" if live["insight"] else "Claude's takeaway failed the number checks, so the code's own summary is shown."
                return self._answer(q, live["sql"], live["title"], live["chart"], live["insight"], "claude", live["result"], note, live["assumptions"])
            except db.QueryError as exc:
                return {"question": q, "error": str(exc), "mode": "claude"}
            except Exception as exc:
                return {"question": q, "error": f"Claude was not available ({type(exc).__name__}). You can still write SQL in the SQL tab.", "mode": "off"}
        best, close = ask.match_saved(q, self.saved.get("pairs", []))
        if best is not None:
            res = db.run_query(self.db_path, best["sql"], self.s.max_rows)
            if not ask.sql_problems(best, self.db_path) and not ask.insight_problems(best, res):
                return self._answer(best["question"], best["sql"], best["title"], best["chart"], best["insight"], "saved", res,
                                    "" if best["question"].lower() == q.lower() else f'Answered with the closest saved question: "{best["question"]}".')
        why = ("The offline demo answers its saved questions only. Run without --demo and add a Claude key for new questions, or use the SQL tab." if self.demo else
               "Claude is off (no API key, or --no-ai). Write the query yourself in the SQL tab, or add a key.")
        return {"question": q, "error": why, "suggestions": [p["question"] for p in close], "mode": "off"}

    def query(self, sql: str, chart: Optional[dict] = None, title: str = "") -> dict:
        try:
            res = db.run_query(self.db_path, sql, self.s.max_rows)
        except db.QueryError as exc:
            return {"error": str(exc)}
        chart = chart if isinstance(chart, dict) and chart.get("type") in ask.CHART_TYPES else self.guess_chart(res)
        return self._answer(title or "Your query", sql, title or "Your query", chart, "", "sql", res)

    @staticmethod
    def guess_chart(res: dict) -> dict:
        cols, rows = res["columns"], res["rows"]
        if len(cols) == 1 and len(rows) == 1:
            return {"type": "number", "x": "", "y": cols}
        nums = [c for i, c in enumerate(cols) if rows and isinstance(rows[0][i], (int, float))]
        texts = [c for c in cols if c not in nums]
        if texts and nums and len(rows) <= 40:
            x = texts[0]
            kind = "line" if rows and isinstance(rows[0][cols.index(x)], str) and rows[0][cols.index(x)][:2] in ("19", "20") else "bar"
            return {"type": kind, "x": x, "y": nums[:1]}
        return {"type": "table", "x": "", "y": []}

    # ------------------------------------------------------------------ dashboard

    def pins(self) -> List[dict]:
        if self.pins_path.is_file():
            try:
                return json.loads(self.pins_path.read_text(encoding="utf-8"))
            except ValueError:
                return []
        pairs = self.saved.get("pairs", [])
        return [{"id": f"p{i}", "title": pairs[i]["title"], "sql": pairs[i]["sql"], "chart": pairs[i]["chart"], "question": pairs[i]["question"]}
                for i in self.saved.get("default_pins", []) if i < len(pairs)]

    def dashboard(self) -> dict:
        tiles = []
        for p in self.pins():
            try:
                res = db.run_query(self.db_path, p["sql"], self.s.max_rows)
                tiles.append({**p, "columns": res["columns"], "rows": res["rows"], **ask.decorate(ask.describe(res, p["chart"]), res)})
            except db.QueryError as exc:
                tiles.append({**p, "error": str(exc)})
        return {"tiles": tiles}

    def pin(self, body: dict) -> Tuple[bool, str]:
        sql, chart = body.get("sql"), body.get("chart")
        if not isinstance(sql, str) or not isinstance(chart, dict):
            return False, "pin needs sql and chart"
        try:
            db.run_query(self.db_path, sql, 1)
        except db.QueryError as exc:
            return False, str(exc)
        pins = self.pins()
        pid = "p" + hashlib.sha256(sql.encode("utf-8")).hexdigest()[:10]
        if any(p["id"] == pid for p in pins):
            return True, "Already on the dashboard."
        pins.append({"id": pid, "title": str(body.get("title") or "Pinned query")[:120], "sql": sql,
                     "chart": {"type": chart.get("type", "table"), "x": str(chart.get("x", "")), "y": [str(y) for y in chart.get("y") or []]},
                     "question": str(body.get("question") or "")[:500]})
        self.pins_path.write_bytes(json.dumps(pins, indent=1, ensure_ascii=False).encode("utf-8"))
        self.write_latest()
        return True, "Pinned to the dashboard."

    def unpin(self, pid: str) -> bool:
        pins = self.pins()
        keep = [p for p in pins if p["id"] != pid]
        self.pins_path.write_bytes(json.dumps(keep, indent=1, ensure_ascii=False).encode("utf-8"))
        self.write_latest()
        return len(keep) < len(pins)

    # ------------------------------------------------------------------ status, output, data

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "today": self.today, "counts": self.counts, "has_data": self.has_data(),
                "saved_questions": [p["question"] for p in self.saved.get("pairs", [])], "warnings": self.warnings,
                "schema": {t: [{"name": c, "type": ty, "note": n} for c, ty, n in cols] for t, cols in db.SCHEMA.items()},
                "jira": {"site": self.s.jira_site, "email": self.s.jira_email, "projects": self.s.jira_projects, "token_saved": bool(self.env.get(jira.SECRET))},
                "usage": self._engine.telemetry.summary() if self._engine else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}

    def write_latest(self) -> Path:
        data = {"tool": APP_NAME, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(),
                "tables": self.counts, "recent_answers": self.history, "dashboard": [{k: p[k] for k in ("id", "title", "sql", "question")} for p in self.pins()],
                "claude_usage": self._engine.telemetry.summary() if self._engine else None, "injection_flags": len(self.guard.injection_flags)}
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=1, ensure_ascii=False, default=str).encode("utf-8"))
        return path

    def import_csv(self, table: str, text: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo cannot import files. Run python3 run.py (without --demo) to use your own data."
        if table not in db.SCHEMA:
            return False, "Unknown table."
        try:
            rows = db.load_csv(table, text or "")
        except ValueError as exc:
            return False, str(exc)
        self.csv_dir.mkdir(parents=True, exist_ok=True)
        (self.csv_dir / f"{table}.csv").write_bytes(text.encode("utf-8"))
        self.load()
        return True, f"Loaded {len(rows)} row(s) into {table}."

    def connect_jira(self, fields: Dict[str, str]) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo cannot connect to Jira. Run python3 run.py (without --demo) to use your own data."
        token = (fields.get("token") or "").strip() or self.env.get(jira.SECRET, "")
        ok, detail = jira.test(fields.get("site", ""), fields.get("email", ""), token)
        if not ok:
            return ok, detail
        if fields.get("token"):
            save_secrets(env_file(TOOL_DIR), {jira.SECRET: token})
            self.env[jira.SECRET] = token
        update_ini(self.settings_path, "jira", {"site": jira.site_of(fields.get("site", "")), "email": fields.get("email", ""), "projects": fields.get("projects", "")})
        self.s = load_settings(self.settings_path)
        self.warnings = []
        self._pull_jira()
        self.load()
        return (not self.warnings), (self.warnings[-1] if self.warnings else f"{detail} Loaded {self.counts.get('issues', 0)} issues.")

    # ------------------------------------------------------------------ HTTP API

    def handle(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("POST", "ask", 1):
            q = body.get("question")
            if not isinstance(q, str):
                return 400, {"error": "question must be a string"}
            return 200, self.ask(q)
        if route == ("POST", "query", 1):
            if not isinstance(body.get("sql"), str):
                return 400, {"error": "sql must be a string"}
            return 200, self.query(body["sql"], body.get("chart"), str(body.get("title") or ""))
        if route == ("GET", "dashboard", 1):
            return 200, self.dashboard()
        if route == ("POST", "pin", 1):
            ok, detail = self.pin(body)
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "unpin", 2):
            return 200, {"ok": self.unpin(parts[1])}
        if route == ("POST", "import", 2):
            if not isinstance(body.get("csv"), str):
                return 400, {"error": "csv must be a string"}
            ok, detail = self.import_csv(parts[1], body["csv"])
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "connect", 2) and parts[1] == "jira":
            fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
            ok, detail = self.connect_jira({k: str(v) for k, v in fields.items()})
            return 200, {"ok": ok, "detail": detail}
        return 404, {"error": "unknown API endpoint"}
