"""The Deck Engine app: holds the decks, writes their words (Claude, the saved demo answers or the plain version), runs the
anti-spin guard on every draft and every edit, and answers the API."""
from __future__ import annotations

import copy
import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from . import model as M
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, MODEL_PRICES, TOOL_DIR, demo_settings, load_settings, output_dir, save_jira
from .connectors import jira
from .env import load_env, save_secrets

KEY = "ANTHROPIC_API_KEY"
DOWN_ERRORS = ("APIConnectionError", "AuthenticationError", "PermissionDeniedError")


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class DeckApp:
    name = APP_NAME

    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[Dict[str, str]] = None,
                 claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.no_ai = no_ai
        self.claude_client = claude_client
        self.settings_path = Path(settings_path) if settings_path else TOOL_DIR / "settings.ini"
        self.s = demo_settings() if demo else load_settings(self.settings_path)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = dict(env) if env is not None else ({} if demo else load_env([TOOL_DIR, TOOL_DIR.parent]))
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop(KEY, None)
        self.path = self.out_dir / ("decks-demo.json" if demo else "decks.json")
        self.lock = threading.RLock()
        self.engine: Optional[Engine] = None
        self.usage: Optional[dict] = None
        self.decks: List[dict] = self._load()

    # ------------------------------------------------------------------------------------------- mode and storage

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.demo and self.claude_client is None:
            return "saved"
        if self.claude_client is not None or (self.env.get(KEY) and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache",
                                 client=self.claude_client)
        return self.engine

    def saved(self, did: str) -> Optional[dict]:
        try:
            return copy.deepcopy(json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["decks"].get(did))
        except (OSError, ValueError, KeyError):
            return None

    def _load(self) -> List[dict]:
        if self.path.is_file():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))["decks"]
            except (ValueError, KeyError):
                self.path.replace(self.path.with_suffix(".bad.json"))
        if self.demo:
            decks = json.loads((DEMO_DIR / "decks.json").read_text(encoding="utf-8"))["decks"]
            self.decks = decks
            for d in decks:
                self._generate(d, mode="saved" if not self.no_ai else "off")
            self._save()
            return decks
        return []

    def _save(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(json.dumps({"decks": self.decks}, indent=1, ensure_ascii=False).encode("utf-8"))
        tmp.replace(self.path)

    def deck(self, did: str) -> dict:
        d = next((x for x in self.decks if x["id"] == did), None)
        if d is None:
            raise KeyError(f"unknown deck {did}")
        return d

    # ------------------------------------------------------------------------------------------- writing and checking

    def _generate(self, d: dict, mode: Optional[str] = None) -> dict:
        mode = mode or self.ai_mode()
        src_text = ai.facts(d)
        checks: List[str] = []
        raw, by, first_spin, note = None, "plain", [], ""
        if mode == "live":
            try:
                raw, first_spin = ai.write(self._engine(), d)
                by = "claude"
            except Exception as exc:
                note = (f"Couldn't reach Claude ({type(exc).__name__}); this is the plain deck." if type(exc).__name__ in DOWN_ERRORS
                        else f"Claude could not write the deck ({type(exc).__name__}: {exc}); this is the plain deck.")
            self.usage = self._engine().telemetry.summary()
        elif mode == "saved":
            raw, by = self.saved(d["id"]), "claude (saved)"
            if raw is not None:
                first_spin = ai.spin_findings(raw, d)
        if raw is not None:
            probs = ai.check_problems(raw, d, src_text)
            if probs:
                note = f"Claude's draft still had {len(probs)} problem(s) after one repair attempt (e.g. {probs[0]}), so the plain deck is shown."
                raw, by = None, "plain"
        if raw is None:
            raw, by = M.plain_content(d), "plain"
            first_spin = []
        still = ai.spin_findings(raw, d)
        if first_spin:
            checks.append(f"The anti-spin guard found {len(first_spin)} problem(s) in the first draft; Claude was told about each one and rewrote it"
                          + (f", fixing {max(0, len(first_spin) - len(still))}. The rest were corrected by the rule-based pass." if still else ", fixing all of them."))
        ai.honest(raw, d, checks)
        d["content"] = raw
        d["by"] = by
        d["note"] = note
        d["checks"] = checks
        d["spin"] = {"first_draft": first_spin, "after_repair": still}
        d["honesty"] = self._honesty(d)
        d["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return d

    def _honesty(self, d: dict) -> List[str]:
        """What the guard says about the deck as it stands now (after any hand edits)."""
        return ai.check_problems(d["content"], d, ai.facts(d)) + ai.spin_findings(d["content"], d)

    def generate(self, did: str) -> dict:
        with self.lock:
            d = self._generate(self.deck(did))
            self._save()
            self.write_latest(did)
            return {"by": d["by"], "note": d["note"], "checks": d["checks"], "honesty": d["honesty"]}

    def edit(self, did: str, body: dict) -> Tuple[bool, str]:
        """Change one piece of text on a slide; the guard re-checks the whole deck."""
        with self.lock:
            d = self.deck(did)
            c = d.get("content")
            if not c:
                return False, "generate the deck first"
            value = str(body.get("value") or "").strip()[:400]
            field, section = str(body.get("field") or ""), str(body.get("section") or "")
            if section:
                if section not in ("wins", "misses", "risks", "asks", "summary_points"):
                    return False, "unknown section"
                items = c.get(section) or []
                try:
                    n = int(body.get("index"))
                    target = items[n]
                except (TypeError, ValueError, IndexError):
                    return False, "unknown item"
                if body.get("delete"):
                    items.pop(n)
                elif section == "summary_points":
                    items[n] = value
                else:
                    if field not in target or field == "source":
                        return False, "unknown field"
                    target[field] = value
            elif field in ("headline", "closing"):
                c[field] = value
            else:
                return False, "unknown field"
            d["by"] = d["by"] if "edited" in d["by"] else d["by"] + ", edited by you"
            d["honesty"] = self._honesty(d)
            self._save()
            return True, ""

    def fix(self, did: str) -> List[str]:
        with self.lock:
            d = self.deck(did)
            checks: List[str] = []
            ai.honest(d["content"], d, checks)
            d["checks"] = (d.get("checks") or []) + checks
            d["honesty"] = self._honesty(d)
            self._save()
            return checks

    def arrange(self, did: str, body: dict) -> None:
        with self.lock:
            d = self.deck(did)
            keys = {s["key"] for s in M.slides(d, d["content"])}
            if isinstance(body.get("order"), list):
                d["order"] = [k for k in body["order"] if k in keys]
            if isinstance(body.get("hidden"), list):
                d["hidden"] = [k for k in body["hidden"] if k in keys]
            if body.get("theme") in M.THEMES:
                d["theme"] = body["theme"]
            self._save()

    # ------------------------------------------------------------------------------------------- creating decks

    def create(self, body: dict) -> Tuple[bool, str, List[str]]:
        if body.get("type") not in M.TYPES:
            return False, f"type must be one of {', '.join(M.TYPES)}", []
        title = str(body.get("title") or "").strip()
        if not title:
            return False, "a deck needs a title", []
        ms, errors = M.parse_metrics(str(body.get("metrics_csv") or "")) if (body.get("metrics_csv") or "").strip() else ([], [])
        if errors:
            return False, "Fix the metrics CSV before building the deck.", errors
        items = M.parse_notes(str(body.get("notes") or ""))
        if not items and not ms:
            return False, "add notes (with headings wins, misses, risks, asks) or a metrics CSV", errors
        with self.lock:
            nums = [int(x["id"][1:]) for x in self.decks if x["id"][1:].isdigit()]
            d = {"id": f"d{max(nums, default=0) + 1}", "type": body["type"], "title": title[:120], "client": str(body.get("client") or "")[:80],
                 "period": str(body.get("period") or date.today().isoformat())[:60], "prev_period": str(body.get("prev_period") or "")[:60],
                 "presenter": str(body.get("presenter") or "")[:80], "theme": "midnight",
                 "team": [t.strip() for t in str(body.get("team") or self.s.team or "").split(",") if t.strip()],
                 "metrics": ms, "items": items, "timeline": []}
            self.decks.append(d)
            self._generate(d)
            self._save()
            self.write_latest(d["id"])
        return True, d["id"], errors

    def connect_jira(self, fields: dict) -> Tuple[bool, str]:
        if self.demo:
            return False, "Jira connections are disabled in the demo."
        cfg = {"site": str(fields.get("site") or "").strip(), "email": str(fields.get("email") or "").strip(),
               "jql": str(fields.get("jql") or jira.DEFAULT_JQL).strip(),
               "JIRA_API_TOKEN": str(fields.get("JIRA_API_TOKEN") or self.env.get("JIRA_API_TOKEN") or "").strip()}
        ok, detail = jira.test(cfg)
        if not ok or self.demo:
            return ok, detail + (" (demo: nothing was saved)" if ok else "")
        save_secrets(first_run.env_file(TOOL_DIR), {"JIRA_API_TOKEN": cfg["JIRA_API_TOKEN"]})
        self.env["JIRA_API_TOKEN"] = cfg["JIRA_API_TOKEN"]
        save_jira(self.settings_path, {"site": cfg["site"], "email": cfg["email"], "jql": cfg["jql"]})
        self.s.jira = {"site": cfg["site"], "email": cfg["email"], "jql": cfg["jql"]}
        return True, detail

    def jira_metrics(self, did: str) -> dict:
        if self.demo:
            return {"ok": False, "detail": "The demo has no Jira connection. Run without --demo to connect yours."}
        cfg = {**self.s.jira, "JIRA_API_TOKEN": self.env.get("JIRA_API_TOKEN", "")}
        if not cfg.get("site") or not cfg["JIRA_API_TOKEN"]:
            return {"ok": False, "detail": "Connect Jira first."}
        try:
            c = jira.counts(jira.fetch(cfg), date.today().isoformat())
        except Exception as exc:
            return {"ok": False, "detail": jira.friendly(exc)}
        with self.lock:
            d = self.deck(did)
            have = {m["name"]: m for m in d["metrics"]}
            for name, v, better in (("Issues done", c["done"], "up"), ("Issues open", c["open"], "down"), ("Issues overdue", c["overdue"], "down")):
                old = have.get(name)
                if old:
                    old["before"], old["now"] = old["now"], float(v)
                else:
                    d["metrics"].append({"name": name, "unit": "", "now": float(v), "before": None, "plan": None, "better": better})
            self._save()
        return {"ok": True, "detail": f"Jira: {c['done']} done, {c['open']} open, {c['overdue']} overdue. Regenerate the deck to use them."}

    def reset(self) -> bool:
        if not self.demo:
            return False
        with self.lock:
            if self.path.exists():
                self.path.unlink()
            self.decks = self._load()
        return True

    # ------------------------------------------------------------------------------------------- views

    def status(self) -> dict:
        connected = bool(self.s.jira.get("site")) and bool(self.env.get("JIRA_API_TOKEN"))
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "company": self.s.company, "usage": self.usage,
                "types": M.TYPES, "themes": M.THEMES,
                "connections": [{"id": "jira", "name": "Jira", "connected": connected, "site": self.s.jira.get("site", "")}]}

    def summaries(self) -> List[dict]:
        return [{"id": d["id"], "type": d["type"], "type_name": M.TYPES[d["type"]], "title": d["title"], "client": d.get("client", ""),
                 "period": d["period"], "status": M.status(d)[0], "slides": len([s for s in M.slides(d, d["content"]) if not s["hidden"]]),
                 "honesty": len(d.get("honesty") or []), "by": d.get("by", "")} for d in self.decks if d.get("content")]

    def view(self, did: str) -> dict:
        d = self.deck(did)
        g = GuardLog()
        for i in d["items"]:
            g.scan(i["id"], i["text"] + " " + i.get("mitigation", ""))
        rag, why = M.status(d)
        return {"id": d["id"], "type": d["type"], "type_name": M.TYPES[d["type"]], "title": d["title"], "client": d.get("client", ""),
                "period": d["period"], "presenter": d.get("presenter", ""), "theme": d.get("theme", "midnight"), "status": rag, "status_why": why,
                "metrics": M.metrics(d), "items": d["items"], "content": d["content"], "slides": M.slides(d, d["content"]),
                "by": d["by"], "note": d.get("note", ""), "checks": d.get("checks", []), "spin": d.get("spin", {}), "honesty": d.get("honesty", []),
                "generated_at": d.get("generated_at", ""), "injection_flags": [{"where": w, "phrase": p} for w, p in g.injection_flags], "ai": self.ai_mode()}

    def write_latest(self, did: Optional[str] = None) -> Path:
        d = self.deck(did) if did else (self.decks[0] if self.decks else None)
        data = {"tool": "deck-engine", "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(),
                "decks": self.summaries(), "claude_usage": self.usage, "injection_flags": []}
        if d:
            v = self.view(d["id"])
            data["deck"] = {"id": d["id"], "title": d["title"], "type": d["type"], "status": v["status"], "headline": d["content"]["headline"],
                            "misses": [m["text"] for m in d["content"]["misses"]], "spin_guard": d.get("spin"), "checks": d.get("checks"),
                            "honesty": d.get("honesty")}
            data["injection_flags"] = v["injection_flags"]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path

    # ------------------------------------------------------------------------------------------- API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        try:
            return self._api(method, parts, body)
        except KeyError as exc:
            return 404, {"error": str(exc).strip("'\"")}

    def _api(self, method: str, parts: List[str], body: dict) -> Tuple[int, object]:
        head = parts[0] if parts else ""
        key = (method, head, len(parts))
        if key == ("GET", "status", 1):
            return 200, self.status()
        if key == ("GET", "decks", 1):
            return 200, {"decks": self.summaries()}
        if key == ("POST", "decks", 1):
            ok, detail, errors = self.create(body)
            return (200, {"ok": True, "id": detail, "errors": errors}) if ok else (400, {"error": detail, "errors": errors})
        if key == ("POST", "reset", 1):
            return 200, {"ok": self.reset()}
        if key == ("POST", "connect", 2) and parts[1] == "jira":
            ok, detail = self.connect_jira(body.get("fields") or {})
            return 200, {"ok": ok, "detail": detail}
        if head != "deck" or len(parts) < 2:
            return 404, {"error": "unknown API endpoint"}
        did, sub = parts[1], (parts[2] if len(parts) > 2 else "")
        if method == "GET" and sub == "":
            return 200, self.view(did)
        if method == "GET" and sub == "export" and len(parts) == 4:
            d = self.deck(did)
            slug = "".join(ch if ch.isalnum() else "-" for ch in d["title"].lower()).strip("-")[:40]
            if parts[3] == "md":
                return 200, {"filename": f"{slug}.md", "mime": "text/markdown", "content": M.export_md(d, d["content"])}
            if parts[3] == "json":
                return 200, {"filename": f"{slug}.json", "mime": "application/json", "content": json.dumps(self.view(did), indent=1, ensure_ascii=False)}
            return 400, {"error": "export must be md or json"}
        if method != "POST":
            return 404, {"error": "unknown API endpoint"}
        if sub == "generate":
            return 200, self.generate(did)
        if sub == "edit":
            ok, why = self.edit(did, body)
            return (200, {"ok": True, "honesty": self.deck(did)["honesty"]}) if ok else (400, {"error": why})
        if sub == "fix":
            return 200, {"ok": True, "checks": self.fix(did), "honesty": self.deck(did)["honesty"]}
        if sub == "arrange":
            self.arrange(did, body)
            return 200, {"ok": True}
        if sub == "jira":
            return 200, self.jira_metrics(did)
        return 404, {"error": "unknown API endpoint"}
