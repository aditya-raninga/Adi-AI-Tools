"""The Roadmap Engine app: holds the workspace, runs the Claude passes (or their saved / rule-based stand-ins) and answers the API."""
from __future__ import annotations

import copy
import json
import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from . import workspace as W
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, MODEL_PRICES, TOOL_DIR, demo_settings, load_settings, output_dir, save_jira
from .connectors import jira
from .env import load_env, save_secrets

KEY = "ANTHROPIC_API_KEY"


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class RoadmapApp:
    name = APP_NAME

    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[Dict[str, str]] = None,
                 claude_client=None, out_dir: Optional[Path] = None, batch: bool = False):
        self.demo = demo
        self.no_ai = no_ai
        self.batch = batch
        self.claude_client = claude_client
        self.settings_path = Path(settings_path) if settings_path else TOOL_DIR / "settings.ini"
        self.s = demo_settings() if demo else load_settings(self.settings_path)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = {} if demo else (dict(env) if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent]))
        if os.environ.get(first_run.TEST_NO_KEY_ENV):  # evals: behave as if no key were saved
            self.env.pop(KEY, None)
        self.path = self.out_dir / ("workspace-demo.json" if demo else "workspace.json")
        self.lock = threading.RLock()
        self.engine: Optional[Engine] = None
        self.guard = GuardLog()
        self.notes: List[str] = []
        self.usage: Optional[dict] = None
        self.ws = self._load()
        self._scan_all()

    # ------------------------------------------------------------------------------------------- mode and storage

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.claude_client is not None or (self.env.get(KEY) and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache",
                                 client=self.claude_client)
        return self.engine

    def saved(self) -> dict:
        try:
            return json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _fresh_demo(self) -> dict:
        seed = json.loads((DEMO_DIR / "seed.json").read_text(encoding="utf-8"))
        ws = {"product": seed["product"], "accounts": seed["accounts"], "themes": seed["themes"], "features": seed["features"],
              "feedback": seed["feedback"], "insights": [], "settings": {"reach_mode": "revenue"}, "brief": None,
              "log": [{"at": "2026-11-10 17:05", "text": "Moved Approval audit export to Now (Harbor & Pine audit in December)."},
                      {"at": "2026-10-30 09:12", "text": "Processed 26 feedback item(s): 36 insight(s) added."},
                      {"at": "2026-10-30 09:10", "text": "Imported 26 feedback item(s) from CSV."}]}
        extract = self.saved().get("extract", {})
        for fb in ws["feedback"]:
            if fb["status"] == "processed":
                for item in extract.get(fb["id"], {}).get("insights", []):
                    W.add_insight(ws, fb["id"], item, "claude")
        return ws

    def _load(self) -> dict:
        if self.demo:
            ws = self._fresh_demo()  # every demo starts from the same state
            self._save(ws)
            return ws
        if self.path.is_file():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                self.notes.append("workspace.json could not be read; started an empty workspace (the old file was kept as workspace.bad.json).")
                self.path.replace(self.path.with_suffix(".bad.json"))
        return {"product": self.s.product, "accounts": [], "themes": [], "features": [], "feedback": [], "insights": [],
                "settings": {"reach_mode": "accounts"}, "brief": None, "log": []}

    def _save(self, ws: Optional[dict] = None) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(json.dumps(ws if ws is not None else self.ws, indent=1, ensure_ascii=False).encode("utf-8"))
        tmp.replace(self.path)

    def _scan_all(self) -> None:
        self.guard = GuardLog()
        for fb in self.ws["feedback"]:
            self.guard.scan(fb["id"], fb["text"] + "\n" + fb.get("title", ""))

    def _log(self, text: str) -> None:
        self.ws.setdefault("log", []).insert(0, {"at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), "text": text})
        del self.ws["log"][40:]

    # ------------------------------------------------------------------------------------------- views

    def status(self) -> dict:
        connected = not self.demo and bool(self.s.jira.get("site")) and bool(self.env.get("JIRA_API_TOKEN"))
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "product": self.ws.get("product", ""),
                "capacity": self.s.capacity, "notes": self.notes[-5:],
                "connections": [{"id": "jira", "name": "Jira", "connected": connected, "site": self.s.jira.get("site", ""),
                                 "jql": self.s.jira.get("jql", jira.DEFAULT_JQL)}],
                "usage": self.usage, "injection_flags": len(self.guard.injection_flags)}

    def view(self) -> dict:
        with self.lock:
            scored = W.score(self.ws)
            flags: Dict[str, List[str]] = {}
            for where, phrase in self.guard.injection_flags:
                flags.setdefault(where, []).append(phrase)
            load = W.lanes_load(self.ws, scored)
            themes = []
            for t in self.ws["themes"]:
                ins = [i for i in self.ws["insights"] if i.get("theme_id") == t["id"]]
                fbm = W.by_id(self.ws["feedback"])
                themes.append({**t, "insights": len(ins), "accounts": sorted({fbm[i["feedback_id"]]["account"] for i in ins if i["feedback_id"] in fbm}),
                               "features": [f["id"] for f in self.ws["features"] if f.get("theme_id") == t["id"]]})
            counts = {"feedback": len(self.ws["feedback"]), "new": sum(1 for f in self.ws["feedback"] if f["status"] == "new"),
                      "insights": len(self.ws["insights"]), "features": len(self.ws["features"]),
                      "accounts": len({f["account"] for f in self.ws["feedback"]})}
            return {"product": self.ws.get("product", ""), "accounts": self.ws["accounts"], "themes": themes, "features": scored,
                    "feedback": [{**f, "flags": flags.get(f["id"], [])} for f in self.ws["feedback"]], "insights": self.ws["insights"],
                    "settings": self.ws.get("settings", {}), "capacity": self.s.capacity, "load": load, "counts": counts,
                    "brief": self.ws.get("brief"), "log": self.ws.get("log", [])[:15], "ai": self.ai_mode()}

    # ------------------------------------------------------------------------------------------- actions

    def process(self, ids: Optional[List[str]] = None) -> dict:
        """Turns new feedback into insights: Claude when live, the saved answers in the demo, the keyword rules otherwise."""
        with self.lock:
            todo = [f for f in self.ws["feedback"] if (f["id"] in ids if ids else f["status"] == "new")]
            mode = self.ai_mode()
            results: Dict[str, object] = {}
            notes: List[str] = []
            if todo and mode == "live":
                try:
                    results = ai.run_extract(self._engine(), self.ws, todo, batch=self.batch)
                except Exception as exc:  # whole pass failed: rules for everything
                    notes.append(f"Claude could not process the inbox ({type(exc).__name__}: {exc}); used the keyword rules.")
                self.usage = self._engine().telemetry.summary()
            elif todo and mode == "saved":
                saved = self.saved().get("extract", {})
                results = {f["id"]: saved[f["id"]] for f in todo if f["id"] in saved}
            added, by_rules, dropped = 0, 0, 0
            for fb in todo:
                raw = results.get(fb["id"])
                by = "claude"
                if isinstance(raw, dict) and ai.extract_problems(raw, fb, self.ws):
                    probs = ai.extract_problems(raw, fb, self.ws)
                    notes.append(f"{fb['id']}: Claude's answer still failed {len(probs)} check(s) after one repair (e.g. {probs[0]}); kept only the items that pass.")
                if not isinstance(raw, dict):
                    if isinstance(raw, Exception):
                        notes.append(f"{fb['id']}: Claude failed ({type(raw).__name__}); used the keyword rules.")
                    raw, by = W.rule_extract(self.ws, fb), "rules"
                    by_rules += 1
                for item in raw.get("insights", []):
                    if ai.scan_injection(item.get("quote", "")):
                        dropped += 1
                        continue
                    ins, why = W.add_insight(self.ws, fb["id"], item, by)
                    if ins:
                        added += 1
                    elif why != "already captured":
                        dropped += 1
                fb["status"] = "processed"
            if todo:
                self.ws["brief"] = None  # the brief is stale once new insights land
                self._log(f"Processed {len(todo)} feedback item(s): {added} insight(s) added" + (f", {by_rules} by keyword rules" if by_rules else "")
                          + (f", {dropped} dropped by the checks" if dropped else "") + ".")
                self._save()
                self.write_latest()
            return {"processed": len(todo), "insights_added": added, "by_rules": by_rules, "dropped": dropped, "mode": mode, "notes": notes}

    def add_insight(self, body: dict) -> Tuple[bool, str]:
        with self.lock:
            ins, why = W.add_insight(self.ws, str(body.get("feedback_id", "")), body, "you")
            if ins:
                fb = W.by_id(self.ws["feedback"])[ins["feedback_id"]]
                fb["status"] = "processed"
                self.ws["brief"] = None
                self._log(f"Linked a quote from {fb['account']} to {ins['feature_id'] or ins['theme_id'] or 'no feature'}.")
                self._save()
                return True, ins["id"]
            return False, why

    def delete_insight(self, iid: str) -> bool:
        with self.lock:
            before = len(self.ws["insights"])
            self.ws["insights"] = [i for i in self.ws["insights"] if i["id"] != iid]
            if len(self.ws["insights"]) != before:
                self.ws["brief"] = None
                self._save()
                return True
            return False

    def save_feature(self, body: dict) -> Tuple[bool, str]:
        with self.lock:
            fid = body.get("id") or ""
            f = W.by_id(self.ws["features"]).get(fid) if fid else None
            if fid and f is None:
                return False, f"unknown feature {fid}"
            is_new = f is None
            f = dict(f) if f is not None else None
            if f is None:
                title = str(body.get("title") or "").strip()
                if not title:
                    return False, "a new feature needs a title"
                f = {"id": W.next_id(self.ws["features"], "FT", 2), "title": title, "theme_id": "", "effort": 2, "lane": "later",
                     "description": "", "impact": None, "confidence": None}
            for k in ("title", "description"):
                if isinstance(body.get(k), str) and body[k].strip():
                    f[k] = body[k].strip()[:300]
            if "theme_id" in body and (body["theme_id"] in W.by_id(self.ws["themes"]) or body["theme_id"] == ""):
                f["theme_id"] = body["theme_id"]
            if "lane" in body and body["lane"] in W.LANES:
                f["lane"] = body["lane"]
            for k, lo, hi in (("effort", 0.25, 100.0), ("impact", 0.25, 3.0), ("confidence", 0.1, 1.0)):
                if k in body:
                    v = body[k]
                    if v in (None, "", "auto"):
                        if k != "effort":
                            f[k] = None
                    else:
                        try:
                            number = float(v)
                            if not math.isfinite(number):
                                return False, f"{k} must be a finite number"
                            f[k] = min(hi, max(lo, number))
                        except (TypeError, ValueError):
                            return False, f"{k} must be a number"
            self.ws["brief"] = None
            if is_new:
                self.ws["features"].append(f)
            else:
                self.ws["features"] = [f if x["id"] == fid else x for x in self.ws["features"]]
            self._save()
            return True, f["id"]

    def add_theme(self, name: str, description: str = "") -> str:
        with self.lock:
            t = {"id": W.next_id(self.ws["themes"], "TH", 2), "name": name.strip()[:60], "description": description.strip()[:200]}
            self.ws["themes"].append(t)
            self._save()
            return t["id"]

    def move(self, feature_id: str, lane: str) -> bool:
        with self.lock:
            f = W.by_id(self.ws["features"]).get(feature_id)
            if f is None or lane not in W.LANES:
                return False
            f["lane"] = lane
            self.ws["brief"] = None
            self._log(f"Moved {f['title']} to {lane.title()}.")
            self._save()
            return True

    def autoplan(self) -> List[dict]:
        with self.lock:
            moves = W.autoplan(self.ws, self.s.capacity)
            self.ws["brief"] = None
            self._log(f"Auto-plan by RICE: {len(moves)} move(s).")
            self._save()
            return moves

    def brief(self, regenerate: bool = False) -> dict:
        with self.lock:
            if self.ws.get("brief") and not regenerate:
                return self.ws["brief"]
            mode = self.ai_mode()
            facts = ai.brief_facts(self.ws)
            raw, by, note = None, "rules", ""
            if mode == "live":
                try:
                    raw = ai.run_brief(self._engine(), self.ws)
                    by = "claude"
                except Exception as exc:
                    note = f"Claude could not write the brief ({type(exc).__name__}); this is the rule-based brief."
                self.usage = self._engine().telemetry.summary()
            elif mode == "saved":
                raw, by = self.saved().get("brief"), "claude (saved)"
            if raw is not None:
                probs = ai.brief_problems(raw, self.ws, facts)
                if probs:
                    note = f"Claude's brief failed {len(probs)} check(s) (e.g. {probs[0]}), so the rule-based brief is shown."
                    raw = None
            if raw is None:
                raw, by = ai.rule_brief(self.ws), "rules"
            out = {**raw, "by": by, "note": note, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
            self.ws["brief"] = out
            self._save()
            self.write_latest()
            return out

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:500]
        if not question:
            return {"answer": "Ask a question about your feedback or roadmap.", "citations": [], "mode": "none"}
        with self.lock:
            mode = self.ai_mode()
            if mode == "live":
                try:
                    raw = ai.run_ask(self._engine(), self.ws, question)
                    self.usage = self._engine().telemetry.summary()
                    probs = ai.ask_problems(raw, self.ws)
                    known = set(W.by_id(self.ws["insights"])) | set(W.by_id(self.ws["feedback"]))
                    cites = [c for c in raw.get("citations") or [] if c in known]
                    if cites and raw.get("answer"):
                        return {"answer": raw["answer"], "citations": cites, "mode": "claude", "dropped": len(probs),
                                "tools": [t["tool"] for t in raw.get("trace", [])]}
                except Exception:
                    pass
            if mode == "saved":
                hit = ai.match_saved_question(self.saved().get("ask", []), question)
                if hit and not ai.ask_problems(hit["answer"], self.ws):
                    return {**hit["answer"], "mode": "claude (saved)", "matched": hit["question"]}
            hits = W.search(self.ws, question)
            if not hits:
                return {"answer": "Nothing in the feedback matches that.", "citations": [], "mode": "search"}
            return {"answer": f"{len(hits)} feedback item(s) match. Top: " + "; ".join(f"{h['account']}: {h['title']}" for h in hits[:3]) + ".",
                    "citations": [h["id"] for h in hits], "mode": "search"}

    def import_text(self, fmt: str, text: str) -> dict:
        rows, errors = W.parse_import(fmt, text)
        with self.lock:
            added = W.add_feedback(self.ws, rows)
            for fb in added:
                self.guard.scan(fb["id"], fb["text"])
            if added:
                self._log(f"Imported {len(added)} feedback item(s) from {fmt.upper()}.")
                self._save()
        return {"added": len(added), "skipped": len(rows) - len(added), "errors": errors[:10]}

    def add_one(self, body: dict) -> dict:
        rows, errors = W.parse_import("json", json.dumps([body]))
        if errors or not rows:
            return {"ok": False, "detail": (errors or ["text is required"])[0]}
        with self.lock:
            added = W.add_feedback(self.ws, rows)
            for fb in added:
                self.guard.scan(fb["id"], fb["text"])
            self._save()
        return {"ok": bool(added), "detail": added[0]["id"] if added else "already in the inbox"}

    def connect_jira(self, fields: dict) -> Tuple[bool, str]:
        if self.demo:
            return False, "Jira connections are disabled in demo mode."
        cfg = {"site": str(fields.get("site") or "").strip(), "email": str(fields.get("email") or "").strip(),
               "jql": str(fields.get("jql") or jira.DEFAULT_JQL).strip(),
               "JIRA_API_TOKEN": str(fields.get("JIRA_API_TOKEN") or self.env.get("JIRA_API_TOKEN") or "").strip()}
        ok, detail = jira.test(cfg)
        if not ok:
            return False, detail
        if self.demo:
            return True, detail + " (demo: nothing was saved)"
        save_secrets(first_run.env_file(TOOL_DIR), {"JIRA_API_TOKEN": cfg["JIRA_API_TOKEN"]})
        self.env["JIRA_API_TOKEN"] = cfg["JIRA_API_TOKEN"]
        save_jira(self.settings_path, {"site": cfg["site"], "email": cfg["email"], "jql": cfg["jql"]})
        self.s.jira = {"site": cfg["site"], "email": cfg["email"], "jql": cfg["jql"]}
        return True, detail

    def sync_jira(self) -> dict:
        if self.demo:
            return {"ok": False, "detail": "The demo has no Jira connection. Run without --demo to connect yours."}
        cfg = {**self.s.jira, "JIRA_API_TOKEN": self.env.get("JIRA_API_TOKEN", "")}
        if not cfg.get("site") or not cfg["JIRA_API_TOKEN"]:
            return {"ok": False, "detail": "Connect Jira first."}
        try:
            rows = jira.fetch(cfg)
        except Exception as exc:
            return {"ok": False, "detail": jira.friendly(exc)}
        with self.lock:
            added = W.add_feedback(self.ws, rows)
            for fb in added:
                self.guard.scan(fb["id"], fb["text"])
            self._log(f"Read {len(rows)} Jira issue(s); {len(added)} new.")
            self._save()
        return {"ok": True, "detail": f"Read {len(rows)} issue(s) from Jira; {len(added)} new in the inbox."}

    def reset(self) -> bool:
        if not self.demo:
            return False
        with self.lock:
            self.ws = self._fresh_demo()
            self._scan_all()
            self._save()
        return True

    # ------------------------------------------------------------------------------------------- latest.json

    def write_latest(self) -> Path:
        scored = W.score(self.ws)
        brief = self.ws.get("brief") or {}
        data = {"tool": "roadmap-engine", "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo,
                "ai": self.ai_mode(), "product": self.ws.get("product", ""),
                "counts": {"feedback": len(self.ws["feedback"]), "new": sum(1 for f in self.ws["feedback"] if f["status"] == "new"),
                           "insights": len(self.ws["insights"]), "features": len(self.ws["features"])},
                "roadmap": {lane: [f["id"] for f in scored if f.get("lane") == lane] for lane in W.LANES},
                "top_features": [{"id": f["id"], "title": f["title"], "lane": f.get("lane"), "rank": f["rank"], "rice": f["rice"], "reach": f["reach"],
                                  "impact": f["impact"], "confidence": f["confidence"], "effort": f["effort"], "accounts": f["accounts"]}
                                 for f in scored[:10]],
                "brief_headline": brief.get("headline", ""), "claude_usage": self.usage,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path

    # ------------------------------------------------------------------------------------------- API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "workspace", 1):
            return 200, self.view()
        if route == ("POST", "process", 1):
            ids = body.get("ids")
            if ids is not None and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
                return 400, {"error": "ids must be a list of feedback ids"}
            return 200, self.process(ids)
        if route == ("POST", "insight", 1):
            ok, detail = self.add_insight(body)
            return (200 if ok else 400), ({"ok": True, "id": detail} if ok else {"error": detail})
        if route == ("POST", "insight", 3) and parts[2] == "delete":
            return 200, {"ok": self.delete_insight(parts[1])}
        if route == ("POST", "feature", 1):
            ok, detail = self.save_feature(body)
            return (200 if ok else 400), ({"ok": True, "id": detail} if ok else {"error": detail})
        if route == ("POST", "theme", 1):
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"error": "name is required"}
            return 200, {"ok": True, "id": self.add_theme(name, str(body.get("description") or ""))}
        if route == ("POST", "move", 1):
            ok = self.move(str(body.get("feature_id", "")), str(body.get("lane", "")))
            return (200 if ok else 400), ({"ok": True} if ok else {"error": "unknown feature or lane"})
        if route == ("POST", "autoplan", 1):
            return 200, {"ok": True, "moves": self.autoplan()}
        if route == ("POST", "settings", 1):
            if body.get("reach_mode") in ("revenue", "accounts"):
                with self.lock:
                    self.ws.setdefault("settings", {})["reach_mode"] = body["reach_mode"]
                    self.ws["brief"] = None
                    self._save()
            return 200, {"ok": True}
        if route == ("GET", "brief", 1):
            return 200, self.brief(False)
        if route == ("POST", "brief", 1):
            return 200, self.brief(True)
        if route == ("POST", "ask", 1):
            if not isinstance(body.get("question"), str):
                return 400, {"error": "question must be a string"}
            return 200, self.ask(body["question"])
        if route == ("POST", "import", 1):
            fmt = body.get("format")
            if fmt not in ("csv", "json") or not isinstance(body.get("text"), str):
                return 400, {"error": "format must be csv or json, and text a string"}
            return 200, self.import_text(fmt, body["text"])
        if route == ("POST", "feedback", 1):
            return 200, self.add_one(body)
        if route == ("GET", "export", 2):
            try:
                name, mime, content = W.export(self.ws, parts[1])
            except ValueError as exc:
                return 400, {"error": str(exc)}
            return 200, {"filename": name, "mime": mime, "content": content}
        if route == ("POST", "connect", 2) and parts[1] == "jira":
            ok, detail = self.connect_jira(body.get("fields") or {})
            return 200, {"ok": ok, "detail": detail}
        if route == ("POST", "sync", 2) and parts[1] == "jira":
            return 200, self.sync_jira()
        if route == ("POST", "reset", 1):
            return 200, {"ok": self.reset()}
        return 404, {"error": "unknown API endpoint"}


def clone(ws: dict) -> dict:
    return copy.deepcopy(ws)
