"""Velocity's application object: the workspace, the analyses, Claude, and the JSON API the web page calls."""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import ai, analysis, io_formats, jira, nl
from .claude_engine import ClaudeError, Engine, GuardLog
from .config import (APP_NAME, DEMO_DIR, DEMO_NOW, MODEL_PRICES, OPEN_STATUSES, PRIORITIES, STATUS_LABEL, STATUSES, TOOL_DIR, TYPES,
                     data_dir, load_settings, output_dir, update_ini)
from .env import save_secrets
from .first_run import env_file
from .store import Store


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class Velocity:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client: Any = None):
        self.demo = demo
        self.settings_path = settings_path or (TOOL_DIR / "settings.ini")
        self.s = load_settings(self.settings_path)
        self.env = dict(env or {})
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._started = time.monotonic()
        self.guard = GuardLog()
        self.saved = {}
        if demo:
            data = json.loads((DEMO_DIR / "workspace.json").read_text(encoding="utf-8"))
            self.store = Store(data, self.out_dir / "demo_workspace.json", now=self.now)
            self.store.save()
            self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
            self.user_id = data["workspace"].get("you", "")
        else:
            self.store = Store.open(data_dir() / "workspace.json", now=self.now, name=self.s.workspace, prefix=self.s.key_prefix)
            self.user_id = ""
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception:
                self.engine = None
        self.groom_ai: Optional[dict] = None
        self.groom_ai_mode = ""
        self.groom_ai_problems: List[str] = []
        self.warnings: List[str] = []
        self.lock = threading.RLock()
        self._scan_all()

    # ----------------------------------------------------------------------------- basics

    def now(self) -> datetime:
        if self.demo:
            return DEMO_NOW + timedelta(seconds=time.monotonic() - self._started)
        return datetime.now().astimezone()

    def today(self) -> date:
        return self.now().date()

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def user_name(self) -> str:
        p = self.store.person(self.user_id) if self.user_id else None
        return p["name"] if p else self.s.user_name

    def _scan_all(self) -> None:
        self.guard = GuardLog()
        for i in self.store.issues:
            self.guard.scan(i["id"], i["title"] + "\n" + i.get("description", ""))
            for c in i.get("comments", []):
                self.guard.scan(i["id"], c.get("body", ""))

    def injection_flags(self) -> List[dict]:
        seen, out = set(), []
        for where, phrase in self.guard.injection_flags:
            if (where, phrase.lower()) not in seen:
                seen.add((where, phrase.lower()))
                out.append({"issue": where, "phrase": phrase})
        return out

    # ----------------------------------------------------------------------------- views

    def compact(self, i: dict) -> dict:
        return {k: i.get(k) for k in ("id", "number", "title", "status", "priority", "type", "assignee", "labels", "project", "cycle",
                                      "estimate", "due", "created", "updated", "completed", "source", "external_key")} | {
            "relations": i.get("relations", []), "comments": len(i.get("comments", [])),
            "has_acceptance": analysis.has_acceptance(i)}

    def workspace(self) -> dict:
        d = self.store.data
        active = self.store.active_cycle(self.today())
        return {"name": d["workspace"]["name"], "prefix": d["workspace"]["prefix"], "you": self.user_id, "people": d["people"],
                "projects": d["projects"], "cycles": d["cycles"], "labels": d["labels"], "active_cycle": active["id"] if active else None,
                "statuses": [{"id": s, "label": STATUS_LABEL[s]} for s in STATUSES], "priorities": [{"id": k, "label": v} for k, v in PRIORITIES.items()],
                "types": TYPES, "today": self.today().isoformat()}

    def status(self) -> dict:
        issues = self.store.issues
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "user_name": self.user_name(), "workspace": self.store.data["workspace"]["name"],
                "counts": {"issues": len(issues), "open": sum(1 for i in issues if i["status"] in OPEN_STATUSES),
                           "triage": sum(1 for i in issues if i["status"] == "triage")},
                "jira": {"site": self.s.jira_site, "email": self.s.jira_email, "jql": self.s.jira_jql,
                         "token_saved": bool(self.env.get("JIRA_API_TOKEN"))},
                "injection_flags": self.injection_flags(), "warnings": self.warnings,
                "claude_usage": self.engine.telemetry.summary() if self.engine else None}

    def issue_detail(self, iid: str) -> Optional[dict]:
        i = self.store.issue(iid)
        if i is None:
            return None
        d = dict(i)
        d["has_acceptance"] = analysis.has_acceptance(i)
        d["flags"] = [f["phrase"] for f in self.injection_flags() if f["issue"] == i["id"]]
        return d

    def grooming(self) -> dict:
        g = analysis.grooming(self.store, self.today(), self.store.active_cycle(self.today()))
        return {"checks": g, "counts": {k: len(v) for k, v in g.items()}, "ai": self.groom_ai, "ai_mode": self.groom_ai_mode,
                "ai_problems": self.groom_ai_problems}

    def run_grooming_ai(self) -> dict:
        g = analysis.grooming(self.store, self.today(), self.store.active_cycle(self.today()))
        self.groom_ai_problems = []
        if self.engine is not None:
            try:
                ans, probs = ai.run_grooming(self.engine, self.store, g, self.guard)
            except ClaudeError as exc:
                ans, probs = None, [str(exc)]
            self.groom_ai, self.groom_ai_mode, self.groom_ai_problems = ans, ("live" if ans else "rules"), probs
        elif self.demo and not self.no_ai and self.saved.get("grooming"):
            ans = self.saved["grooming"]
            probs = ai.grooming_problems(ans, self.store, g)
            # The saved answer was made on the untouched demo; after edits, only the still-valid parts are shown.
            if probs:
                bad = " ".join(probs)
                ans = {"summary": ans["summary"] if "summary" not in bad else "",
                       "duplicates": [d for d in ans["duplicates"] if f"{d['keep']}/{d['close']}" not in bad],
                       "acceptance": [a for a in ans["acceptance"] if a["id"] + ":" not in bad and f"for {a['id']}" not in bad]}
            self.groom_ai, self.groom_ai_mode = ans, "saved"
        else:
            self.groom_ai, self.groom_ai_mode = None, "off"
        self.write_latest()
        return self.grooming()

    def analyse(self) -> dict:
        today = self.today()
        cycles = analysis.cycle_stats(self.store, today)
        active = next((c for c in cycles if c["state"] == "active"), None)
        g = analysis.grooming(self.store, today, self.store.active_cycle(today))
        return {"cycles": cycles, "active": active, "grooming": g, "projects": analysis.project_stats(self.store, today)}

    def write_latest(self) -> dict:
        a = self.analyse()
        issues = self.store.issues
        latest = {
            "tool": APP_NAME, "generated_at": self.now().replace(microsecond=0).isoformat(), "demo": self.demo, "ai": self.ai_mode(),
            "workspace": self.store.data["workspace"]["name"],
            "counts": {"issues": len(issues), "open": sum(1 for i in issues if i["status"] in OPEN_STATUSES),
                       "triage": sum(1 for i in issues if i["status"] == "triage"), "done": sum(1 for i in issues if i["status"] == "done")},
            "active_cycle": ({k: a["active"][k] for k in ("id", "name", "start", "end", "scope", "done", "issues", "forecast", "velocity")}
                             if a["active"] else None),
            "grooming": {k: len(v) for k, v in a["grooming"].items()},
            "duplicates": a["grooming"]["duplicates"], "missing_acceptance": [m["id"] for m in a["grooming"]["missing_acceptance"]],
            "grooming_ai": self.groom_ai, "projects": a["projects"],
            "issues": [{"id": i["id"], "title": i["title"], "status": i["status"], "priority": PRIORITIES[i["priority"]], "type": i["type"],
                        "assignee": (self.store.person(i["assignee"]) or {}).get("name") if i.get("assignee") else None,
                        "project": (self.store.project(i["project"]) or {}).get("name") if i.get("project") else None,
                        "cycle": i.get("cycle"), "estimate": i.get("estimate"), "due": i.get("due"), "labels": i.get("labels", [])} for i in issues],
            "claude_usage": self.engine.telemetry.summary() if self.engine else None,
            "injection_flags": self.injection_flags(),
        }
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, ensure_ascii=False, indent=1).encode("utf-8"))
        return latest

    # ----------------------------------------------------------------------------- command bar

    def command(self, text: str) -> dict:
        text = (text or "").strip()[:2000]
        saved = (self.saved.get("commands") or {}).get(text.lower()) if self.engine is None and self.demo and not self.no_ai else None
        if saved is not None:
            probs = ai.saved_plan_problems(saved, self.store)
            if not probs:
                return {"mode": "saved", "kind": "plan" if saved["ops"] else "answer", "ops": saved["ops"], "reply": saved["reply"],
                        "steps": [nl.describe(op, self.store) for op in saved["ops"]], "problems": [], "results": saved.get("results", []),
                        "trace": saved.get("trace", [])}
        if self.engine is not None:
            try:
                out = ai.run_command(self.engine, self.store, text, self.today(), self.guard, self.user_name())
                out["mode"] = "live"
                out["steps"] = [nl.describe(op, self.store) for op in out["ops"]]
                self.write_latest()
                return out
            except ClaudeError as exc:
                self.warnings.append(str(exc))
        out = nl.parse(text, self.store, self.today())
        out["mode"] = "rules"
        out["steps"] = [nl.describe(op, self.store) for op in out.get("ops", [])]
        out.setdefault("problems", [])
        return out

    def apply(self, ops: List[dict]) -> dict:
        if not isinstance(ops, list) or not ops or not all(isinstance(o, dict) for o in ops):
            return {"ok": False, "touched": [], "problems": ["nothing to apply"]}
        touched, problems = self.store.apply_ops(ops, who=self.user_id or "you")
        if touched:
            self._scan_all()
            self.write_latest()
        return {"ok": not problems, "touched": touched, "problems": problems}

    # ----------------------------------------------------------------------------- import / export

    def import_jira(self, body: dict) -> dict:
        site = jira.site_of(body.get("site") or self.s.jira_site)
        email = (body.get("email") or self.s.jira_email).strip()
        jql = (body.get("jql") or self.s.jira_jql).strip()
        token = (body.get("token") or "").strip()
        if token:
            save_secrets(env_file(TOOL_DIR), {"JIRA_API_TOKEN": token})
            self.env["JIRA_API_TOKEN"] = token
        token = token or self.env.get("JIRA_API_TOKEN", "")
        try:
            raw = jira.fetch(site, email, token, jql)
        except Exception as exc:
            return {"ok": False, "detail": str(exc) if isinstance(exc, ValueError) else jira.friendly(exc)}
        if not self.demo:
            update_ini(self.settings_path, "jira", {"site": site, "email": email, "jql": jql})
            self.s = load_settings(self.settings_path)
        counts = io_formats.import_records(self.store, jira.normalise(raw, site), "jira-import")
        self._scan_all()
        self.write_latest()
        return {"ok": True, "detail": f"Read {len(raw)} issue(s) from {site} (read-only).", "counts": counts}

    def import_file(self, name: str, content: str) -> dict:
        try:
            counts, kind = io_formats.import_file(self.store, name or "upload", content or "")
        except (ValueError, KeyError) as exc:
            return {"ok": False, "detail": f"Could not read that file: {exc}"}
        self._scan_all()
        self.write_latest()
        return {"ok": True, "detail": f"Imported {counts['created']} new and refreshed {counts['updated']} issue(s) ({kind}).", "counts": counts}

    def import_sample(self) -> dict:
        text = (DEMO_DIR / "jira_export_sample.json").read_text(encoding="utf-8")
        return self.import_file("jira_export_sample.json", text)

    def export(self, fmt: str, scope: str = "all") -> dict:
        issues = self.store.issues
        if scope == "open":
            issues = [i for i in issues if i["status"] in OPEN_STATUSES]
        stamp = self.now().strftime("%Y%m%d-%H%M%S")
        path = io_formats.write_export(self.store, fmt, self.out_dir / "exports", stamp, issues)
        return {"ok": True, "file": path.name, "url": f"/exports/{path.name}", "issues": len(issues)}

    # ----------------------------------------------------------------------------- HTTP API

    def api(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        head = parts[0] if parts else ""
        n = len(parts)
        if method == "GET":
            if head == "status" and n == 1:
                return 200, self.status()
            if head == "workspace" and n == 1:
                return 200, self.workspace()
            if head == "issues" and n == 1:
                return 200, {"issues": [self.compact(i) for i in self.store.issues]}
            if head == "issue" and n == 2:
                d = self.issue_detail(parts[1])
                return (200, d) if d else (404, {"error": f"issue {parts[1]} does not exist"})
            if head == "cycles" and n == 1:
                return 200, {"cycles": analysis.cycle_stats(self.store, self.today())}
            if head == "projects" and n == 1:
                return 200, {"projects": analysis.project_stats(self.store, self.today())}
            if head == "grooming" and n == 1:
                return 200, self.grooming()
            if head == "search" and n == 1:
                return 200, {"results": nl.search(self.store, query.get("q", ""), self.today())}
            return 404, {"error": "unknown API endpoint"}
        if head == "issue" and n == 1:
            issue, errs = self.store.create(body.get("fields") or {}, who=self.user_id or "you", source=body.get("source") or "app")
            if issue:
                self._scan_all()
                self.write_latest()
            return (200, {"ok": True, "issue": issue}) if issue else (400, {"error": "; ".join(errs)})
        if head == "issue" and n == 2:
            issue, errs = self.store.update(parts[1], body.get("fields") or {}, who=self.user_id or "you")
            if issue:
                self.write_latest()
            return (200, {"ok": True, "issue": issue}) if issue else (400 if self.store.issue(parts[1]) else 404, {"error": "; ".join(errs)})
        if head == "issue" and n == 3 and parts[2] == "comment":
            c, errs = self.store.comment(parts[1], body.get("body") or "", who=self.user_id or "you")
            if c:
                self._scan_all()
            return (200, {"ok": True, "comment": c}) if c else (400, {"error": "; ".join(errs)})
        if head == "link" and n == 1:
            errs = self.store.link(body.get("from", ""), body.get("type", ""), body.get("to", ""), who=self.user_id or "you")
            if not errs:
                self.write_latest()
            return (200, {"ok": True}) if not errs else (400, {"error": "; ".join(errs)})
        if head == "command" and n == 1:
            if not isinstance(body.get("text"), str):
                return 400, {"error": "text must be a string"}
            return 200, self.command(body["text"])
        if head == "apply" and n == 1:
            return 200, self.apply(body.get("ops"))
        if head == "grooming" and n == 2 and parts[1] == "ai":
            return 200, self.run_grooming_ai()
        if head == "grooming" and n == 2 and parts[1] == "accept":
            kind = body.get("kind")
            if kind == "duplicate":
                errs = self.store.link(body.get("close", ""), "duplicates", body.get("keep", ""), who=self.user_id or "you")
            elif kind == "acceptance":
                i = self.store.issue(body.get("id", ""))
                crit = [str(c).strip() for c in (body.get("criteria") or []) if str(c).strip()]
                if i is None or not crit:
                    errs = ["unknown issue or no criteria"]
                else:
                    desc = (i.get("description") or "").rstrip() + "\n\nAcceptance criteria:\n" + "\n".join(f"- [ ] {c}" for c in crit)
                    errs = self.store.update(i["id"], {"description": desc.strip()}, who=self.user_id or "you")[1]
            else:
                errs = ["kind must be duplicate or acceptance"]
            if not errs:
                self.write_latest()
            return (200, {"ok": True}) if not errs else (400, {"error": "; ".join(errs)})
        if head == "import" and n == 2:
            if parts[1] == "jira":
                return 200, self.import_jira(body)
            if parts[1] == "file":
                return 200, self.import_file(str(body.get("name") or ""), str(body.get("content") or ""))
            if parts[1] == "sample":
                return 200, self.import_sample()
        if head == "export" and n == 1:
            fmt = body.get("format")
            if fmt not in ("jira_csv", "csv", "json"):
                return 400, {"error": "format must be jira_csv, csv or json"}
            return 200, self.export(fmt, body.get("scope") or "all")
        return 404, {"error": "unknown API endpoint"}
