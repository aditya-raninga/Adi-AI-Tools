"""Project OS's application object: the workspace, the generator, the rules engine, and the JSON API the page calls."""
from __future__ import annotations

import copy
import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import generator, io_formats, jira
from .jira_sync import JiraSync
from . import accountability
from .boards import Store, describe_rule, is_done, item_done, parse_day, validate_spec
from .claude_engine import ClaudeError, Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_NOW, MODEL_PRICES, TOOL_DIR, data_dir, load_settings, output_dir
from .env import save_secrets
from .first_run import env_file


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class ProjectOS:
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
        self.saved: dict = {}
        if demo:
            data = json.loads((DEMO_DIR / "workspace.json").read_text(encoding="utf-8"))
            self.store = Store(data, self.out_dir / "demo_workspace.json", now=self.now)
            self.store.save()
            self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        else:
            self.store = Store.open(data_dir() / "workspace.json", now=self.now, name=self.s.workspace)
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception:
                self.engine = None
        self.guard = GuardLog()
        self.lock = threading.RLock()
        self.last_check: List[dict] = []
        self._scan()
        self.sync = JiraSync(self)

    def now(self) -> datetime:
        if self.demo:
            return DEMO_NOW + timedelta(seconds=time.monotonic() - self._started)
        return datetime.now().astimezone()

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def you(self) -> str:
        return self.store.data["workspace"].get("you") or ""

    def _scan(self) -> None:
        """Imported item names are third-party text: flag any that try to instruct an AI."""
        self.guard = GuardLog()
        for b in self.store.data["boards"]:
            if b.get("source") in ("jira", "jira_sync", "csv"):
                for it in b["items"]:
                    self.guard.scan(f"{b['name']} / {it['name'][:40]}", it["name"] + " " + " ".join(str(v) for v in it["values"].values()))

    def injection_flags(self) -> List[dict]:
        seen, out = set(), []
        for where, phrase in self.guard.injection_flags:
            if (where, phrase) not in seen:
                seen.add((where, phrase))
                out.append({"where": where, "phrase": phrase})
        return out

    # ----------------------------------------------------------------------------- read models

    def board_summary(self, b: dict) -> dict:
        today = self.now().date()
        sc, dc = self.store.status_col(b), self.store.due_col(b)
        done = sum(1 for i in b["items"] if item_done(self.store, b, i))
        stuck = sum(1 for i in b["items"] if sc and "stuck" in str(i["values"].get(sc["id"], "")).lower())
        overdue = sum(1 for i in b["items"] if dc and parse_day(i["values"].get(dc["id"])) and parse_day(i["values"][dc["id"]]) < today
                      and not item_done(self.store, b, i))
        return {"id": b["id"], "name": b["name"], "client": b.get("client", ""), "items": len(b["items"]), "done": done,
                "pct": round(100 * done / len(b["items"])) if b["items"] else 0, "stuck": stuck, "overdue": overdue,
                "automations": len(b["automations"]), "source": b.get("source", ""),
                "accountability_gaps": len(accountability.gaps(self.store.data["people"], b))}

    def dashboard(self) -> dict:
        today = self.now().date()
        boards = [self.board_summary(b) for b in self.store.data["boards"]]
        load: Dict[str, dict] = {p["id"]: {"id": p["id"], "name": p["name"], "open": 0, "overdue": 0, "stuck": 0, "done": 0}
                                 for p in self.store.data["people"]}
        status_mix: Dict[str, int] = {}
        overdue_items = []
        for b in self.store.data["boards"]:
            sc, oc, dc = self.store.status_col(b), self.store.owner_col(b), self.store.due_col(b)
            for it in b["items"]:
                st = it["values"].get(sc["id"], "") if sc else ""
                status_mix[st] = status_mix.get(st, 0) + 1
                owner = it["values"].get(oc["id"]) if oc else None
                d = parse_day(it["values"].get(dc["id"])) if dc else None
                done = is_done(st)
                late = bool(d and d < today and not done)
                if owner in load:
                    row = load[owner]
                    row["done" if done else "open"] += 1
                    row["overdue"] += late
                    row["stuck"] += "stuck" in st.lower()
                if late:
                    overdue_items.append({"board": b["id"], "board_name": b["name"], "item": it["id"], "name": it["name"], "due": d.isoformat(),
                                          "days": (today - d).days, "owner": owner, "status": st})
        gaps = [gap for board in self.store.data["boards"] for gap in accountability.gaps(self.store.data["people"], board)]
        return {"accountability_gaps": gaps, "boards": boards, "workload": sorted(load.values(), key=lambda r: -r["open"]), "status_mix": status_mix,
                "overdue": sorted(overdue_items, key=lambda x: -x["days"]),
                "recent": [dict(x, board_name=next((b["name"] for b in self.store.data["boards"] if b["id"] == x["board"]), ""))
                           for x in self.store.data["log"][-8:][::-1]],
                "totals": {"boards": len(boards), "items": sum(b["items"] for b in boards), "done": sum(b["done"] for b in boards),
                           "stuck": sum(b["stuck"] for b in boards), "overdue": len(overdue_items), "accountability_gaps": len(gaps),
                           "automations": sum(b["automations"] for b in boards), "rule_runs": len(self.store.data["log"])}}

    def board_view(self, bid: str) -> Optional[dict]:
        b = self.store.board(bid)
        if b is None:
            return None
        names = {p["id"]: p["name"] for p in self.store.data["people"]}
        out = dict(b)
        out["automations"] = [dict(r, text=describe_rule(r, names)) for r in b["automations"]]
        out["items"] = [dict(it, accountability=accountability.resolve(self.store.data["people"], b, it)) for it in b["items"]]
        out["accountability_gaps"] = accountability.gaps(self.store.data["people"], b)
        out["summary"] = self.board_summary(b)
        out["log"] = [x for x in self.store.data["log"] if x["board"] == bid][-60:][::-1]
        return out

    def status(self) -> dict:
        unread = [n for n in self.store.data["notifications"] if not n["read"]]
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "workspace": self.store.data["workspace"]["name"], "you": self.you(),
                "today": self.now().date().isoformat(),
                "people": self.store.data["people"], "boards": [self.board_summary(b) for b in self.store.data["boards"]],
                "unread": len(unread), "templates": [{"id": k, "name": v[0], "description": v[1], "prompt": v[2]} for k, v in generator.TEMPLATES.items()],
                "jira": {"site": self.s.jira_site, "email": self.s.jira_email, "token_saved": bool(self.env.get("JIRA_API_TOKEN"))},
                "injection_flags": self.injection_flags(), "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "demo_prompt": (self.saved.get("generate") or {}).get("prompt", "")}

    def write_latest(self) -> dict:
        d = self.dashboard()
        latest = {"tool": APP_NAME, "generated_at": self.now().replace(microsecond=0).isoformat(), "demo": self.demo, "ai": self.ai_mode(),
                  "workspace": self.store.data["workspace"]["name"], "totals": d["totals"], "boards": d["boards"], "workload": d["workload"],
                  "overdue": d["overdue"][:50], "accountability_gaps": d["accountability_gaps"],
                  "automations": [{"board": b["name"], "rule": describe_rule(r, {p["id"]: p["name"] for p in self.store.data["people"]}),
                                   "enabled": r.get("enabled", True), "runs": r.get("runs", 0)} for b in self.store.data["boards"] for r in b["automations"]],
                  "notifications": self.store.data["notifications"][-50:],
                  "claude_usage": self.engine.telemetry.summary() if self.engine else None, "injection_flags": self.injection_flags()}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, ensure_ascii=False, indent=1).encode("utf-8"))
        return latest

    # ----------------------------------------------------------------------------- actions

    def generate(self, description: str, name: str = "") -> dict:
        description = (description or "").strip()
        if len(description) < 15:
            return {"ok": False, "detail": "Describe how you run projects in a sentence or two (stages, approvals, what to track)."}
        people = self.store.data["people"]
        today = self.now().date()
        saved = self.saved.get("generate") or {}
        if self.engine is None and self.demo and not self.no_ai and description.lower() == (saved.get("prompt") or "").lower():
            probs = generator.answer_problems(saved["answer"], [p["id"] for p in people], today)
            if not probs:
                spec = generator.from_answer(saved["answer"])
                if name:
                    spec["name"] = name
                return {"ok": True, "mode": "saved", "spec": spec, "problems": []}
        if self.engine is not None:
            try:
                spec, probs = generator.generate(self.engine, description, people, today)
                if spec:
                    if name:
                        spec["name"] = name
                    self.write_latest()
                    return {"ok": True, "mode": "live", "spec": spec, "problems": []}
                note = "Claude's board failed the checks twice, so the built-in generator made this one."
            except ClaudeError as exc:
                probs, note = [str(exc)], f"Claude could not answer ({exc}), so the built-in generator made this one."
        else:
            probs, note = [], ""
        spec = generator.rules_spec(description, people, self.you() or None, today, name=name or "New project board")
        return {"ok": True, "mode": "rules", "spec": spec, "problems": probs, "note": note}

    def create_board(self, body: dict) -> Tuple[int, dict]:
        if body.get("template"):
            spec = generator.template_spec(body["template"], self.store.data["people"], self.you() or None, self.now().date(), body.get("name") or "")
            if spec is None:
                return 400, {"error": "unknown template"}
            source = "template"
        else:
            spec, source = body.get("spec"), body.get("source") or "generated"
        if body.get("client"):
            spec = dict(spec, client=str(body["client"])[:80])
        b, probs = self.store.create_board(spec or {}, source=source)
        if b is None:
            return 400, {"error": "; ".join(probs[:6]), "problems": probs}
        self.write_latest()
        return 200, {"ok": True, "board": b["id"]}

    def add_automation(self, bid: str, when: dict, then: dict) -> Tuple[int, dict]:
        b = self.store.board(bid)
        if b is None:
            return 404, {"error": "board not found"}
        spec = {"name": b["name"], "columns": [{"title": c["title"], "type": c["type"], "options": c.get("options")} for c in b["columns"]],
                "groups": [{"title": g["title"]} for g in b["groups"]],
                "automations": [{"when": {k: v for k, v in (when or {}).items() if v not in (None, "")},
                                 "then": {k: v for k, v in (then or {}).items() if v not in (None, "")}}]}
        if isinstance(spec["automations"][0]["then"].get("days"), str) and spec["automations"][0]["then"]["days"].lstrip("-").isdigit():
            spec["automations"][0]["then"]["days"] = int(spec["automations"][0]["then"]["days"])
        probs = validate_spec(spec, self.store.people_ids())
        probs = [p for p in probs if p.startswith("automation")]
        if probs:
            return 400, {"error": "; ".join(probs)}
        with self.store.lock:
            n = max([int(r["id"][1:]) for r in b["automations"]] + [0]) + 1
            b["automations"].append({"id": f"r{n}", "when": spec["automations"][0]["when"], "then": spec["automations"][0]["then"],
                                     "enabled": True, "runs": 0})
            self.store.save()
        self.write_latest()
        return 200, {"ok": True}

    def import_jira(self, body: dict) -> dict:
        site = jira.site_of(body.get("site") or self.s.jira_site)
        email = (body.get("email") or self.s.jira_email).strip()
        token = (body.get("token") or "").strip()
        if token:
            save_secrets(env_file(TOOL_DIR), {"JIRA_API_TOKEN": token})
            self.env["JIRA_API_TOKEN"] = token
        try:
            raw = jira.fetch(site, email, token or self.env.get("JIRA_API_TOKEN", ""), body.get("jql") or "")
        except Exception as exc:
            return {"ok": False, "detail": str(exc) if isinstance(exc, ValueError) else jira.friendly(exc)}
        return self._jira_board(jira.normalise(raw, site), body.get("name") or f"Jira import ({site})")

    def _jira_board(self, records: List[dict], name: str) -> dict:
        spec, counts = io_formats.jira_spec(records, name, self.store)
        b, probs = self.store.create_board(spec, source="jira")
        if b is None:
            return {"ok": False, "detail": "; ".join(probs[:4])}
        self._scan()
        self.write_latest()
        return {"ok": True, "board": b["id"], "detail": f"Created board '{b['name']}' with {counts['items']} items (read-only copy; Jira is unchanged).",
                "counts": counts}

    # ----------------------------------------------------------------------------- HTTP API

    def api(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        if parts and parts[0] == "sync":
            if method != "POST":
                return 405, {"error": "sync controls require POST"}
            try:
                if parts == ["sync", "connect"]:
                    return 200, self.sync.connect(body)
                if len(parts) == 3 and parts[1] == "board":
                    return 200, self.sync.control(parts[2], body)
            except ValueError as exc:
                return 400, {"error": str(exc)}
            return 404, {"error": "unknown sync endpoint"}
        with self.store.lock:
            code, result = self._local_api(method, parts, query, body)
            result = copy.deepcopy(result)
        if method != "GET":
            self.sync.wake.set()
        return code, result

    def _local_api(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        head, n = (parts[0] if parts else ""), len(parts)
        st = self.store
        if method == "GET":
            if head == "status" and n == 1:
                return 200, self.status()
            if head == "accountability" and n == 1:
                return 200, {"gaps": self.dashboard()["accountability_gaps"]}
            if head == "dashboard" and n == 1:
                return 200, self.dashboard()
            if head == "board" and n == 2:
                v = self.board_view(parts[1])
                return (200, v) if v else (404, {"error": "board not found"})
            if head == "notifications" and n == 1:
                names = {b["id"]: b["name"] for b in st.data["boards"]}
                return 200, {"notifications": [dict(x, board_name=names.get(x["board"], "")) for x in st.data["notifications"][::-1][:200]]}
            return 404, {"error": "unknown API endpoint"}
        if head == "generate" and n == 1:
            return 200, self.generate(str(body.get("description") or ""), str(body.get("name") or ""))
        if head == "board" and n == 1:
            return self.create_board(body)
        if head == "item" and n == 2:
            it, errs = st.add_item(parts[1], str(body.get("name") or ""), str(body.get("group") or ""), body.get("values") or {})
            if it:
                self.write_latest()
            return (200, {"ok": True, "item": it}) if it else (400, {"error": "; ".join(errs)})
        if head == "item" and n == 3:
            bid, iid = parts[1], parts[2]
            board = st.board(bid)
            linked = st.item(board, iid) if board else None
            if linked and linked.get("jira_key") and (body.get("delete") or body.get("column") == "jira_key"):
                return 400, {"error": "Linked Jira items cannot be deleted or re-keyed locally. Pause sync to stop updates; delete in Jira if appropriate."}
            if body.get("delete"):
                errs = st.delete_item(bid, iid)
            elif "group" in body:
                errs = st.move_item(bid, iid, str(body["group"]))
            else:
                errs = st.set_value(bid, iid, str(body.get("column") or ""), body.get("value"))[1]
            if not errs:
                self.write_latest()
            return (200, {"ok": True, "board": self.board_view(bid)}) if not errs else (400, {"error": "; ".join(errs)})
        if head == "accountability" and n == 3:
            board = st.board(parts[1])
            item = st.item(board, parts[2]) if board else None
            if item is None:
                return 404, {"error": "task not found"}
            inherit = body.get("inherit") is True
            if inherit and "person" in body:
                return 400, {"error": "choose either a task assignment or RACI inheritance"}
            if not inherit:
                if "person" not in body:
                    return 400, {"error": "provide a team member, null to clear, or inherit: true"}
                person = body["person"]
                if person is not None and (not isinstance(person, str) or person not in st.people_ids()):
                    return 400, {"error": "Accountable must be a team member, or null to leave unassigned"}
                item["accountable"] = person
            else:
                item.pop("accountable", None)
            item["updated"] = st.now_iso()
            st.save()
            self.write_latest()
            return 200, {"ok": True, "board": self.board_view(board["id"])}
        if head == "automation" and n == 2:
            if "enabled" in body:
                b = st.board(parts[1])
                r = next((x for x in (b or {}).get("automations", []) if x["id"] == body.get("rule")), None)
                if r is None:
                    return 404, {"error": "rule not found"}
                r["enabled"] = bool(body["enabled"])
                st.save()
                return 200, {"ok": True}
            return self.add_automation(parts[1], body.get("when") or {}, body.get("then") or {})
        if head == "raci" and n == 2:
            b = st.board(parts[1])
            if b is None:
                return 404, {"error": "board not found"}
            try:
                index = int(body.get("row"))
                if index < 0:
                    raise IndexError
                row = copy.deepcopy(b["raci"][index])
            except (TypeError, ValueError, IndexError):
                return 400, {"error": "unknown RACI row"}
            role, pid = body.get("role"), body.get("person")
            if role not in ("R", "A", "C", "I", "-") or pid not in st.people_ids():
                return 400, {"error": "role must be R, A, C or I and the person must be on the team"}
            for k in ("R", "C", "I"):
                row[k] = [x for x in row.get(k, []) if x != pid]
            if role == "-" and row.get("A") == pid:
                return 400, {"error": "each row needs one Accountable person: make someone else A first"}
            if role == "A":
                row["A"] = pid
            elif role != "-" and row.get("A") != pid:
                row.setdefault(role, []).append(pid)
            if not row["R"]:
                return 400, {"error": "each row needs at least one Responsible person"}
            b["raci"][index] = row
            st.save()
            self.write_latest()
            return 200, {"ok": True}
        if head == "check" and n == 1:
            self.last_check = st.daily_check()
            self.write_latest()
            return 200, {"ok": True, "fired": self.last_check}
        if head == "notifications" and n == 2 and parts[1] == "read":
            for x in st.data["notifications"]:
                x["read"] = True
            st.save()
            return 200, {"ok": True}
        if head == "export" and n == 1:
            b = st.board(str(body.get("board") or ""))
            if b is None:
                return 404, {"error": "board not found"}
            if body.get("format") not in io_formats.FORMATS:
                return 400, {"error": "format must be one of " + ", ".join(io_formats.FORMATS)}
            path = io_formats.write_export(st, b, body["format"], self.out_dir / "exports", self.now().strftime("%Y%m%d-%H%M%S"))
            return 200, {"ok": True, "file": path.name, "url": f"/exports/{path.name}"}
        if head == "import" and n == 2:
            if parts[1] == "csv":
                try:
                    counts = io_formats.import_csv(st, str(body.get("board") or ""), str(body.get("content") or ""))
                except ValueError as exc:
                    return 200, {"ok": False, "detail": str(exc)}
                self._scan()
                self.write_latest()
                return 200, {"ok": True, "detail": f"Added {counts['items']} items.", "counts": counts}
            if parts[1] == "jira":
                return 200, self.import_jira(body)
            if parts[1] == "sample":
                recs, _ = jira.from_export((DEMO_DIR / "jira_export_sample.json").read_text(encoding="utf-8"))
                return 200, self._jira_board(recs, "Ostrander Investor Portal (from Jira)")
        return 404, {"error": "unknown API endpoint"}
