"""The application: plans, analysis, what-if scenarios, Claude, imports and exports. The web server and MCP server call this."""
from __future__ import annotations

import json
import os
import tempfile
import re
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, cpm, sources, wbs
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, DEMO_TODAY, FIXTURES, MODEL_PRICES, Settings, data_dir, load_settings, output_dir


def anthropic_installed() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("anthropic") is not None
    except Exception:
        return False


def _load_saved() -> dict:
    f = DEMO_DIR / "saved_claude.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class ScheduleApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo = demo
        self.s: Settings = load_settings(settings_path) if settings_path else Settings()
        self.env = env or {}
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.saved = _load_saved() if demo else {}
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client, max_tokens=12000)
            except Exception as exc:
                self.warnings.append(f"Claude is not available ({type(exc).__name__}); everything else works.")
        elif not demo and key and not anthropic_installed() and not no_ai:
            self.warnings.append("The Claude add-on is not installed (python3 -m pip install -r requirements.txt); running without Claude.")
        self.projects: Dict[str, cpm.Project] = {}
        self.scenarios: Dict[str, List[dict]] = {}
        self.narratives: Dict[str, dict] = {}
        self._cache: Dict[str, dict] = {}
        self.load()

    # ------------------------------------------------------------------ data

    def today(self) -> date:
        return DEMO_TODAY if self.demo else date.today()

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if (self.demo and not self.no_ai and self.saved) else "off"

    def load(self) -> None:
        folder = DEMO_DIR / "projects" if self.demo else data_dir() / "plans"
        if folder.is_dir():
            for f in sorted(folder.glob("*.json")):
                try:
                    p = cpm.project_from_dict(json.loads(f.read_text(encoding="utf-8")))
                    if self.s.holidays:
                        p.holidays = sorted(set(p.holidays) | set(self.s.holidays))
                    problems = cpm.check_network(p)
                    if problems:
                        self.warnings.append(f"{f.name}: {problems[0]}")
                        continue
                    self.projects[p.id] = p
                except (OSError, ValueError, KeyError) as exc:
                    self.warnings.append(f"Could not read {f.name}: {exc}")

    def save(self, p: cpm.Project) -> None:
        if self.demo:
            return  # the demo never writes plans; changes live for this session only
        folder = data_dir() / "plans"
        folder.mkdir(parents=True, exist_ok=True)
        plan_id = re.sub(r"[^a-z0-9]+", "-", p.id.lower()).strip("-") or "plan"
        target = folder / f"{plan_id}.json"
        if target.is_symlink():
            raise ValueError("Refusing to overwrite a linked plan file.")
        fd, temporary = tempfile.mkstemp(prefix=".plan-", dir=str(folder))
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(json.dumps(p.to_dict(), indent=2, ensure_ascii=False).encode("utf-8"))
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _unique_id(self, base: str) -> str:
        pid, n = base, 2
        while pid in self.projects:
            pid, n = f"{base}-{n}", n + 1
        return pid

    def add_project(self, p: cpm.Project) -> cpm.Project:
        with self.lock:
            p.id = self._unique_id(sources.slug(p.id))
            self.save(p)
            self.projects[p.id] = p
            self._invalidate(p.id)
        return p

    def _invalidate(self, pid: str) -> None:
        for k in [k for k in self._cache if k.startswith(pid + "|")]:
            self._cache.pop(k, None)
        self.narratives.pop(pid, None)

    # ------------------------------------------------------------------ analysis

    def current(self, pid: str, scenario: bool = True) -> cpm.Project:
        p = self.projects[pid]
        edits = self.scenarios.get(pid) or []
        return cpm.apply_edits(p, edits) if (scenario and edits) else p

    def analyse(self, pid: str, scenario: bool = True) -> dict:
        if pid not in self.projects:
            raise KeyError(pid)
        edits = self.scenarios.get(pid) or [] if scenario else []
        key = f"{pid}|{json.dumps(edits, sort_keys=True)}"
        with self.lock:
            if key in self._cache:
                return self._cache[key]
        p = self.current(pid, scenario)
        sched = cpm.compute(p)
        fc = cpm.monte_carlo(p, self.s.simulations)
        sugg = cpm.suggestions(p, sched, n=max(400, self.s.simulations // 4))
        out = {"project": p, "schedule": sched, "forecast": fc, "suggestions": sugg, "edits": edits}
        with self.lock:
            self._cache[key] = out
        return out

    def summary(self, pid: str) -> dict:
        a = self.analyse(pid, scenario=False)
        p, s, fc = a["project"], a["schedule"], a["forecast"]
        golive = next((t for t in reversed(p.tasks) if t.milestone and t.target), None)
        odds = fc.milestones[golive.id]["odds"] if golive else None
        status = "grey" if odds is None else "green" if odds >= 0.7 else "amber" if odds >= 0.4 else "red"
        done = sum(t.duration * t.done_pct / 100 for t in p.tasks)
        total = sum(t.duration for t in p.tasks) or 1
        return {"id": p.id, "name": p.name, "client": p.client, "manager": p.manager, "tasks": len(p.tasks), "source": p.source,
                "start": p.start.isoformat(), "finish": s.finish_date.isoformat(), "p50": fc.finish_p50.isoformat(), "p85": fc.finish_p85.isoformat(),
                "golive_p85": fc.milestones[golive.id]["p85"].isoformat() if golive else None,
                "target": golive.target.isoformat() if golive else None, "target_name": golive.name if golive else "", "odds": odds,
                "status": status, "progress": round(100 * done / total), "critical": len(s.critical_path),
                "scenario": bool(self.scenarios.get(p.id))}

    def narrative(self, pid: str, regenerate: bool = False) -> dict:
        a = self.analyse(pid, scenario=False)
        if pid in self.narratives and not regenerate:
            return self.narratives[pid]
        p, s, fc, sugg = a["project"], a["schedule"], a["forecast"], a["suggestions"]
        prompt = ai.facts_prompt(p, s, fc, sugg, self.guard)
        result, mode, note, trace = None, "rules", "", []
        if self.engine is not None:
            try:
                raw, trace, facts = ai.Analyst(self.engine, self.s.simulations).brief(p, prompt, sugg)
                bad = ai.brief_problems(raw, p, sugg, facts)
                if bad:
                    note = f"Claude's brief stated something the schedule does not support ({bad[0]}), so the computed summary is shown."
                else:
                    result, mode = raw, "claude"
            except Exception as exc:
                note = f"Claude could not write the brief ({type(exc).__name__}: {str(exc)[:120]}); the computed summary is shown."
        elif self.ai_mode() == "saved" and pid in (self.saved.get("briefs") or {}):
            raw = dict(self.saved["briefs"][pid])
            bad = ai.brief_problems(raw, p, sugg, ai.Facts(prompt, p.start.year))
            if bad:
                note = f"The saved example failed a check ({bad[0]}); the computed summary is shown."
            else:
                result, mode = raw, "saved"
        if result is None:
            result = ai.template_brief(p, s, fc, sugg)
        result = dict(result)
        result.update({"mode": mode, "note": note, "trace": trace[:12]})
        self.narratives[pid] = result
        self.write_latest()
        return result

    # ------------------------------------------------------------------ JSON shapes for the UI

    def plan_view(self, pid: str) -> dict:
        a = self.analyse(pid, scenario=True)
        p, s, fc = a["project"], a["schedule"], a["forecast"]
        base = self.analyse(pid, scenario=False) if a["edits"] else a
        bs, bfc = base["schedule"], base["forecast"]
        succ: Dict[str, List[str]] = {t.id: [] for t in p.tasks}
        for t in p.tasks:
            for l in t.preds:
                succ.setdefault(l.pred, []).append(t.id)
        tasks = []
        for t in p.tasks:
            r = s.rows[t.id]
            b = bs.rows.get(t.id)
            d = t.to_dict()
            d.update({"start": r.start.isoformat(), "finish": r.finish.isoformat(), "late_finish": r.late_finish.isoformat(),
                      "es": round(r.es, 2), "ef": round(r.ef, 2), "ls": round(r.ls, 2), "lf": round(r.lf, 2), "total_float": r.tf,
                      "free_float": r.ff, "critical": r.critical, "criticality": round(fc.criticality.get(t.id, 0), 3), "successors": succ.get(t.id, []),
                      "variance": (cpm.working_days_between(s.cal, t.baseline_finish, r.finish) if t.baseline_finish else None),
                      "moved": (b is not None and (b.finish != r.finish)), "before_finish": b.finish.isoformat() if b else None})
            tasks.append(d)
        ms = []
        for tid, m in fc.milestones.items():
            t = p.task(tid)
            bm = bfc.milestones.get(tid)
            ms.append({"id": tid, "name": t.name, "planned": s.rows[tid].finish.isoformat(), "p50": m["p50"].isoformat(), "p85": m["p85"].isoformat(),
                       "p95": m["p95"].isoformat(), "target": cpm.iso(t.target), "odds": m["odds"],
                       "before_p85": bm["p85"].isoformat() if bm else None, "before_odds": bm["odds"] if bm else None,
                       "before_planned": bs.rows[tid].finish.isoformat() if tid in bs.rows else None})
        phases = []
        for ph in dict.fromkeys(t.phase for t in p.tasks):
            rows = [s.rows[t.id] for t in p.tasks if t.phase == ph]
            phases.append({"name": ph or "Tasks", "start": min(r.start for r in rows).isoformat(), "finish": max(r.finish for r in rows).isoformat(),
                           "critical": any(r.critical for r in rows)})
        return {
            "project": {"id": p.id, "name": p.name, "client": p.client, "manager": p.manager, "start": p.start.isoformat(),
                        "status_date": cpm.iso(p.status_date), "description": p.description, "source": p.source,
                        "holidays": [h.isoformat() for h in p.holidays]},
            "tasks": tasks, "phases": phases, "milestones": ms, "critical_path": s.critical_path,
            "finish": s.finish_date.isoformat(), "finish_days": round(s.finish, 1),
            "forecast": {"n": fc.n, "p50": fc.finish_p50.isoformat(), "p85": fc.finish_p85.isoformat(), "p95": fc.finish_p95.isoformat(),
                         "histogram": fc.histogram},
            "baseline": {"finish": bs.finish_date.isoformat(), "p50": bfc.finish_p50.isoformat(), "p85": bfc.finish_p85.isoformat(),
                         "critical_path": bs.critical_path},
            "suggestions": a["suggestions"],
            "scenario": [{"edit": e, "text": cpm.describe_edit(self.projects[pid], e)} for e in a["edits"]],
            "today": self.today().isoformat(),
        }

    def status(self) -> dict:
        return {"demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "warnings": self.warnings,
                "projects": [self.summary(pid) for pid in self.projects],
                "jira": {"configured": bool(self.s.jira_site and self.s.jira_project and self.env.get("JIRA_API_TOKEN")) or self.demo,
                         "project": "KES (demo fixture)" if self.demo else self.s.jira_project},
                "demo_brief": self.saved.get("demo_brief", {}).get("brief", "") if self.demo else "",
                "suggested_questions": [{"question": q, "plan": v.get("project")} for q, v in (self.saved.get("asks") or {}).items()
                                        if v.get("project") in self.projects] if self.ai_mode() == "saved" else []}

    # ------------------------------------------------------------------ actions

    def set_scenario(self, pid: str, edits: List[dict], append: bool = False) -> dict:
        if pid not in self.projects:
            raise KeyError(pid)
        new = (list(self.scenarios.get(pid) or []) + edits) if append else list(edits)
        cpm.apply_edits(self.projects[pid], new)  # raises PlanError with a plain message
        with self.lock:
            self.scenarios[pid] = new
        return self.plan_view(pid)

    def commit_scenario(self, pid: str) -> dict:
        edits = self.scenarios.get(pid) or []
        if not edits:
            return self.plan_view(pid)
        with self.lock:
            updated = cpm.apply_edits(self.projects[pid], edits)
            self.save(updated)
            self.projects[pid] = updated
            self.scenarios[pid] = []
            self._invalidate(pid)
        return self.plan_view(pid)

    def ask(self, pid: str, question: str) -> dict:
        a = self.analyse(pid, scenario=False)
        p, s, fc = a["project"], a["schedule"], a["forecast"]
        question = (question or "").strip()[:600]
        if not question:
            return {"answer": "Type a question.", "task_ids": [], "mode": "rules"}
        if self.engine is not None:
            prompt = ai.facts_prompt(p, s, fc, a["suggestions"], self.guard)
            try:
                analyst = ai.Analyst(self.engine, self.s.simulations)
                raw, trace, facts = analyst.ask(p, prompt, question)
                bad = ai.ask_problems(raw, p, facts)
                if not bad:
                    return {**raw, "mode": "claude", "trace": trace[:8]}
                fallback = ai.rule_answer(p, s, fc, question, self.s.simulations)
                fallback["note"] = f"Claude's answer failed a check ({bad[0]}), so the computed answer is shown."
                return fallback
            except Exception as exc:
                fallback = ai.rule_answer(p, s, fc, question, self.s.simulations)
                fallback["note"] = f"Claude was not available ({type(exc).__name__}); the computed answer is shown."
                return fallback
        saved = (self.saved.get("asks") or {}).get(question) if self.ai_mode() == "saved" else None
        if saved and saved.get("project") == pid:
            prompt = ai.facts_prompt(p, s, fc, a["suggestions"])
            facts = ai.Facts(prompt, p.start.year)
            facts.add_trace(saved.get("trace") or [])
            if not ai.ask_problems(saved, p, facts):
                return {"answer": saved["answer"], "task_ids": saved["task_ids"], "mode": "saved", "trace": saved.get("trace") or []}
        return ai.rule_answer(p, s, fc, question, self.s.simulations)

    def generate(self, brief: str, name: str, client: str, start: Optional[date]) -> dict:
        brief = (brief or "").strip()
        if len(brief) < 20:
            raise ValueError("Write a few sentences about the project (at least 20 characters).")
        start = start or self.today()
        saved = None
        demo_brief = self.saved.get("demo_brief") or {}
        if self.ai_mode() == "saved" and wbs.norm(brief) == wbs.norm(demo_brief.get("brief", "")):
            saved = demo_brief.get("wbs")
        p, mode, notes = wbs.build(brief, name.strip() or "New plan", client.strip(), start, self.engine, self.guard, saved)
        if self.demo:
            p.status_date = self.today() if self.today() >= p.start else p.start
        self.add_project(p)
        return {"id": p.id, "mode": mode, "notes": notes, "tasks": len(p.tasks)}

    def import_file(self, filename: str, content: str) -> dict:
        if not content:
            raise ValueError("The file is empty.")
        p = sources.import_file(filename, content, self.today())
        problems = cpm.check_network(p)
        if problems:
            raise ValueError(problems[0])
        self.add_project(p)
        return {"id": p.id, "tasks": len(p.tasks), "source": p.source}

    def import_jira(self) -> dict:
        if self.demo:
            issues = json.loads((FIXTURES / "jira_issues.json").read_text(encoding="utf-8"))["issues"]
            key = "KES"
        else:
            key = self.s.jira_project
            issues = sources.fetch_jira(self.s.jira_site, self.s.jira_email, self.env.get("JIRA_API_TOKEN", ""), key)
        p = sources.jira_project(issues, key, f"{key} plan (from Jira)", self.today())
        for t in p.tasks:
            if t.notes:
                self.guard.scan(f"Jira {t.id}", t.notes)
        problems = cpm.check_network(p)
        if problems:
            raise ValueError(problems[0])
        self.add_project(p)
        return {"id": p.id, "tasks": len(p.tasks), "source": p.source}

    def export(self, pid: str, fmt: str) -> dict:
        p = self.current(pid)
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        name = f"{sources.slug(p.id)}-{stamp}"
        if fmt == "csv":
            body, fname = sources.to_csv(p), f"{name}.csv"
        elif fmt == "xml":
            body, fname = sources.to_msp_xml(p), f"{name}.xml"
        elif fmt == "json":
            body, fname = json.dumps(p.to_dict(), indent=2, ensure_ascii=False), f"{name}.json"
        else:
            raise ValueError("format must be csv, xml or json")
        (folder / fname).write_bytes(body.encode("utf-8"))
        return {"ok": True, "url": f"/exports/{fname}", "file": f"output/exports/{fname}"}

    # ------------------------------------------------------------------ output/latest.json

    def write_latest(self) -> None:
        rows = []
        for pid in self.projects:
            sm = self.summary(pid)
            nar = self.narratives.get(pid)
            rows.append({**sm, "headline": (nar or {}).get("headline", ""), "critical_path": self.analyse(pid, False)["schedule"].critical_path})
        data = {"generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(), "projects": rows,
                "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "injection_flags": [{"where": w, "phrase": ph} for w, ph in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(data, indent=2, ensure_ascii=False, default=str).encode("utf-8"))

    def analyse_all(self) -> dict:
        for pid in self.projects:
            self.narrative(pid)
        self.write_latest()
        return json.loads((self.out_dir / "latest.json").read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        try:
            if route == ("GET", "status", 1):
                return 200, self.status()
            if method == "GET" and parts[:1] == ["plan"] and len(parts) == 2:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                return 200, self.plan_view(parts[1])
            if method == "GET" and parts[:1] == ["brief"] and len(parts) == 2:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                return 200, self.narrative(parts[1])
            if method == "POST" and parts[:1] == ["brief"] and len(parts) == 2:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                return 200, self.narrative(parts[1], regenerate=self.engine is not None)
            if method == "POST" and parts[:1] == ["whatif"] and len(parts) == 2:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                edits = body.get("edits")
                if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
                    return 400, {"error": "edits must be a list of objects"}
                return 200, self.set_scenario(parts[1], edits, append=bool(body.get("append")))
            if method == "POST" and parts[:1] == ["commit"] and len(parts) == 2:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                return 200, self.commit_scenario(parts[1])
            if route == ("POST", "ask", 1):
                q, pid = body.get("question"), body.get("plan")
                if not isinstance(q, str) or pid not in self.projects:
                    return 400, {"error": "question must be a string and plan a known plan id"}
                return 200, self.ask(pid, q)
            if route == ("POST", "generate", 1):
                start = cpm.parse_date(body.get("start")) if body.get("start") else None
                return 200, self.generate(str(body.get("brief") or ""), str(body.get("name") or ""), str(body.get("client") or ""), start)
            if route == ("POST", "import", 1):
                return 200, self.import_file(str(body.get("filename") or ""), str(body.get("content") or ""))
            if route == ("POST", "import", 2) and parts[1] == "jira":
                return 200, self.import_jira()
            if method == "POST" and parts[:1] == ["export"] and len(parts) == 3:
                if parts[1] not in self.projects:
                    return 404, {"error": "no such plan"}
                if parts[2] not in ("csv", "xml", "json"):
                    return 400, {"error": "format must be csv, xml or json"}
                return 200, self.export(parts[1], parts[2])
            return 404, {"error": "unknown API endpoint"}
        except cpm.PlanError as exc:
            return 400, {"error": str(exc)}
        except ValueError as exc:
            return 400, {"error": str(exc)[:300]}
        except Exception as exc:
            return 500, {"error": f"{type(exc).__name__}: {exc}"[:300]}
