"""Team Planner's application object: workspace, scheduler, calendars, Claude, and the JSON API the page calls."""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import ai, calendars, schedule
from .claude_engine import ClaudeError, Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_NOW, MODEL_PRICES, PRIORITIES, TOOL_DIR, data_dir, load_settings, output_dir
from .store import Store, parse_day, parse_dt


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class Planner:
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
            if self.s.timezone:
                self.store.data["workspace"]["timezone"] = self.s.timezone
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception:
                self.engine = None
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.plan: dict = {}
        self.prev: Optional[dict] = None
        self.last_diff: dict = {"moved": [], "status_changes": []}
        self.brief: Optional[dict] = None
        self.brief_mode = ""
        self.brief_problems: List[str] = []
        self.signin: Optional[calendars.GoogleSignIn] = None
        self.replan(first=True)

    # ----------------------------------------------------------------------------- basics

    def now(self) -> datetime:
        if self.demo:
            return DEMO_NOW + timedelta(seconds=time.monotonic() - self._started)
        return datetime.now().replace(second=0, microsecond=0)

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def tz(self) -> str:
        return self.store.data["workspace"].get("timezone") or self.s.timezone

    def scan(self) -> None:
        self.guard = GuardLog()
        for ev in self.store.data["events"]:
            if ev.get("source") in ("ics", "google"):
                self.guard.scan(f"event: {ev['title'][:40]}", ev["title"] + " " + ev.get("description", ""))

    def injection_flags(self) -> List[dict]:
        seen, out = set(), []
        for where, phrase in self.guard.injection_flags:
            if (where, phrase) not in seen:
                seen.add((where, phrase))
                out.append({"where": where, "phrase": phrase})
        return out

    def replan(self, first: bool = False) -> dict:
        with self.lock:
            self.scan()
            new = schedule.plan(self.store, self.now())
            self.last_diff = schedule.diff(None if first else self.plan, new)
            self.prev, self.plan = (None if first else self.plan), new
            self.make_brief(live=False)
            self.write_latest()
            return self.last_diff

    def make_brief(self, live: bool = True) -> None:
        """Saved answer in the demo while it still matches the plan; live Claude only when asked (it costs money); else rules."""
        self.brief_problems = []
        if live and self.engine is not None:
            try:
                ans, probs = ai.run_brief(self.engine, self.store, self.plan, self.guard)
            except ClaudeError as exc:
                ans, probs = None, [str(exc)]
            if ans:
                self.brief, self.brief_mode = ans, "live"
                return
            self.brief_problems = probs
        saved = self.saved.get("brief")
        if saved and self.ai_mode() == "saved" and not ai.brief_problems(saved, self.store, ai.facts(self.store, self.plan)) \
                and {r["task"] for r in saved["risks"]} == {t["id"] for t in ai.facts(self.store, self.plan)["risky_tasks"]}:
            self.brief, self.brief_mode = saved, "saved"
            return
        self.brief, self.brief_mode = ai.rules_brief(self.store, self.plan), "rules"

    def write_latest(self) -> dict:
        names = {p["id"]: p["name"] for p in self.store.data["people"]}
        risky = [{"id": t["id"], "title": t["title"], "assignee": names.get(t["assignee"]), "deadline": t.get("deadline"),
                  **{k: self.plan["tasks"][t["id"]][k] for k in ("status", "end", "unplaced_min")}}
                 for t in self.store.tasks if t["id"] in self.plan.get("tasks", {}) and self.plan["tasks"][t["id"]]["status"] in ai.RISKY]
        latest = {"tool": APP_NAME, "generated_at": self.plan["generated"], "demo": self.demo, "ai": self.ai_mode(),
                  "workspace": self.store.data["workspace"]["name"], "counts": self.plan["counts"],
                  "people": list(self.plan["people"].values()), "risky_tasks": risky, "blocks": self.plan["blocks"],
                  "tasks": [{"id": t["id"], "title": t["title"], "assignee": names.get(t["assignee"]), "deadline": t.get("deadline"),
                             "priority": PRIORITIES[t["priority"]], "status": t["status"],
                             "plan": self.plan["tasks"].get(t["id"], {}).get("status", "done" if t["status"] == "done" else "")} for t in self.store.tasks],
                  "brief": self.brief, "brief_mode": self.brief_mode,
                  "claude_usage": self.engine.telemetry.summary() if self.engine else None, "injection_flags": self.injection_flags()}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, ensure_ascii=False, indent=1).encode("utf-8"))
        return latest

    # ----------------------------------------------------------------------------- read models

    def status(self) -> dict:
        d = self.store.data
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "workspace": d["workspace"]["name"], "you": d["workspace"].get("you", ""),
                "people": d["people"], "projects": d["projects"], "settings": d["settings"], "now": self.now().isoformat(timespec="minutes"),
                "google": {"credentials": (TOOL_DIR / self.s.google_credentials).is_file(), "signed_in": (TOOL_DIR / "google_token.json").is_file()},
                "injection_flags": self.injection_flags(), "claude_usage": self.engine.telemetry.summary() if self.engine else None}

    def plan_view(self) -> dict:
        start = (self.now() - timedelta(days=self.now().weekday())).replace(hour=0, minute=0)
        end = start + timedelta(days=21)
        events = [e for e in self.store.data["events"] if parse_dt(e["end"]) and parse_dt(e["end"]) > start and parse_dt(e["start"]) < end]
        return {"plan": self.plan, "tasks": self.store.tasks, "events": events, "diff": self.last_diff, "brief": self.brief, "brief_mode": self.brief_mode,
                "brief_problems": self.brief_problems, "week_start": start.date().isoformat()}

    # ----------------------------------------------------------------------------- imports and exports

    def import_ics(self, person: str, content: str, source: str = "ics") -> dict:
        p = self.store.person(person)
        if p is None:
            return {"ok": False, "detail": f"Choose who this calendar belongs to ({person or 'nobody chosen'} is not on the team)."}
        if "BEGIN:VCALENDAR" not in (content or ""):
            return {"ok": False, "detail": "That is not an .ics calendar file."}
        start = self.now() - timedelta(days=self.now().weekday() + 1)
        evs = calendars.parse_ics(content, start, start + timedelta(days=int(self.store.data["settings"]["horizon_days"]) + 8), self.tz())
        return self._add_events(p, evs, source)

    def _add_events(self, p: dict, evs: List[dict], source: str) -> dict:
        added = 0
        for e in evs:
            ev, errs = self.store.add_event(p["id"], e["title"], e["start"].isoformat(timespec="minutes"), e["end"].isoformat(timespec="minutes"),
                                            source=source, save=False, ext=e.get("uid", ""))
            if ev:
                ev["description"] = (e.get("description") or "")[:500]
                added += 1
        self.store.save()
        d = self.replan()
        return {"ok": True, "detail": f"Added {added} busy event(s) to {p['name']}'s calendar (read-only copy). {len(d['moved'])} task(s) moved.",
                "added": added, "diff": d}

    def google_connect(self) -> dict:
        if self.demo:
            return {"ok": False, "detail": "Google sign-in is disabled in demo mode. Start without --demo to connect your calendar."}
        cred = TOOL_DIR / self.s.google_credentials
        if not cred.is_file():
            return {"ok": False, "detail": f"Save your Google OAuth client file (Desktop app) as {self.s.google_credentials} in this folder first. See HOW_TO_USE.md."}
        try:
            self.signin = calendars.GoogleSignIn(calendars.load_client(cred), TOOL_DIR / "google_token.json")
        except Exception as exc:
            return {"ok": False, "detail": str(exc)}
        return {"ok": True, "url": self.signin.url, "detail": "Approve read-only calendar access in the tab that opened, then press Sync."}

    def google_sync(self, person: str) -> dict:
        if self.demo:
            return {"ok": False, "detail": "Google sync is disabled in demo mode. Use the sample calendar instead."}
        p = self.store.person(person)
        cred, tok = TOOL_DIR / self.s.google_credentials, TOOL_DIR / "google_token.json"
        if p is None:
            return {"ok": False, "detail": "Choose whose calendar this is."}
        if not tok.is_file():
            return {"ok": False, "detail": "Sign in to Google first."}
        try:
            start = self.now() - timedelta(days=1)
            evs = calendars.fetch_google(calendars.load_client(cred), tok, start, start + timedelta(days=int(self.store.data["settings"]["horizon_days"]) + 2), self.tz())
        except Exception as exc:
            return {"ok": False, "detail": calendars.friendly(exc)}
        return self._add_events(p, evs, "google")

    def import_tasks_csv(self, content: str) -> dict:
        try:
            rows = list(csv.DictReader(io.StringIO((content or "").lstrip("﻿")), strict=True))
        except csv.Error:
            return {"ok": False, "detail": "That CSV is malformed. Use the task template."}
        made, errors = 0, []
        for n, r in enumerate(rows, 2):
            if None in r:
                errors.append(f"row {n}: too many columns; quote titles containing commas")
                continue
            low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            hours = low.get("estimate hours") or low.get("hours") or ""
            fields = {"title": low.get("title") or low.get("task") or low.get("name"), "assignee": low.get("assignee") or low.get("owner"),
                      "project": low.get("project") or None, "priority": low.get("priority") or 3, "deadline": low.get("deadline") or low.get("due") or None,
                      "earliest": low.get("not before") or None}
            try:
                fields["estimate_min"] = int(round(float(hours) * 60)) if hours else low.get("estimate minutes")
            except (ValueError, OverflowError):
                fields["estimate_min"] = None
            t, errs = self.store.add_task({k: v for k, v in fields.items() if v not in (None, "")}, save=False)
            if t:
                made += 1
            else:
                errors.append(f"row {n}: {'; '.join(errs)}")
        self.store.save()
        self.replan()
        return {"ok": made > 0, "detail": f"Added {made} task(s)." + (f" Skipped {len(errors)}: " + " | ".join(errors[:3]) if errors else "")}

    def export(self, fmt: str, person: str = "") -> dict:
        if person and not any(p["id"] == person for p in self.store.data["people"]):
            raise ValueError("Choose a person on the team.")
        folder = self.out_dir / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = self.now().strftime("%Y%m%d-%H%M%S")
        titles = {t["id"]: t["title"] for t in self.store.tasks}
        blocks = [b for b in self.plan["blocks"] if not person or b["person"] == person]
        if fmt == "ics":
            lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Team Planner//Plan export//EN", "CALSCALE:GREGORIAN"]
            for n, b in enumerate(blocks):
                s, e = parse_dt(b["start"]), parse_dt(b["end"])
                lines += ["BEGIN:VEVENT", f"UID:{b['task']}-{n}-{stamp}@team-planner.local", f"DTSTAMP:{datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}",
                          f"DTSTART:{s.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{e.strftime('%Y%m%dT%H%M%S')}",
                          "SUMMARY:" + f"{b['task']} {titles.get(b['task'], '')}".replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;"), "TRANSP:OPAQUE", "END:VEVENT"]
            lines.append("END:VCALENDAR")
            path, blob = folder / f"plan-{person or 'team'}-{stamp}.ics", "\r\n".join(lines) + "\r\n"
        elif fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow(["Person", "Task", "Title", "Start", "End", "Minutes", "Plan status"])
            names = {p["id"]: p["name"] for p in self.store.data["people"]}
            for b in blocks:
                w.writerow([names.get(b["person"]), b["task"], titles.get(b["task"], ""), b["start"], b["end"], b["minutes"], self.plan["tasks"][b["task"]]["status"]])
            path, blob = folder / f"plan-{person or 'team'}-{stamp}.csv", buf.getvalue()
        else:
            raise ValueError("format must be ics or csv")
        path.write_bytes(blob.encode("utf-8"))
        return {"ok": True, "file": path.name, "url": f"/exports/{path.name}", "blocks": len(blocks)}

    # ----------------------------------------------------------------------------- HTTP API

    def _changed(self, extra: Optional[dict] = None) -> Tuple[int, dict]:
        d = self.replan()
        out = {"ok": True, "diff": d}
        out.update(extra or {})
        return 200, out

    def api(self, method: str, parts: List[str], query: Dict[str, str], body: dict) -> Tuple[int, Any]:
        head, n = (parts[0] if parts else ""), len(parts)
        st = self.store
        if method == "GET":
            if head == "status" and n == 1:
                return 200, self.status()
            if head == "plan" and n == 1:
                return 200, self.plan_view()
            return 404, {"error": "unknown API endpoint"}
        if head == "task" and n == 1:
            t, errs = st.add_task(body.get("fields") or {})
            return self._changed({"task": t}) if t else (400, {"error": "; ".join(errs)})
        if head == "task" and n == 3 and parts[2] in ("done", "progress", "slip", "reopen"):
            t = st.task(parts[1])
            if t is None:
                return 404, {"error": f"task {parts[1]} does not exist"}
            if parts[2] == "done":
                t["status"] = "done"
                t["done_min"] = max(t.get("done_min", 0), t["estimate_min"])
            elif parts[2] == "reopen":
                t["status"] = "open"
            else:
                try:
                    mins = int(body.get("minutes"))
                except (TypeError, ValueError):
                    return 400, {"error": "minutes must be a whole number"}
                if not 0 < mins <= 4800:
                    return 400, {"error": "minutes must be between 1 and 4800"}
                if parts[2] == "progress":
                    t["done_min"] = min(t.get("done_min", 0) + mins, t["estimate_min"] + 4800)
                    if t["done_min"] >= t["estimate_min"]:
                        t["estimate_min"] = t["done_min"] + 30
                else:
                    t["estimate_min"] += mins
            st.save()
            return self._changed()
        if head == "task" and n == 2:
            t, errs = st.update_task(parts[1], body.get("fields") or {})
            return self._changed() if t else (404 if st.task(parts[1]) is None else 400, {"error": "; ".join(errs)})
        if head == "capture" and n == 1:
            text = str(body.get("text") or "").strip()
            if not text:
                return 400, {"error": "type a task, for example: Draft the Kestrel recovery plan, 3h, by Friday, Priya"}
            if self.engine is not None:
                try:
                    f, probs = ai.run_capture(self.engine, st, text, self.now().date())
                    if f:
                        return 200, {"mode": "live", "fields": f, "problems": st.clean(f)[1]}
                except ClaudeError:
                    pass
            f = ai.rules_capture(text, st, self.now().date())
            missing = [k for k in ("assignee", "estimate_min") if k not in f]
            return 200, {"mode": "rules", "fields": f, "problems": st.clean(f)[1] + [f"say {'who' if k == 'assignee' else 'how long (e.g. 3h)'}" for k in missing]}
        if head == "event" and n == 1:
            ev, errs = st.add_event(str(body.get("person") or ""), str(body.get("title") or "Busy"), str(body.get("start") or ""), str(body.get("end") or ""))
            return self._changed({"event": ev}) if ev else (400, {"error": "; ".join(errs)})
        if head == "event" and n == 3 and parts[2] == "delete":
            ev = next((e for e in st.data["events"] if e["id"] == parts[1]), None)
            if ev is None:
                return 404, {"error": "event not found"}
            if ev.get("source") != "manual":
                return 400, {"error": "imported events are a read-only copy of the calendar; remove them there and re-import"}
            st.data["events"].remove(ev)
            st.save()
            return self._changed()
        if head == "replan" and n == 1:
            return self._changed()
        if head == "brief" and n == 1:
            self.make_brief(live=True)
            self.write_latest()
            return 200, {"brief": self.brief, "brief_mode": self.brief_mode, "brief_problems": self.brief_problems}
        if head == "move" and n == 1:
            t = st.task(str(body.get("task") or ""))
            if t is None or st.person(str(body.get("to_person") or "")) is None:
                return 400, {"error": "unknown task or person"}
            before = self.plan["tasks"].get(t["id"], {}).get("status")
            st.update_task(t["id"], {"assignee": body["to_person"]})
            code, out = self._changed()
            out["task_status"] = {"before": before, "after": self.plan["tasks"].get(t["id"], {}).get("status")}
            return code, out
        if head == "import" and n == 2:
            if parts[1] == "ics":
                return 200, self.import_ics(str(body.get("person") or ""), str(body.get("content") or ""))
            if parts[1] == "sample" and self.demo:
                return 200, self.import_ics("tom", (DEMO_DIR / "tom_calendar.ics").read_text(encoding="utf-8"))
            if parts[1] == "csv":
                return 200, self.import_tasks_csv(str(body.get("content") or ""))
        if head == "google" and n == 2:
            if parts[1] == "connect":
                return 200, self.google_connect()
            if parts[1] == "sync":
                return 200, self.google_sync(str(body.get("person") or ""))
        if head == "export" and n == 1:
            if body.get("format") not in ("ics", "csv"):
                return 400, {"error": "format must be ics or csv"}
            try:
                return 200, self.export(body["format"], str(body.get("person") or ""))
            except ValueError as exc:
                return 400, {"error": str(exc)}
        return 404, {"error": "unknown API endpoint"}
