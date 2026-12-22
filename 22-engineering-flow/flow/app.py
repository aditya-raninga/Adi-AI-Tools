"""Engineering Flow's application object: loads delivery data, computes the metrics, talks to Claude, answers the API."""
from __future__ import annotations

import json
import os
import threading
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import first_run, insights
from .claude_engine import Engine, GuardLog, scan_injection
from .config import (APP_NAME, DEMO_GITHUB, DEMO_JIRA, DEMO_NOW, DEMO_TEAMS, DONE_STATUSES, MODEL_PRICES, SAVED_CLAUDE, TOOL_DIR, Settings,
                     load_settings, output_dir, update_ini)
from .connectors import files, github, jira
from .env import load_env, save_secrets
from .first_run import env_file
from .metrics import compute, pr_detail
from .models import Dataset, link_deploys

WEEKS = (4, 8, 12)


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def load_demo() -> Dataset:
    ds = Dataset(source="demo")
    github.from_fixture(DEMO_GITHUB, DEMO_TEAMS, ds)
    jira.from_fixture(DEMO_JIRA, DEMO_TEAMS, ds)
    link_deploys(ds)
    return ds


class App:
    NAME = APP_NAME

    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False,
                 env: Optional[Dict[str, str]] = None, out_dir: Optional[Path] = None, client: Any = None):
        self.demo = demo
        self.settings_path = settings_path or (TOOL_DIR / "settings.ini")
        self.s: Settings = load_settings(None if demo else self.settings_path)
        self.no_ai = no_ai
        self.env = {} if demo else dict(env if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent]))
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop("ANTHROPIC_API_KEY", None)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.my_data = TOOL_DIR / "my_data"
        self._client = client
        self._engine: Optional[Engine] = None
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.ds = Dataset()
        self.warnings: List[str] = []
        self.now = DEMO_NOW if demo else datetime.now(timezone.utc)
        self._cache: Dict[str, dict] = {}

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

    def teams(self) -> Dict[str, str]:
        return {**DEMO_TEAMS, **self.s.teams} if self.demo else dict(self.s.teams)

    def load(self) -> None:
        with self.lock:
            self.warnings = []
            if self.demo:
                self.ds = load_demo()
            else:
                ds = Dataset(source="")
                srcs = []
                for kind in files.KINDS:
                    p = self.my_data / f"{kind}.csv"
                    if p.is_file():
                        try:
                            files.import_csv(kind, p.read_text(encoding="utf-8", errors="replace"), ds)
                            srcs.append("csv")
                        except ValueError as exc:
                            self.warnings.append(f"{p.name}: {exc}")
                if not ds.prs and self.s.github_owner and self.s.github_repos and self.env.get(github.SECRET):
                    try:
                        github.fetch(self.s.github_owner, self.s.github_repos, self.env[github.SECRET], self.teams(), self.s.days, self.s.github_env, ds)
                        srcs.append("github")
                    except Exception as exc:
                        self.warnings.append(github.friendly(exc))
                if not ds.issues and self.s.jira_site and self.s.jira_projects and self.env.get(jira.SECRET):
                    try:
                        jira.fetch(self.s.jira_site, self.s.jira_email, self.env[jira.SECRET], self.s.jira_projects, self.s.days, self.teams(), ds)
                        srcs.append("jira")
                    except Exception as exc:
                        self.warnings.append(jira.friendly(exc))
                link_deploys(ds)
                ds.source = "+".join(dict.fromkeys(srcs)) or "none"
                self.ds = ds
            self.guard = GuardLog()
            insights.scan_all(self.ds, self.guard)
            self._cache = {}
        self.write_latest(preserve_review=False)

    def has_data(self) -> bool:
        return bool(self.ds.prs or self.ds.issues or self.ds.deploys)

    # ------------------------------------------------------------------ metrics and Claude

    def metrics(self, team: str = "", weeks: int = 12) -> dict:
        weeks = weeks if weeks in WEEKS else 12
        with self.lock:
            return compute(self.ds, self.now, weeks, team, self.s.active, self.s.wait, DONE_STATUSES, self.s.wip_limit)

    def review(self, team: str = "", weeks: int = 12) -> dict:
        key = f"{team}|{weeks}"
        if key in self._cache:
            return self._cache[key]
        r = self.metrics(team, weeks)
        mode, note, answer = self.ai_mode(), "", None
        if mode == "live" and (self._engine is None or self._engine.cost < self.s.max_cost_usd):
            try:
                answer, ok = insights.run_review(self.engine(), r, self.ds, self.guard)
                if not ok:
                    answer, note = None, "Claude's review failed the number checks twice, so the rule-based review is shown."
            except Exception as exc:
                answer, note = None, f"Claude was not available ({type(exc).__name__}); showing the rule-based review."
        elif mode == "saved" and not team and weeks == 12:
            saved = json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")).get("explain")
            if saved and not insights.explain_problems(saved, r, self.ds):
                answer = saved
            else:
                note = "The saved example no longer matches the data, so the rule-based review is shown."
        if answer is None:
            answer, used = insights.rule_review(r), "rules"
            if mode == "saved" and not note:
                note = "Demo: Claude's saved review covers all teams over 12 weeks. For this view, the rule-based review is shown."
        else:
            used = "claude" if mode == "live" else "saved"
        out = insights.decorate(answer, r)
        out.update({"mode": used, "note": note, "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]})
        self._cache[key] = out
        if not team and weeks == 12:
            self.write_latest(out)
        return out

    def ask(self, q: str, team: str = "", weeks: int = 12) -> dict:
        q = (q or "").strip()[:500]
        if not q:
            return {"answer": "Type a question about how the team ships.", "evidence": [], "mode": "search"}
        r = self.metrics(team, weeks)
        mode = self.ai_mode()
        if mode == "live":
            try:
                raw, trace, problems = insights.run_ask(self.engine(), q, r, self.ds, self.guard)
                if not problems:
                    out = insights.decorate({"answer": raw.get("answer", ""), "evidence": raw.get("evidence", [])}, r, [t["result"] for t in trace])
                    out.update({"mode": "claude", "tool_calls": len(trace)})
                    return out
            except Exception:
                pass
            out = insights.decorate(insights.search_answer(q, r), r)
            out["note"] = "Claude's answer failed the checks, so the matching computed metrics are shown."
            return out
        saved = json.loads(SAVED_CLAUDE.read_text(encoding="utf-8")).get("ask", []) if mode == "saved" and not team and weeks == 12 else []
        for item in saved:
            if item["question"].lower() == q.lower():
                base = self.metrics("", 12)
                if not insights.ask_problems(item, base, self.ds):
                    out = insights.decorate({"answer": item["answer"], "evidence": item["evidence"]}, base)
                    out.update({"mode": "claude", "saved": True})
                    return out
        out = insights.decorate(insights.search_answer(q, r), r)
        if mode == "saved" and (team or weeks != 12):
            out["note"] = "Saved demo answers cover all teams over 12 weeks. Showing computed metrics for your selected team and window."
        if saved:
            out["note"] = "The demo has saved Claude answers for " + "; ".join(f'"{x["question"]}"' for x in saved) + ". Otherwise the matching computed metrics are shown."
        return out

    # ------------------------------------------------------------------ status and output

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "source": self.ds.source, "warnings": self.warnings,
                "counts": {"prs": len(self.ds.prs), "deploys": len(self.ds.deploys), "incidents": len(self.ds.incidents), "issues": len(self.ds.issues)},
                "has_data": self.has_data(), "teams": sorted({p.team for p in self.ds.prs} | {i.team for i in self.ds.issues}),
                "github": {"owner": self.s.github_owner, "repos": self.s.github_repos, "token_saved": bool(self.env.get(github.SECRET))},
                "jira": {"site": self.s.jira_site, "email": self.s.jira_email, "projects": self.s.jira_projects, "token_saved": bool(self.env.get(jira.SECRET))},
                "usage": self._engine.telemetry.summary() if self._engine else None, "injection_flags": len(self.guard.injection_flags)}

    def write_latest(self, review: Optional[dict] = None, preserve_review: bool = True) -> Path:
        r = self.metrics("", 12) if self.has_data() else {}
        data = {"tool": APP_NAME, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo,
                "source": self.ds.source, "ai": self.ai_mode(), "window": r.get("window"), "dora": r.get("dora"),
                "cycle": r.get("cycle"), "waits": r.get("waits"), "allocation": r.get("allocation"),
                "wip": {k: (r.get("wip") or {}).get(k) for k in ("items", "limit", "people", "over_limit", "open_prs")},
                "claude_usage": self._engine.telemetry.summary() if self._engine else None,
                "injection_flags": len(self.guard.injection_flags)}
        path = self.out_dir / "latest.json"
        if review is not None:
            data["review"] = {"mode": review.get("mode"), "headline": review.get("headline"),
                              "findings": [{k: f.get(k) for k in ("title", "detail", "metric", "severity", "evidence")} for f in review.get("findings", [])]}
        elif preserve_review and path.is_file():
            try:
                prev = json.loads(path.read_text(encoding="utf-8"))
                if prev.get("source") == self.ds.source and prev.get("review"):
                    data["review"] = prev["review"]
            except ValueError:
                pass
        path.write_bytes(json.dumps(data, indent=1, ensure_ascii=False, default=str).encode("utf-8"))
        return path

    # ------------------------------------------------------------------ changes from the page

    def import_csv(self, kind: str, text: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo cannot import files. Run python3 run.py (without --demo) to use your own data."
        ds = Dataset(prs=list(self.ds.prs), deploys=list(self.ds.deploys), incidents=list(self.ds.incidents), issues=list(self.ds.issues))
        try:
            detail = files.import_csv(kind, text or "", ds)
        except ValueError as exc:
            return False, str(exc)
        self.my_data.mkdir(parents=True, exist_ok=True)
        if self.my_data.is_symlink():
            return False, "The data folder must be a local folder, not a symbolic link."
        target = self.my_data / f"{kind}.csv"
        if target.is_symlink():
            return False, "The data file must not be a symbolic link."
        fd, temporary = tempfile.mkstemp(dir=str(self.my_data), prefix=".import-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(text.encode("utf-8"))
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self.load()
        return True, detail

    def connect(self, system: str, fields: Dict[str, str]) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo cannot connect to real systems. Run python3 run.py (without --demo) to use your own data."
        if system == "github":
            token = (fields.get("token") or "").strip() or self.env.get(github.SECRET, "")
            owner = (fields.get("owner") or "").strip()
            ok, detail = github.test(owner, token)
            if not ok:
                return ok, detail
            if fields.get("token"):
                save_secrets(env_file(TOOL_DIR), {github.SECRET: token})
                self.env[github.SECRET] = token
            update_ini(self.settings_path, "github", {"owner": owner, "repos": fields.get("repos", ""), "environment": fields.get("environment") or "production"})
        elif system == "jira":
            token = (fields.get("token") or "").strip() or self.env.get(jira.SECRET, "")
            ok, detail = jira.test(fields.get("site", ""), fields.get("email", ""), token)
            if not ok:
                return ok, detail
            if fields.get("token"):
                save_secrets(env_file(TOOL_DIR), {jira.SECRET: token})
                self.env[jira.SECRET] = token
            update_ini(self.settings_path, "jira", {"site": jira.site_of(fields.get("site", "")), "email": fields.get("email", ""), "projects": fields.get("projects", "")})
        else:
            return False, "Unknown system."
        self.s = load_settings(self.settings_path)
        self.load()
        return (not self.warnings), (self.warnings[-1] if self.warnings else f"{detail} Loaded {len(self.ds.prs)} PRs and {len(self.ds.issues)} issues.")

    # ------------------------------------------------------------------ HTTP API

    def handle(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        route = (method, parts[0] if parts else "", len(parts))
        team = query.get("team", "") if isinstance(query.get("team", ""), str) else ""
        try:
            weeks = int(query.get("weeks") or 12)
        except ValueError:
            weeks = 12
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "metrics", 1):
            return 200, self.metrics(team, weeks)
        if route == ("GET", "review", 1):
            return 200, self.review(team, weeks if weeks in WEEKS else 12)
        if route == ("GET", "pr", 2):
            d = pr_detail(self.ds, parts[1])
            if d is None:
                return 404, {"error": "no such pull request"}
            d["title_flags"] = scan_injection(d["title"])
            return 200, d
        if route == ("POST", "ask", 1):
            q = body.get("question")
            if not isinstance(q, str):
                return 400, {"error": "question must be a string"}
            return 200, self.ask(q, str(body.get("team") or ""), int(body.get("weeks") or 12) if str(body.get("weeks") or "12").isdigit() else 12)
        if route == ("POST", "import", 2):
            text = body.get("csv")
            if parts[1] not in files.KINDS or not isinstance(text, str):
                return 400, {"error": "import/pull_requests|deployments|issues with a csv string"}
            ok, detail = self.import_csv(parts[1], text)
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "connect", 2):
            fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
            ok, detail = self.connect(parts[1], {k: str(v) for k, v in fields.items()})
            return 200, {"ok": ok, "detail": detail}
        return 404, {"error": "unknown API endpoint"}
