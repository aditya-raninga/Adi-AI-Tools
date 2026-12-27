"""The Workshop AI app: holds the boards, runs the Claude passes (or their saved / rule-based stand-ins) and answers the API."""
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from . import board as B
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


class WorkshopApp:
    name = APP_NAME

    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[Dict[str, str]] = None,
                 claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.no_ai = no_ai
        self.claude_client = claude_client
        self.settings_path = Path(settings_path) if settings_path else TOOL_DIR / "settings.ini"
        self.s = demo_settings() if demo else load_settings(self.settings_path)
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = {} if demo else (dict(env) if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent]))
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop(KEY, None)
        self.path = self.out_dir / ("boards-demo.json" if demo else "boards.json")
        self.lock = threading.RLock()
        self.engine: Optional[Engine] = None
        self.usage: Optional[dict] = None
        self.boards: List[dict] = self._load()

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

    def saved(self, bid: str) -> dict:
        try:
            return json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["boards"].get(bid, {})
        except (OSError, ValueError, KeyError):
            return {}

    def _load(self) -> List[dict]:
        if self.demo:
            boards = json.loads((DEMO_DIR / "boards.json").read_text(encoding="utf-8"))["boards"]
            self._save(boards)
            return boards
        if self.path.is_file():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))["boards"]
            except (ValueError, KeyError):
                self.path.replace(self.path.with_suffix(".bad.json"))
        return []

    def _save(self, boards: Optional[List[dict]] = None) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(json.dumps({"boards": boards if boards is not None else self.boards}, indent=1, ensure_ascii=False).encode("utf-8"))
        tmp.replace(self.path)

    def board(self, bid: str) -> dict:
        b = next((x for x in self.boards if x["id"] == bid), None)
        if b is None:
            raise KeyError(f"unknown board {bid}")
        return b

    def flags(self, b: dict) -> List[Tuple[str, str]]:
        g = GuardLog()
        for n in b["notes"]:
            g.scan(n["id"], n["text"])
        return g.injection_flags

    # ------------------------------------------------------------------------------------------- views

    def status(self) -> dict:
        connected = bool(self.s.jira.get("site")) and bool(self.env.get("JIRA_API_TOKEN"))
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "team": self.s.team,
                "votes_per_person": self.s.votes_per_person, "usage": self.usage,
                "templates": {k: {"name": v["name"], "stages": v["stages"], "frames": [f[0] for f in v["frames"]]} for k, v in B.TEMPLATES.items()},
                "connections": [{"id": "jira", "name": "Jira", "connected": connected, "site": self.s.jira.get("site", ""),
                                 "jql": self.s.jira.get("jql", jira.DEFAULT_JQL)}]}

    def summaries(self) -> List[dict]:
        return [{"id": b["id"], "title": b["title"], "template": b["template"], "template_name": B.TEMPLATES[b["template"]]["name"],
                 "client": b["client"], "date": b["date"], "notes": len(b["notes"]), "clusters": len(b["clusters"]), "actions": len(b["actions"]),
                 "votes": sum(B.note_votes(n) for n in b["notes"])} for b in self.boards]

    def view(self, bid: str) -> dict:
        with self.lock:
            b = self.board(bid)
            flags: Dict[str, List[str]] = {}
            for where, phrase in self.flags(b):
                flags.setdefault(where, []).append(phrase)
            per = self.s.votes_per_person
            return {**b, "notes": [{**n, "total": B.note_votes(n), "flags": flags.get(n["id"], [])} for n in b["notes"]],
                    "ranked": B.ranked_clusters(b), "priority": [c["id"] for c in B.priority_clusters(b)],
                    "votes_left": {p["name"]: per - B.votes_used(b, p["name"]) for p in b["participants"]},
                    "template_info": {"name": B.TEMPLATES[b["template"]]["name"], "stages": B.TEMPLATES[b["template"]]["stages"],
                                      "problem": B.TEMPLATES[b["template"]]["problem"]}, "ai": self.ai_mode()}

    # ------------------------------------------------------------------------------------------- edits

    def create_board(self, body: dict) -> Tuple[bool, str]:
        tpl = body.get("template")
        if tpl not in B.TEMPLATES:
            return False, f"template must be one of {', '.join(B.TEMPLATES)}"
        names = [p.strip() for p in str(body.get("participants") or "").split(",") if p.strip()]
        if not names:
            return False, "add at least one participant"
        day = str(body.get("date") or date.today().isoformat())
        try:
            date.fromisoformat(day)
        except ValueError:
            return False, "date must be YYYY-MM-DD"
        with self.lock:
            bid = B.next_id(self.boards, "b")
            b = B.new_board(bid, str(body.get("title") or ""), tpl, str(body.get("client") or ""), day,
                            [{"name": n[:60], "role": "", "email": ""} for n in names[:20]])
            self.boards.append(b)
            self._save()
        return True, bid

    def note(self, bid: str, body: dict) -> Tuple[bool, str]:
        with self.lock:
            b = self.board(bid)
            nid = body.get("id")
            if nid:
                n = B.by_id(b["notes"]).get(nid)
                if n is None:
                    return False, f"unknown note {nid}"
                if body.get("delete"):
                    b["notes"] = [x for x in b["notes"] if x["id"] != nid]
                    for c in b["clusters"]:
                        c["note_ids"] = [i for i in c["note_ids"] if i != nid]
                    b["clusters"] = [c for c in b["clusters"] if len(c["note_ids"]) >= 1]
                    self._save()
                    return True, nid
                if isinstance(body.get("text"), str) and body["text"].strip():
                    n["text"] = body["text"].strip()[:280]
                if body.get("color") in B.COLORS:
                    n["color"] = body["color"]
                if isinstance(body.get("x"), (int, float)) and isinstance(body.get("y"), (int, float)):
                    n["x"], n["y"] = round(body["x"]), round(body["y"])
                    new_frame = B.frame_at(b, n["x"], n["y"])
                    if new_frame != n["frame"]:
                        n["frame"] = new_frame
                        for c in b["clusters"]:  # a note moved to another frame leaves its cluster
                            c["note_ids"] = [i for i in c["note_ids"] if i != nid]
                self._save()
                return True, nid
            text = str(body.get("text") or "").strip()
            if not text:
                return False, "a note needs text"
            x, y = body.get("x"), body.get("y")
            n = B.add_note(b, text, str(body.get("author") or ""), str(body.get("frame") or ""),
                           x if isinstance(x, (int, float)) else None, y if isinstance(y, (int, float)) else None, str(body.get("color") or ""))
            self._save()
            return True, n["id"]

    def vote(self, bid: str, body: dict) -> Tuple[bool, str]:
        with self.lock:
            ok, why = B.vote(self.board(bid), str(body.get("note_id", "")), str(body.get("voter", "")), int(body.get("delta", 1)),
                             self.s.votes_per_person)
            if ok:
                self._save()
            return ok, why

    def stage(self, bid: str, n: int) -> None:
        with self.lock:
            b = self.board(bid)
            b["stage"] = max(0, min(int(n), len(B.TEMPLATES[b["template"]]["stages"]) - 1))
            self._save()

    def action_edit(self, bid: str, body: dict) -> Tuple[bool, str]:
        with self.lock:
            b = self.board(bid)
            a = B.by_id(b["actions"]).get(str(body.get("id", "")))
            if a is None:
                return False, "unknown action"
            if body.get("delete"):
                b["actions"] = [x for x in b["actions"] if x["id"] != a["id"]]
            else:
                if body.get("owner") in [p["name"] for p in b["participants"]] + ["to be agreed"]:
                    a["owner"] = body["owner"]
                if body.get("status") in ("open", "done"):
                    a["status"] = body["status"]
                if isinstance(body.get("title"), str) and body["title"].strip():
                    a["title"] = body["title"].strip()[:200]
            self._save()
            return True, a["id"]

    # ------------------------------------------------------------------------------------------- Claude passes

    def _run(self, bid: str, kind: str):
        """(raw, by, note) for one pass: live Claude, the saved demo answer, or None for the rules."""
        b = self.board(bid)
        mode = self.ai_mode()
        check = {"clusters": ai.cluster_problems, "facilitation": ai.facilitate_problems, "actions": ai.actions_problems}[kind]
        raw, by, note = None, "rules", ""
        if mode == "live":
            try:
                raw = {"clusters": ai.run_cluster, "facilitation": ai.run_facilitate, "actions": ai.run_actions}[kind](self._engine(), b)
                by = "claude"
            except Exception as exc:
                note = f"Claude could not do this ({type(exc).__name__}); the rule-based version is shown."
            self.usage = self._engine().telemetry.summary()
        elif mode == "saved":
            raw, by = self.saved(bid).get(kind), "claude (saved)"
        if raw is not None:
            probs = check(raw, b)
            if probs:
                note = f"Claude's answer failed {len(probs)} check(s) (e.g. {probs[0]}), so the rule-based version is used."
                raw = None
        return raw, by if raw is not None else "rules", note

    def cluster(self, bid: str) -> dict:
        with self.lock:
            b = self.board(bid)
            raw, by, note = self._run(bid, "clusters")
            if raw is None:
                raw = B.rule_clusters(b)
            B.apply_clusters(b, raw, by)
            self._save()
            self.write_latest(bid)
            return {"clusters": len(b["clusters"]), "by": by, "note": note}

    def facilitate(self, bid: str) -> dict:
        with self.lock:
            b = self.board(bid)
            raw, by, note = self._run(bid, "facilitation")
            if raw is None:
                raw = ai.rule_facilitation(b)
            raw.pop("_tools", None)
            b["facilitation"] = {**raw, "by": by, "note": note}
            self._save()
            return b["facilitation"]

    def actions(self, bid: str) -> dict:
        with self.lock:
            b = self.board(bid)
            if not b["clusters"]:
                self.cluster(bid)
            raw, by, note = self._run(bid, "actions")
            if raw is None:
                raw = B.rule_actions(b)
            b["actions"] = [{"id": f"a{n + 1}", "title": a["title"], "owner": a["owner"], "due": a["due"], "note_ids": a["note_ids"],
                             "acceptance": a.get("acceptance", ""), "by": by, "status": "open"} for n, a in enumerate(raw["actions"])]
            self._save()
            self.write_latest(bid)
            return {"actions": len(b["actions"]), "by": by, "note": note}

    # ------------------------------------------------------------------------------------------- import / Jira

    def import_notes(self, bid: str, fmt: str, text: str) -> dict:
        rows, errors = B.parse_notes(fmt, text)
        with self.lock:
            b = self.board(bid)
            titles = {f["title"].lower(): f["id"] for f in b["frames"]}
            for r in rows:
                fr = r["frame"] if r["frame"] in B.by_id(b["frames"]) else titles.get(r["frame"].lower(), b["frames"][0]["id"])
                B.add_note(b, r["text"], r["author"], fr)
            self._save()
        return {"added": len(rows), "errors": errors[:10]}

    def connect_jira(self, fields: dict) -> Tuple[bool, str]:
        if self.demo:
            return False, "Jira connections are disabled in demo mode. Run without --demo to connect your account."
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

    def jira_notes(self, bid: str) -> dict:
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
            b = self.board(bid)
            for r in rows:
                B.add_note(b, r["title"], r["person"], b["frames"][0]["id"], color="blue")
            self._save()
        return {"ok": True, "detail": f"Added {len(rows)} sticky note(s) from Jira to {b['frames'][0]['title']}."}

    def reset(self) -> bool:
        if not self.demo:
            return False
        with self.lock:
            self.boards = self._load()
        return True

    # ------------------------------------------------------------------------------------------- latest.json

    def write_latest(self, bid: Optional[str] = None) -> Path:
        b = self.board(bid) if bid else (self.boards[0] if self.boards else None)
        data = {"tool": "workshop-ai", "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": self.demo,
                "ai": self.ai_mode(), "boards": self.summaries(), "claude_usage": self.usage, "injection_flags": []}
        if b:
            data["board"] = {"id": b["id"], "title": b["title"], "template": b["template"],
                             "top_clusters": [{"label": c["label"], "votes": c["votes"], "notes": c["size"]} for c in B.ranked_clusters(b)[:5]],
                             "actions": [{k: a[k] for k in ("title", "owner", "due")} for a in b["actions"]]}
            data["injection_flags"] = [{"where": w, "phrase": p} for w, p in self.flags(b)]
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
        except (TypeError, ValueError, OverflowError):
            return 400, {"error": "Invalid request values. Check the fields and try again."}

    def _api(self, method: str, parts: List[str], body: dict) -> Tuple[int, object]:
        head = parts[0] if parts else ""
        if (method, head, len(parts)) == ("GET", "status", 1):
            return 200, self.status()
        if (method, head, len(parts)) == ("GET", "boards", 1):
            return 200, {"boards": self.summaries()}
        if (method, head, len(parts)) == ("POST", "boards", 1):
            ok, detail = self.create_board(body)
            return (200, {"ok": True, "id": detail}) if ok else (400, {"error": detail})
        if (method, head, len(parts)) == ("POST", "reset", 1):
            return 200, {"ok": self.reset()}
        if (method, head, len(parts)) == ("POST", "connect", 2) and parts[1] == "jira":
            ok, detail = self.connect_jira(body.get("fields") or {})
            return 200, {"ok": ok, "detail": detail}
        if head != "board" or len(parts) < 2:
            return 404, {"error": "unknown API endpoint"}
        bid, sub = parts[1], (parts[2] if len(parts) > 2 else "")
        if method == "GET" and sub == "":
            return 200, self.view(bid)
        if method == "GET" and sub == "export" and len(parts) == 4:
            try:
                name, mime, content = B.export(self.board(bid), parts[3])
            except ValueError as exc:
                return 400, {"error": str(exc)}
            return 200, {"filename": name, "mime": mime, "content": content}
        if method != "POST":
            return 404, {"error": "unknown API endpoint"}
        if sub == "note":
            ok, detail = self.note(bid, body)
            return (200, {"ok": True, "id": detail}) if ok else (400, {"error": detail})
        if sub == "vote":
            ok, detail = self.vote(bid, body)
            return (200, {"ok": True}) if ok else (400, {"error": detail})
        if sub == "stage":
            self.stage(bid, int(body.get("stage") or 0))
            return 200, {"ok": True}
        if sub == "tidy":
            with self.lock:
                B.layout(self.board(bid))
                self._save()
            return 200, {"ok": True}
        if sub == "cluster":
            return 200, self.cluster(bid)
        if sub == "facilitate":
            return 200, self.facilitate(bid)
        if sub == "actions":
            return 200, self.actions(bid)
        if sub == "action":
            ok, detail = self.action_edit(bid, body)
            return (200, {"ok": True}) if ok else (400, {"error": detail})
        if sub == "import":
            if body.get("format") not in ("csv", "json") or not isinstance(body.get("text"), str):
                return 400, {"error": "format must be csv or json, and text a string"}
            return 200, self.import_notes(bid, body["format"], body["text"])
        if sub == "jira":
            return 200, self.jira_notes(bid)
        return 404, {"error": "unknown API endpoint"}
