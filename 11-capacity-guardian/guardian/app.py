"""The application: team data, grid, alerts, rebalance, Claude, imports. The web server and the MCP server call this."""
from __future__ import annotations

import json
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, sources
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, DEMO_TODAY, FIXTURES, MODEL_PRICES, Settings, data_dir, load_settings, output_dir
from .model import Allocation, Team, TimeOff, alerts, apply_adjustment, build_grid, check_team, clone, monday, next_id, pdate, team_from_dict
from .rebalance import overload_hours, rebalance


def anthropic_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("anthropic") is not None


class GuardianApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo, self.no_ai, self.env = demo, no_ai, env or {}
        self.s: Settings = load_settings(settings_path)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.saved: dict = {}
        if demo:
            try:
                self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.saved = {}
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client, max_tokens=8000)
        self.team = self._load()
        self._orig = json.dumps(self.team.to_dict(), sort_keys=True)
        self.undo: List[Team] = []
        self._cache: Dict[str, object] = {}
        self._brief: Optional[dict] = None

    # ------------------------------------------------------------------ data

    def today(self) -> date:
        return DEMO_TODAY if self.demo else date.today()

    def pristine(self) -> bool:
        """True while the team is exactly as loaded (saved demo answers describe that state only)."""
        return json.dumps(self.team.to_dict(), sort_keys=True) == self._orig

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if (self.demo and not self.no_ai and self.saved) else "off"

    def _file(self) -> Path:
        return (DEMO_DIR / "team.json") if self.demo else (data_dir() / "team.json")

    def _load(self) -> Team:
        f = self._file()
        if not f.is_file():
            return team_from_dict({"name": "Your team"})
        t = team_from_dict(json.loads(f.read_text(encoding="utf-8")))
        if self.s.holidays:
            t.holidays = sorted(set(t.holidays) | set(self.s.holidays))
        self.warnings += check_team(t)
        return t

    def _save(self) -> None:
        if self.demo:
            return
        f = data_dir() / "team.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(json.dumps(self.team.to_dict(), indent=2, ensure_ascii=False).encode("utf-8"))

    def _change(self) -> None:
        """Call before every change: keeps an undo step and clears the cached analysis."""
        self.undo.append(clone(self.team))
        self.undo = self.undo[-30:]
        self._cache.clear()
        self._brief = None

    def _after(self) -> None:
        self._save()
        self.write_latest()

    # ------------------------------------------------------------------ analysis

    def analysis(self) -> dict:
        with self.lock:
            if "a" in self._cache:
                return self._cache["a"]  # type: ignore[return-value]
            g = build_grid(self.team, self.today(), self.s.weeks)
            al = alerts(self.team, g, self.s.threshold, self.s.bench_below)
            moves, after = rebalance(self.team, g, self.s.threshold, self.s.min_move_hours)
            out = {"grid": g, "alerts": al, "moves": moves, "after": after, "before_over": overload_hours(g, self.s.threshold),
                   "after_over": overload_hours(after, self.s.threshold)}
            self._cache["a"] = out
            return out

    def prompt(self) -> str:
        a = self.analysis()
        return ai.facts_prompt(self.team, a["grid"], a["alerts"], a["moves"], self.s.threshold, a["before_over"], a["after_over"], self.guard)

    def board(self) -> dict:
        a = self.analysis()
        g, after = a["grid"], a["after"]
        t = self.team
        people = []
        for p in t.people:
            people.append({"id": p.id, "name": p.name, "role": p.role, "weekly_hours": p.weekly_hours, "skills": p.skills, "email": p.email,
                           "cells": [{"capacity": c.capacity, "booked": c.booked, "pct": c.pct, "tentative": round(c.tentative, 1), "off": c.off_reasons,
                                      "days_off": c.days_off, "conflict": round(c.conflict_hours, 1), "by_project": c.by_project,
                                      "after_pct": after.cells[p.id][i].pct} for i, c in enumerate(g.cells[p.id])]})
        weeks = []
        for i, w in enumerate(g.weeks):
            cap = sum(g.cells[p.id][i].capacity for p in t.people)
            bk = sum(g.cells[p.id][i].booked for p in t.people)
            weeks.append({"start": w.isoformat(), "capacity": round(cap, 1), "booked": round(bk, 1), "pct": round(100 * bk / cap, 1) if cap else None})
        demand = {pr.id: [round(sum(g.cells[p.id][i].by_project.get(pr.id, 0) for p in t.people), 1) for i in range(len(g.weeks))] for pr in t.projects}
        d = t.to_dict()
        return {"team": t.name, "today": self.today().isoformat(), "threshold": self.s.threshold, "bench_below": self.s.bench_below,
                "weeks": weeks, "people": people, "projects": d["projects"], "allocations": d["allocations"], "time_off": d["time_off"],
                "holidays": d["holidays"], "alerts": a["alerts"], "demand": demand, "can_undo": bool(self.undo),
                "rebalance": {"moves": a["moves"], "before_over": a["before_over"], "after_over": a["after_over"]}}

    def brief(self) -> dict:
        if self._brief is not None:
            return self._brief
        a = self.analysis()
        prompt = self.prompt()
        result, mode, note = None, "rules", ""
        if self.engine is not None:
            try:
                raw = ai.Analyst(self.engine).brief(prompt, a["moves"])
                bad = ai.brief_problems(raw, a["moves"], ai.Facts(prompt))
                if bad:
                    note = f"Claude's brief stated something the plan does not support ({bad[0]}), so the computed summary is shown."
                else:
                    result, mode = raw, "claude"
            except Exception as exc:
                note = f"Claude could not write the brief ({type(exc).__name__}); the computed summary is shown."
        elif self.ai_mode() == "saved" and self.saved.get("brief") and self.pristine():
            raw = dict(self.saved["brief"])
            bad = ai.brief_problems(raw, a["moves"], ai.Facts(prompt))
            if bad:
                note = f"The saved example failed a check ({bad[0]}); the computed summary is shown."
            else:
                result, mode = raw, "saved"
        if result is None:
            result = ai.template_brief(self.team, a["alerts"], a["moves"], a["before_over"], a["after_over"])
            if self.ai_mode() == "saved" and not self.pristine() and not note:
                note = "The saved example describes the original demo plan; after your changes the computed summary is shown."
        result = dict(result)
        result.update({"mode": mode, "note": note})
        self._brief = result
        self.write_latest()
        return result

    def status(self) -> dict:
        a = self.analysis()
        return {"demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "team": self.team.name, "people": len(self.team.people),
                "projects": len(self.team.projects), "warnings": self.warnings[:5], "overloads": sum(1 for x in a["alerts"] if x["kind"] == "overload"),
                "float": {"configured": bool(self.env.get("FLOAT_API_TOKEN")) or self.demo},
                "suggested_questions": list((self.saved.get("asks") or {}).keys()) if self.ai_mode() == "saved" else []}

    # ------------------------------------------------------------------ changes

    def upsert_allocation(self, body: dict) -> dict:
        person, project = str(body.get("person") or ""), str(body.get("project") or "")
        s, e = pdate(body.get("start")), pdate(body.get("end"))
        if not self.team.person(person) or not self.team.project(project):
            raise ValueError("Pick a person and a project.")
        if not s or not e or e < s:
            raise ValueError("Start and end must be dates, with the end on or after the start.")
        try:
            hpd = float(body.get("hours_per_day"))
        except (TypeError, ValueError):
            raise ValueError("Hours per day must be a number.")
        if not 0 < hpd <= 16:
            raise ValueError("Hours per day must be between 0 and 16.")
        with self.lock:
            self._change()
            aid = str(body.get("id") or "")
            a = next((x for x in self.team.allocations if x.id == aid), None)
            if a is None:
                a = Allocation(next_id(self.team.allocations, "a"), person, project, s, e, hpd)
                self.team.allocations.append(a)
            a.person, a.project, a.start, a.end, a.hours_per_day = person, project, s, e, round(hpd, 2)
            a.tentative, a.note = bool(body.get("tentative")), str(body.get("note") or "")[:300]
            self._after()
        return {"ok": True, "id": a.id}

    def delete_allocation(self, aid: str) -> dict:
        with self.lock:
            a = next((x for x in self.team.allocations if x.id == aid), None)
            if a is None:
                raise KeyError(aid)
            self._change()
            self.team.allocations.remove(a)
            self._after()
        return {"ok": True}

    def add_time_off(self, body: dict) -> dict:
        person, s, e = str(body.get("person") or ""), pdate(body.get("start")), pdate(body.get("end")) or pdate(body.get("start"))
        if not self.team.person(person) or not s or e < s:
            raise ValueError("Pick a person and valid dates.")
        with self.lock:
            self._change()
            self.team.time_off.append(TimeOff(next_id(self.team.time_off, "o"), person, s, e, str(body.get("reason") or "Leave")[:60]))
            self._after()
        return {"ok": True}

    def accept(self, move_ids: List[str]) -> dict:
        a = self.analysis()
        chosen = [m for m in a["moves"] if m["id"] in set(move_ids) and m["kind"] != "help"]
        if not chosen:
            raise ValueError("No matching moves (outside-help items cannot be applied automatically).")
        with self.lock:
            self._change()
            for m in chosen:
                w = pdate(m["week"])
                apply_adjustment(self.team, m["person"], m["project"], w, -m["hours"])
                if m["kind"] == "reassign":
                    apply_adjustment(self.team, m["to"], m["project"], w, m["hours"])
                else:
                    apply_adjustment(self.team, m["person"], m["project"], pdate(m["to_week"]), m["hours"])
            self._after()
        return {"ok": True, "applied": len(chosen)}

    def undo_last(self) -> dict:
        with self.lock:
            if not self.undo:
                return {"ok": False}
            self.team = self.undo.pop()
            self._cache.clear()
            self._brief = None
            self._after()
        return {"ok": True}

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:600]
        a = self.analysis()
        if not question:
            return {"answer": "Type a question.", "people": [], "mode": "rules"}
        if self.engine is not None:
            try:
                raw, trace, facts = ai.Analyst(self.engine).ask(self.team, a["grid"], self.prompt(), question, self.s.threshold)
                bad = ai.ask_problems(raw, self.team, facts, {m['id'] for m in a['moves']})
                if not bad:
                    return {**raw, "mode": "claude"}
                out = ai.rule_answer(self.team, a["grid"], a["alerts"], question, self.s.threshold)
                out["note"] = f"Claude's answer failed a check ({bad[0]}); the computed answer is shown."
                return out
            except Exception as exc:
                out = ai.rule_answer(self.team, a["grid"], a["alerts"], question, self.s.threshold)
                out["note"] = f"Claude was not available ({type(exc).__name__})."
                return out
        saved = (self.saved.get("asks") or {}).get(question) if (self.ai_mode() == "saved" and self.pristine()) else None
        if saved:
            facts = ai.Facts(self.prompt())
            facts.add_trace(saved.get("trace") or [])
            if not ai.ask_problems(saved, self.team, facts, {m['id'] for m in a['moves']}):
                return {"answer": saved["answer"], "people": saved["people"], "mode": "saved"}
        return ai.rule_answer(self.team, a["grid"], a["alerts"], question, self.s.threshold)

    def import_data(self, kind: str, content: str) -> dict:
        if not content:
            raise ValueError("The file is empty.")
        with self.lock:
            if kind == "team":
                t = team_from_dict(json.loads(content))
                bad = check_team(t)
                if bad:
                    raise ValueError(bad[0])
                self._change()
                self.team = t
                n, notes = len(t.allocations), []
            else:
                t = clone(self.team)
                n, notes = sources.import_csv(t, kind, content)
                self._change()
                self.team = t
            self._after()
        return {"ok": True, "added": n, "notes": notes[:10]}

    def import_float(self) -> dict:
        if self.demo:
            fx = json.loads((FIXTURES / "float_api.json").read_text(encoding="utf-8"))
            raw = (fx["people"], fx["projects"], fx["tasks"], fx["timeoffs"])
        else:
            raw = sources.fetch_float(self.env.get("FLOAT_API_TOKEN", ""), self.s.float_contact, monday(self.today()), self.s.weeks)
        t = sources.float_team(*raw)
        t.holidays = list(self.team.holidays)
        for a in t.allocations:
            if a.note:
                self.guard.scan(f"Float booking {a.id}", a.note)
        with self.lock:
            self._change()
            self.team = t
            self._after()
        return {"ok": True, "people": len(t.people), "projects": len(t.projects), "allocations": len(t.allocations)}

    def export(self) -> dict:
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"allocations-{datetime.now():%Y%m%d-%H%M%S}.csv"
        (folder / name).write_bytes(sources.export_csv(self.team).encode("utf-8"))
        return {"ok": True, "url": f"/exports/{name}", "file": f"output/exports/{name}"}

    def write_latest(self) -> None:
        a = self.analysis()
        people = {p.id: p.name for p in self.team.people}
        data = {"generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(), "team": self.team.name,
                "weeks": [w.isoformat() for w in a["grid"].weeks], "overload_hours_before": a["before_over"], "overload_hours_after": a["after_over"],
                "alerts": [{**x, "person_name": people.get(x["person"], x["person"])} for x in a["alerts"]],
                "moves": a["moves"], "headline": (self._brief or {}).get("headline", ""),
                "utilisation": {people[pid]: [c.pct for c in row] for pid, row in a["grid"].cells.items()},
                "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(data, indent=2, ensure_ascii=False, default=str).encode("utf-8"))

    # ------------------------------------------------------------------ HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, "/".join(parts))
        try:
            if route == ("GET", "status"):
                return 200, self.status()
            if route == ("GET", "board"):
                return 200, self.board()
            if route == ("GET", "brief"):
                return 200, self.brief()
            if route == ("POST", "allocation"):
                return 200, self.upsert_allocation(body)
            if method == "POST" and len(parts) == 3 and parts[0] == "allocation" and parts[2] == "delete":
                return 200, self.delete_allocation(parts[1])
            if route == ("POST", "timeoff"):
                return 200, self.add_time_off(body)
            if route == ("POST", "accept"):
                ids = body.get("moves")
                if not isinstance(ids, list):
                    return 400, {"error": "moves must be a list of move ids"}
                return 200, self.accept([str(x) for x in ids])
            if route == ("POST", "undo"):
                return 200, self.undo_last()
            if route == ("POST", "ask"):
                if not isinstance(body.get("question"), str):
                    return 400, {"error": "question must be a string"}
                return 200, self.ask(body["question"])
            if route == ("POST", "import"):
                kind = str(body.get("kind") or "")
                if kind not in ("team", "people", "projects", "allocations", "time_off"):
                    return 400, {"error": "kind must be team, people, projects, allocations or time_off"}
                return 200, self.import_data(kind, str(body.get("content") or ""))
            if route == ("POST", "import/float"):
                return 200, self.import_float()
            if route == ("POST", "export"):
                return 200, self.export()
            return 404, {"error": "unknown API endpoint"}
        except KeyError:
            return 404, {"error": "not found"}
        except ValueError as exc:
            return 400, {"error": str(exc)[:300]}
        except Exception as exc:
            return 500, {"error": f"{type(exc).__name__}: {exc}"[:300]}
