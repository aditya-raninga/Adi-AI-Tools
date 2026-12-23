"""The application: portfolio data, the calls, the queue, scenarios, Claude, imports. Web and MCP servers call this."""
from __future__ import annotations

import json
import math
import re
import threading
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, calc, sources
from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .config import DEMO_DIR, DEMO_TODAY, FIXTURES, MODEL_PRICES, Settings, data_dir, load_settings, output_dir

EDITABLE = {"status": str, "odds": float, "remaining": float, "value": float, "fte": float, "pct_complete": float, "note": str, "weeks": float,
            "goal": str, "mandatory": bool}


def anthropic_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("anthropic") is not None


class PortfolioApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo, self.no_ai, self.env = demo, no_ai, env or {}
        self.s: Settings = load_settings(settings_path)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.saved = {}
        if demo:
            try:
                self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client, max_tokens=8000)
        self.pf = self._load()
        self._orig = json.dumps(calc.portfolio_to_dict(self.pf), sort_keys=True)
        self.custom: Dict[str, Dict[str, str]] = self._loaded_choices
        self._cache: dict = {}
        self._brief: Optional[dict] = None
        self.custom.setdefault("My plan", dict(self.analysis()["choices"]["Recommended"]))

    # ------------------------------------------------------------------ data

    def today(self) -> date:
        return DEMO_TODAY if self.demo else date.today()

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if (self.demo and not self.no_ai and self.saved) else "off"

    def _file(self) -> Path:
        return DEMO_DIR / "portfolio.json" if self.demo else data_dir() / "portfolio.json"

    def _load(self) -> calc.Portfolio:
        f = self._file()
        raw = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        pf = calc.portfolio_from_dict(raw) if raw else calc.Portfolio("Your portfolio", [], [], 0.0)
        self._loaded_choices = {}
        if not self.demo:
            for name, choices in raw.get("scenarios", {}).items():
                if name in ("As is", "Recommended") or not isinstance(choices, dict):
                    continue
                self._loaded_choices[name] = {pid: choice for pid, choice in choices.items()
                    if pf.project(pid) and choice in (calc.QUEUE_DECISIONS if pf.project(pid).stage == "proposed"
                                                     else ("continue", "fix", "pause", "kill", "review"))}
        if self.s.capacity_fte:
            pf.capacity_fte = self.s.capacity_fte
        return pf

    def _save(self) -> None:
        if not self.demo:
            f = data_dir() / "portfolio.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            data = {**calc.portfolio_to_dict(self.pf), "scenarios": self.custom}
            tmp = f.with_suffix(".json.tmp")
            tmp.write_bytes(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            tmp.replace(f)

    def pristine(self) -> bool:
        return json.dumps(calc.portfolio_to_dict(self.pf), sort_keys=True) == self._orig

    def _changed(self) -> None:
        self._cache.clear()
        self._brief = None
        rec = self.analysis()["choices"]["Recommended"]
        for ch in self.custom.values():
            for k in [k for k in ch if not self.pf.project(k)]:
                ch.pop(k)
            for k, v in rec.items():
                ch.setdefault(k, v)
        self._save()
        self.write_latest()

    # ------------------------------------------------------------------ analysis

    def analysis(self) -> dict:
        with self.lock:
            if "a" in self._cache:
                return self._cache["a"]
            k, today, cap = self.s.knobs, self.today(), self.pf.capacity_fte
            assessed = calc.assess(self.pf, today, k, self.s.symbol)
            flips = calc.sensitivity(self.pf, today, k)
            used = sum(a.p.fte for a in assessed if a.decision in ("continue", "fix", "review"))
            q = calc.queue(self.pf, k, today, cap - used)
            choices = {"As is": calc.as_is_choices(self.pf, assessed), "Recommended": calc.recommended_choices(self.pf, assessed, k, today, cap)}
            out = {"assessed": assessed, "by": {a.p.id: a for a in assessed}, "flips": flips, "queue": q, "choices": choices}
            self._cache["a"] = out
            return out

    def scenarios(self) -> Dict[str, dict]:
        a = self.analysis()
        allc = dict(a["choices"])
        allc.update(self.custom)
        return {name: {**calc.evaluate(self.pf, a["assessed"], self.s.knobs, self.today(), ch, self.pf.capacity_fte), "choices": ch} for name, ch in allc.items()}

    def prompt(self) -> str:
        a = self.analysis()
        sc = {k: v for k, v in self.scenarios().items() if k in ("As is", "Recommended")}
        return ai.facts_prompt(self.pf, a["assessed"], a["flips"], a["queue"], sc, self.s.symbol, self.guard)

    def board(self) -> dict:
        a = self.analysis()
        sym = self.s.symbol
        qrows = {r["id"]: r for r in a["queue"]["rows"]}
        flips: Dict[str, list] = {}
        for f in a["flips"]:
            flips.setdefault(f["project"], []).append(f)
        projects = []
        for p in self.pf.projects:
            d = calc.portfolio_to_dict(calc.Portfolio("", [], [p]))["projects"][0]
            x = a["by"].get(p.id)
            if x:
                d.update({"decision": x.decision, "reasons": x.reasons, "score": x.score, "rank": x.rank, "fit": x.fit, "fit_why": x.fit_why,
                          "odds_calc": x.odds, "odds_why": x.odds_why, "risk_value": x.risk_value, "ratio": x.ratio,
                          "signals": [{"quote": s, "label": l} for s, l in x.signals]})
            if p.id in qrows:
                d["queue"] = qrows[p.id]
            d["flips"] = flips.get(p.id, [])
            projects.append(d)
        sc = self.scenarios()
        rec = sc["Recommended"]
        return {"name": self.pf.name, "today": self.today().isoformat(), "symbol": sym, "capacity": self.pf.capacity_fte,
                "goals": [g.__dict__ for g in self.pf.goals], "projects": projects, "queue": {k: v for k, v in a["queue"].items() if k != "rows"},
                "queue_order": [r["id"] for r in a["queue"]["rows"]], "flips": a["flips"], "scenarios": sc,
                "headline_numbers": {"kill": sum(1 for x in a["assessed"] if x.decision == "kill"), "pause": sum(1 for x in a["assessed"] if x.decision == "pause"),
                                     "fix": sum(1 for x in a["assessed"] if x.decision == "fix"), "freed_fte": rec["freed_fte"], "budget_saved": rec["budget_saved"],
                                     "booked_now": sc["As is"]["fte"], "funded": rec["funded"]}}

    def brief(self) -> dict:
        if self._brief is not None:
            return self._brief
        a = self.analysis()
        prompt = self.prompt()
        facts = ai.Facts(prompt)
        result, mode, note = None, "rules", ""
        if self.engine is not None:
            try:
                raw = self.engine.ask("portfolio brief", system_blocks(ai.BRIEF_SYSTEM), prompt, ai.BRIEF_SCHEMA, effort="high",
                                      validate=lambda r: ai.brief_problems(r, self.pf, facts))
                bad = ai.brief_problems(raw, self.pf, facts)
                if bad:
                    note = f"Claude's brief stated something the numbers do not support ({bad[0]}), so the computed summary is shown."
                else:
                    result, mode = raw, "claude"
            except Exception as exc:
                note = f"Claude could not write the brief ({type(exc).__name__}); the computed summary is shown."
        elif self.ai_mode() == "saved" and self.saved.get("brief") and self.pristine():
            bad = ai.brief_problems(self.saved["brief"], self.pf, facts)
            if bad:
                note = f"The saved example failed a check ({bad[0]}); the computed summary is shown."
            else:
                result, mode = dict(self.saved["brief"]), "saved"
        if result is None:
            sc = {k: v for k, v in self.scenarios().items() if k in ("As is", "Recommended")}
            result = ai.template_brief(self.pf, a["assessed"], sc, self.s.symbol)
            if self.ai_mode() == "saved" and not self.pristine() and not note:
                note = "The saved example describes the original demo portfolio; after your edits the computed summary is shown."
        result = dict(result)
        result.update({"mode": mode, "note": note})
        self._brief = result
        self.write_latest()
        return result

    def status(self) -> dict:
        return {"demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "name": self.pf.name, "projects": len(self.pf.projects),
                "asana": {"configured": self.demo or bool(self.env.get("ASANA_TOKEN"))},
                "suggested_questions": list((self.saved.get("asks") or {}).keys()) if self.ai_mode() == "saved" else []}

    # ------------------------------------------------------------------ changes

    def set_choice(self, scenario: str, pid: str, choice: str) -> dict:
        if scenario in ("As is", "Recommended"):
            raise ValueError("The As is and Recommended scenarios are computed; change My plan or a scenario you created.")
        p = self.pf.project(pid)
        if p is None:
            raise KeyError(pid)
        allowed = calc.QUEUE_DECISIONS if p.stage == "proposed" else ("continue", "fix", "pause", "kill")
        if choice not in allowed:
            raise ValueError(f"choice must be one of {', '.join(allowed)}")
        with self.lock:
            self.custom.setdefault(scenario[:40], dict(self.analysis()["choices"]["Recommended"]))[pid] = choice
            self._save()
            self.write_latest()
        return {"ok": True}

    def new_scenario(self, name: str, base: str) -> dict:
        name = (name or "").strip()[:40]
        if not name or name in ("As is", "Recommended") or name in self.custom:
            raise ValueError("Give the scenario a new name.")
        src = self.scenarios().get(base or "Recommended")
        if src is None:
            raise ValueError("Unknown base scenario.")
        self.custom[name] = dict(src["choices"])
        self._save()
        self.write_latest()
        return {"ok": True}

    def delete_scenario(self, name: str) -> dict:
        if name not in self.custom or name == "My plan":
            raise ValueError("Only scenarios you created can be deleted (My plan stays).")
        self.custom.pop(name)
        self._save()
        self.write_latest()
        return {"ok": True}

    def edit_project(self, pid: str, fields: dict) -> dict:
        p = self.pf.project(pid)
        if p is None:
            raise KeyError(pid)
        with self.lock:
            candidate = replace(p)
            for k, v in fields.items():
                if k not in EDITABLE:
                    raise ValueError(f"{k} cannot be edited here.")
                t = EDITABLE[k]
                if v in (None, "") and t is float:
                    setattr(candidate, k, None if k in ("odds", "pct_complete", "remaining", "value", "weeks") else 0.0)
                    continue
                if t is float:
                    v = float(v)
                    if not math.isfinite(v) or v < 0:
                        raise ValueError(f"{k} must be a finite, non-negative number.")
                    if k == "odds" and v > 1:
                        v = v / 100
                    if k == "odds" and v > 1:
                        raise ValueError("odds must be 0 to 100%.")
                    if k == "pct_complete" and v > 100:
                        raise ValueError("percent complete must be 0 to 100%.")
                if t is bool and not isinstance(v, bool):
                    raise ValueError(f"{k} must be true or false.")
                setattr(candidate, k, t(v) if t is not bool else v)
            self.pf.projects[self.pf.projects.index(p)] = candidate
            self._changed()
        return {"ok": True}

    def what_if(self, pid: str, choice: str, scenario: str = "Recommended") -> dict:
        base = self.scenarios().get(scenario) or self.scenarios()["Recommended"]
        p = self.pf.project(pid)
        if p is None:
            raise ValueError(f"No project {pid}.")
        ch = dict(base["choices"])
        ch[pid] = choice
        after = calc.evaluate(self.pf, self.analysis()["assessed"], self.s.knobs, self.today(), ch, self.pf.capacity_fte)
        keys = ("fte", "utilisation", "budget", "value", "freed_fte", "budget_saved", "waiting_cost_month")
        return {"project": pid, "choice": choice, "scenario": scenario, "before": {k: base[k] for k in keys}, "after": {k: after[k] for k in keys}}

    # ------------------------------------------------------------------ ask

    def tools(self) -> List[Tool]:
        def get_project(project_id: str) -> dict:
            p = self.pf.project(project_id) or ai.find_project(self.pf, project_id)
            if p is None:
                raise ValueError(f"No project {project_id}.")
            d = next(x for x in self.board()["projects"] if x["id"] == p.id)
            d["note"] = untrusted(p.note, f"sponsor note {p.id}") if p.note else ""
            return d

        return [Tool("get_project", "One project's data, computed call, reasons, score, odds and the calls that flip under sensitivity.",
                     {"project_id": {"type": "string"}}, get_project),
                Tool("try_choice", "Re-total the Recommended scenario with one project's choice changed (continue, fix, pause, kill for active; fund, hold for proposed).",
                     {"project_id": {"type": "string"}, "choice": {"type": "string", "enum": ["continue", "fix", "pause", "kill", "fund", "hold"]}},
                     lambda project_id, choice: self.what_if(project_id, choice))]

    def ask(self, question: str) -> dict:
        q = (question or "").strip()[:600]
        if not q:
            return {"answer": "Type a question.", "project_ids": [], "mode": "rules"}
        if self.engine is not None:
            prompt = self.prompt()
            try:
                raw, trace = self.engine.agent("ask", system_blocks(ai.ASK_SYSTEM, shared=prompt), "Question:\n" + untrusted(q, "question"),
                                               self.tools(), ai.ASK_SCHEMA, effort="medium", max_turns=5)
                facts = ai.Facts(prompt)
                for t in trace:
                    if not t.get("error"):
                        facts.add(json.dumps(t.get("input")) + " " + (t.get("result") or ""))
                bad = ai.ask_problems(raw, self.pf, facts)
                if not bad:
                    return {**raw, "mode": "claude"}
                out = self.rule_answer(q)
                out["note"] = f"Claude's answer failed a check ({bad[0]}); the computed answer is shown."
                return out
            except Exception as exc:
                out = self.rule_answer(q)
                out["note"] = f"Claude was not available ({type(exc).__name__})."
                return out
        saved = (self.saved.get("asks") or {}).get(q) if (self.ai_mode() == "saved" and self.pristine()) else None
        if saved and not ai.ask_problems(saved, self.pf, ai.Facts(self.prompt())):
            return {"answer": saved["answer"], "project_ids": saved["project_ids"], "mode": "saved"}
        return self.rule_answer(q)

    def rule_answer(self, question: str) -> dict:
        a, sym = self.analysis(), self.s.symbol
        low = question.lower()
        m = re.search(r"\b(kill|pause|fix|fund|hold|continue)\b", low)
        p = ai.find_project(self.pf, question)
        if p and m and re.search(r"what if|if we|should we|what happens", low):
            choice = m.group(1)
            if p.stage == "proposed" and choice not in calc.QUEUE_DECISIONS:
                choice = "hold" if choice in ("kill", "pause") else "fund"
            if p.stage != "proposed" and choice in calc.QUEUE_DECISIONS:
                choice = "continue" if choice == "fund" else "pause"
            r = self.what_if(p.id, choice)
            b, f = r["before"], r["after"]
            return {"answer": f"If you {choice} {p.id} {p.name}: people booked {b['fte']:g} -> {f['fte']:g} of {self.pf.capacity_fte:g}, budget "
                              f"{sym}{b['budget']:,.0f} -> {sym}{f['budget']:,.0f}, risk-adjusted value {sym}{b['value']:,.0f} -> {sym}{f['value']:,.0f}, "
                              f"waiting cost {sym}{b['waiting_cost_month']:,.0f} -> {sym}{f['waiting_cost_month']:,.0f} a month.",
                    "project_ids": [p.id], "mode": "rules"}
        if p and re.search(r"why|explain|call|decision|what about|tell me", low):
            x = a["by"].get(p.id)
            if x:
                fl = [f for f in a["flips"] if f["project"] == p.id]
                return {"answer": f"{p.id} {p.name}: {x.decision}. " + " ".join(x.reasons)
                                  + (f" The call is sensitive: it becomes {fl[0]['flips_to']} if {fl[0]['knob']} moves {fl[0]['change']}." if fl else " No single 20% change in the hand-set constants flips it."),
                        "project_ids": [p.id], "mode": "rules"}
            r = next(r for r in a["queue"]["rows"] if r["id"] == p.id)
            return {"answer": f"{p.id} {p.name} is proposed: CD3 {r['cd3']:g}, cost of delay {sym}{r['cod_month']:,.0f} a month, rank {r['rank']} in the queue, "
                              f"{'funded' if r['funded'] else 'waiting'} in the recommended plan.", "project_ids": [p.id], "mode": "rules"}
        if re.search(r"kill|stop|cut|pause", low):
            xs = [x for x in a["assessed"] if x.decision in ("kill", "pause")]
            rec = self.scenarios()["Recommended"]
            return {"answer": "Stop: " + "; ".join(f"{x.p.id} {x.p.name} ({x.decision})" for x in xs) + f". Together they free {rec['freed_fte']:g} people and "
                              f"{sym}{rec['budget_saved']:,.0f} of budget not yet spent." if xs else "Nothing needs stopping on these numbers.",
                    "project_ids": [x.p.id for x in xs], "mode": "rules"}
        if re.search(r"fund|queue|next|start|cd3|delay", low):
            rows = a["queue"]["rows"]
            return {"answer": "Queue by CD3: " + "; ".join(f"{r['id']} {self.pf.project(r['id']).name} (CD3 {r['cd3']:g}, {'funded' if r['funded'] else 'waits'})" for r in rows)
                              + f". Doing them in CD3 order instead of submission order saves {sym}{a['queue']['waiting_cost_submitted'] - a['queue']['waiting_cost_cd3']:,.0f} of value lost while waiting.",
                    "project_ids": [r["id"] for r in rows], "mode": "rules"}
        return {"answer": "Ask what to kill, why a project got its call (by name or id), what the queue should fund next, or a what-if such as \"what if we pause P05\".",
                "project_ids": [], "mode": "rules"}

    # ------------------------------------------------------------------ in and out

    def import_data(self, kind: str, content: str) -> dict:
        if not content.strip():
            raise ValueError("The file is empty.")
        if kind == "json":
            pf = calc.portfolio_from_dict(json.loads(content))
        else:
            pf = calc.Portfolio(self.pf.name, list(self.pf.goals), [calc.portfolio_from_dict({"projects": [d]}).projects[0] for d in sources.from_csv(content)],
                                self.pf.capacity_fte or 0.0)
        if not pf.projects:
            raise ValueError("No projects found.")
        if len({p.id for p in pf.projects}) != len(pf.projects):
            raise ValueError("Two projects share an id.")
        for p in pf.projects:
            if p.note:
                self.guard.scan(f"sponsor note {p.id}", p.note)
        with self.lock:
            if not pf.capacity_fte:
                pf.capacity_fte = self.pf.capacity_fte or round(sum(p.fte for p in pf.active), 1)
            self.pf = pf
            self.custom = {"My plan": {}}
            self._changed()
        return {"ok": True, "projects": len(pf.projects)}

    def import_asana(self) -> dict:
        if self.demo:
            items = json.loads((FIXTURES / "asana_portfolio.json").read_text(encoding="utf-8"))["data"]
        else:
            import configparser

            cp = configparser.ConfigParser(interpolation=None)
            if self.s.path and self.s.path.is_file():
                cp.read(self.s.path, encoding="utf-8")
            items = sources.fetch_asana(self.env.get("ASANA_TOKEN", ""), cp.get("connector:asana", "portfolio", fallback=""))
        rows = sources.asana_rows(items)
        if not rows:
            raise ValueError("The Asana portfolio has no projects.")
        projects = sources.rows_to_projects(rows)
        return self.import_data("json", json.dumps({"name": f"{self.pf.name} (from Asana)", "capacity_fte": self.pf.capacity_fte,
                                                    "goals": [g.__dict__ for g in self.pf.goals], "projects": projects}))

    def export(self) -> dict:
        a = self.analysis()
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"portfolio-{datetime.now():%Y%m%d-%H%M%S}.csv"
        (folder / name).write_bytes(sources.to_csv(self.pf, a["by"], {r["id"]: r for r in a["queue"]["rows"]}, self.s.symbol).encode("utf-8"))
        return {"ok": True, "url": f"/exports/{name}", "file": f"output/exports/{name}"}

    def write_latest(self) -> None:
        a = self.analysis()
        sc = self.scenarios()
        data = {"generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(), "portfolio": self.pf.name,
                "headline": (self._brief or {}).get("headline", ""), "capacity_fte": self.pf.capacity_fte,
                "calls": [{"id": x.p.id, "name": x.p.name, "decision": x.decision, "score": x.score, "rank": x.rank, "odds": x.odds, "ratio": x.ratio,
                           "fte": x.p.fte, "reasons": x.reasons} for x in sorted(a["assessed"], key=lambda x: x.rank)],
                "queue": [{**r, "name": self.pf.project(r["id"]).name} for r in a["queue"]["rows"]],
                "scenarios": {k: {kk: vv for kk, vv in v.items() if kk not in ("choices", "_by")} for k, v in sc.items()},
                "sensitivity": a["flips"], "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(data, indent=2, ensure_ascii=False, default=str).encode("utf-8"))

    # ------------------------------------------------------------------ HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        with self.lock:
            return self._api(method, parts, query, body)

    def _api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, "/".join(parts))
        try:
            if route == ("GET", "status"):
                return 200, self.status()
            if route == ("GET", "board"):
                return 200, self.board()
            if route == ("GET", "brief"):
                return 200, self.brief()
            if route == ("POST", "choice"):
                return 200, self.set_choice(str(body.get("scenario") or "My plan"), str(body.get("project") or ""), str(body.get("choice") or ""))
            if route == ("POST", "scenario"):
                return 200, self.new_scenario(str(body.get("name") or ""), str(body.get("base") or "Recommended"))
            if route == ("POST", "scenario/delete"):
                return 200, self.delete_scenario(str(body.get("name") or ""))
            if method == "POST" and len(parts) == 2 and parts[0] == "project":
                if not isinstance(body.get("fields"), dict):
                    return 400, {"error": "fields must be an object"}
                return 200, self.edit_project(parts[1], body["fields"])
            if route == ("POST", "ask"):
                if not isinstance(body.get("question"), str):
                    return 400, {"error": "question must be a string"}
                return 200, self.ask(body["question"])
            if route == ("POST", "import"):
                kind = str(body.get("kind") or "csv")
                if kind not in ("csv", "json"):
                    return 400, {"error": "kind must be csv or json"}
                return 200, self.import_data(kind, str(body.get("content") or ""))
            if route == ("POST", "import/asana"):
                return 200, self.import_asana()
            if route == ("POST", "export"):
                return 200, self.export()
            return 404, {"error": "unknown API endpoint"}
        except KeyError:
            return 404, {"error": "not found"}
        except ValueError as exc:
            return 400, {"error": str(exc)[:300]}
        except Exception as exc:
            return 500, {"error": f"{type(exc).__name__}: {exc}"[:300]}
