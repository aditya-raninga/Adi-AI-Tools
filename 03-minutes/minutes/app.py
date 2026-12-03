"""Minutes: the meeting notebook behind the web page, the MCP server and the evals.

Meetings come from demo_data/ (demo) or my_data/ (your transcripts, notes and RAID log), plus calls captured by
Call Compass when it sits next to this folder. Your typed notes, new meetings and enhance results are kept in one
local store file. Enhance uses Claude when a key is set, the saved demo answer in the demo, else the rules.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from . import ai, enhance as en, sources
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, MODEL_PRICES, SIBLING_LIVE, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .text import fmt_day, norm, parse_day


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def _hash(meeting: dict) -> str:
    blob = json.dumps([meeting.get("notes", ""), meeting.get("transcript", [])], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


class MinutesApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo = demo
        self.env = env or {}
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.saved = self._json(DEMO_DIR / "saved_claude.json") if demo else {}
        self.store_path = self.out_dir / "demo_store.json" if demo else self.s.data_dir / "minutes_store.json"
        # The demo starts fresh every run (so Enhance can be shown again); your own store is kept between runs.
        self.store = (None if demo else self._json(self.store_path)) or {"meetings": {}, "notes": {}, "enhanced": {}}
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception as exc:
                self.warnings.append(f"Claude is off: {exc}")
        self.base: List[dict] = []
        self.raid: List[dict] = []
        self.calendar: List[dict] = []
        self.reload()

    @staticmethod
    def _json(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------------ data

    def reload(self) -> None:
        d = self.s.data_dir
        base: List[dict] = []
        for p in sorted((d / "meetings").glob("*.json")) if (d / "meetings").is_dir() else []:
            m = self._json(p)
            if m.get("id") and m.get("title"):
                base.append(m)
        tdir = d / "transcripts"
        if not self.demo and tdir.is_dir():
            for p in sorted(tdir.iterdir()):
                if p.suffix.lower() not in (".vtt", ".srt", ".txt", ".md", ".docx") or not p.is_file():
                    continue
                try:
                    text = sources.docx_text(p.read_bytes()) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8-sig", errors="replace")
                except Exception as exc:
                    self.warnings.append(f"Could not read {p.name}: {exc}")
                    continue
                m = re.search(r"(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)", p.name)
                base.append({"id": "file-" + re.sub(r"[^a-z0-9]+", "-", p.stem.lower()).strip("-")[:50], "title": re.sub(r"\s*20\d\d[-_.]?\d\d[-_.]?\d\d\s*", " ", p.stem).strip(" -_") or p.stem,
                             "date": f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else date.today().isoformat(), "attendees": [], "template": "client",
                             "notes": "", "transcript": sources.parse_transcript(text), "source": p.name})
        if not self.demo:
            base += sources.live_sessions(SIBLING_LIVE)
        for m in base:
            if not m.get("attendees"):
                m["attendees"] = sorted({l["speaker"] for l in m.get("transcript") or []})
        self.base = base
        self.raid = sources.load_raid(d / "raid_log.csv")
        ics = d / "calendar.ics"
        self.calendar = sources.parse_ics(ics.read_text(encoding="utf-8")) if ics.is_file() else []
        if not self.demo and self.s.calendar_url:
            try:
                self.calendar = sources.parse_ics(sources.fetch_ics(self.s.calendar_url))
            except Exception as exc:
                self.warnings.append(f"Calendar not read: {type(exc).__name__}")
        for m in self.meetings():
            self.guard.scan(f"meeting \"{m['title']}\"", " ".join(l["text"] for l in m.get("transcript") or []))

    def _save_store(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        pending = self.store_path.with_suffix(".tmp")
        pending.write_bytes(json.dumps(self.store, indent=1, ensure_ascii=False).encode("utf-8"))
        pending.chmod(0o600)
        pending.replace(self.store_path)

    def meetings(self) -> List[dict]:
        out = []
        for m in self.base + list(self.store["meetings"].values()):
            m = dict(m)
            if m["id"] in self.store["notes"]:
                m["notes"] = self.store["notes"][m["id"]]
            out.append(m)
        return sorted(out, key=lambda m: (m.get("date", ""), m.get("time", "")), reverse=True)

    def meeting(self, mid: str) -> dict:
        m = next((x for x in self.meetings() if x["id"] == mid), None)
        if m is None:
            raise KeyError("no such meeting")
        return m

    def team(self) -> List[str]:
        return [t.lower() for t in self.s.team + [self.s.user_name]]

    def side_of(self, name: str) -> str:
        n = (name or "").strip().lower()
        if not n:
            return "them"
        return "us" if n in self.team() or any(t.split(" ")[0] == n.split(" ")[0] for t in self.team() if t) else "them"

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and self.saved else "off"

    def today(self) -> date:
        return self.s.now.date() if self.s.now else date.today()

    def status(self) -> dict:
        return {"demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.user_name, "company": self.s.company, "today": self.today().isoformat(),
                "warnings": self.warnings, "model": self.s.model, "upcoming": [e for e in self.calendar if e["when"][:10] >= self.today().isoformat()][:8],
                "raid_items": len(self.raid), "injection_flags": len(self.guard.injection_flags), "jira_project": self.s.jira_project}

    def listing(self) -> List[dict]:
        out = []
        for m in self.meetings():
            e = self.store["enhanced"].get(m["id"])
            out.append({"id": m["id"], "title": m["title"], "date": m.get("date", ""), "time": m.get("time", ""), "account": m.get("account", ""),
                        "attendees": m.get("attendees", []), "lines": len(m.get("transcript") or []), "has_notes": bool(m.get("notes", "").strip()),
                        "enhanced": bool(e), "stale": bool(e) and e.get("hash") != _hash(m), "source": m.get("source", ""),
                        "actions": len((e or {}).get("data", {}).get("actions", [])) if e else 0})
        return out

    def detail(self, mid: str) -> dict:
        m = self.meeting(mid)
        e = self.store["enhanced"].get(mid)
        out = dict(m, date_label=fmt_day(parse_day(m.get("date"))), sides={a: self.side_of(a) for a in m.get("attendees", [])})
        if e:
            out["enhanced"] = e["data"]
            out["enhanced_by"] = e["by"]
            out["stale"] = e.get("hash") != _hash(m)
            out["jira"] = e.get("jira", [])
        return out

    # ------------------------------------------------------------------ edits

    def set_notes(self, mid: str, notes: str) -> dict:
        self.meeting(mid)
        with self.lock:
            self.store["notes"][mid] = str(notes)[:50000]
            self._save_store()
        return {"ok": True}

    def create(self, body: dict) -> dict:
        title = str(body.get("title") or "").strip()[:160] or "Untitled meeting"
        lines = sources.parse_transcript(str(body.get("transcript") or ""))
        if body.get("docx_b64"):
            import base64
            try:
                lines = sources.parse_transcript(sources.docx_text(base64.b64decode(str(body["docx_b64"]), validate=True)))
            except Exception:
                raise ValueError("Choose a valid Word (.docx) transcript.") from None
        meeting_date = str(body.get("date") or self.today().isoformat())
        if not parse_day(meeting_date) or len(meeting_date) != 10:
            raise ValueError("Meeting date must be a valid YYYY-MM-DD date.")
        atts = body.get("attendees")
        attendees = [str(a).strip() for a in (atts if isinstance(atts, list) else str(atts or "").split(",")) if str(a).strip()]
        with self.lock:
            n = len(self.store["meetings"]) + 1
            mid = f"new-{n}-" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30]
            m = {"id": mid, "title": title, "date": meeting_date, "time": str(body.get("time") or "")[:5],
                 "account": str(body.get("account") or "")[:80], "attendees": attendees or sorted({l["speaker"] for l in lines}),
                 "template": body.get("template") if body.get("template") in en.TEMPLATES else "client", "notes": str(body.get("notes") or ""),
                 "transcript": lines, "source": "added here"}
            self.store["meetings"][mid] = m
            self._save_store()
        return self.detail(mid)

    def add_lines(self, mid: str, lines: List[dict]) -> dict:
        """Live transcription from the browser appends lines to a meeting you created here."""
        with self.lock:
            m = self.store["meetings"].get(mid)
            if m is None:
                raise ValueError("Live transcription works on meetings you created in Minutes.")
            for l in lines[:200]:
                text = " ".join(str(l.get("text", "")).split())[:2000]
                if text:
                    m["transcript"].append({"n": len(m["transcript"]), "speaker": str(l.get("speaker") or "Speaker")[:60], "text": text,
                                            "t": float(l.get("t") or 0)})
            for a in {l["speaker"] for l in m["transcript"]}:
                if a not in m["attendees"]:
                    m["attendees"].append(a)
            self._save_store()
        return {"ok": True, "lines": len(m["transcript"])}

    def set_accepted(self, mid: str, uid: str, accepted: bool) -> dict:
        with self.lock:
            e = self.store["enhanced"].get(mid)
            if not e:
                raise ValueError("Enhance the meeting first.")
            for kind in ("actions", "raid", "decisions"):
                for item in e["data"].get(kind, []):
                    if item.get("uid") == uid:
                        item["accepted"] = bool(accepted)
            for t in e.get("jira", []):
                if t["key"] == uid:
                    t["accepted"] = bool(accepted)
            self._save_store()
        return {"ok": True}

    # ------------------------------------------------------------------ enhance

    def enhance(self, mid: str) -> dict:
        m = self.meeting(mid)
        if not (m.get("transcript") or m.get("notes", "").strip()):
            raise ValueError("Add notes or a transcript first.")
        data, by = None, "rules"
        self.guard.scan(f"meeting \"{m['title']}\"", m.get("notes", "") + "\n" + " ".join(l["text"] for l in m.get("transcript") or []))
        if self.engine is not None and self.engine.cost < self.s.max_cost_usd:
            try:
                data = ai.enhance_live(self.engine, m, self.raid, self.guard)
                by = "claude" if data else "rules"
            except Exception as exc:
                self.warnings.append(f"Claude's enhance failed ({type(exc).__name__}); used the rules.")
        if data is None and self.demo and self.engine is None:
            saved = (self.saved.get("enhanced") or {}).get(mid)
            if saved and saved.get("hash") == _hash(m) and not ai.enhance_problems(saved["data"], m, self.raid):
                data, by = json.loads(json.dumps(saved["data"])), "saved"
        if data is None:
            data, by = en.enhance_rules(m, self.raid, self.side_of), "rules"
        data = en.ensure_ids(data)
        jira = en.jira_tickets(m, data, self.s.jira_project, self.side_of)
        with self.lock:
            self.store["enhanced"][mid] = {"data": data, "by": by, "hash": _hash(m), "jira": jira}
            self._save_store()
        self._write_latest(m, data, by, jira)
        return self.detail(mid)

    def _write_latest(self, m: dict, data: dict, by: str, jira: List[dict]) -> None:
        latest = {"tool": "minutes", "generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(),
                  "meeting": {"id": m["id"], "title": m["title"], "date": m.get("date"), "attendees": m.get("attendees", []), "account": m.get("account", "")},
                  "enhanced_by": by, "notes_markdown": self.markdown(m["id"], data),
                  "decisions": data.get("decisions", []), "actions": data.get("actions", []), "raid_updates": data.get("raid", []),
                  "jira_drafts": jira, "follow_up": data.get("follow_up", {}),
                  "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                  "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, indent=2, ensure_ascii=False).encode("utf-8"))

    # ------------------------------------------------------------------ exports (files for you to import; nothing is sent)

    def markdown(self, mid: str, data: Optional[dict] = None) -> str:
        m = self.meeting(mid)
        data = data or (self.store["enhanced"].get(mid) or {}).get("data") or {}
        out = [f"# {m['title']}", "", f"{fmt_day(parse_day(m.get('date')))}. Attendees: {', '.join(m.get('attendees', []))}.", ""]
        for s in data.get("sections", []):
            out += [f"## {s['heading']}", ""] + [f"- {b['text']}" for b in s["bullets"]] + [""]
        if data.get("decisions"):
            out += ["## Decisions", ""] + [f"- {d['text']}" for d in data["decisions"] if d.get("accepted", True)] + [""]
        if data.get("actions"):
            out += ["## Actions", ""] + [f"- [ ] {a['owner']}: {a['what']}" + (f" (due {a['due']})" if a.get("due") else "")
                                         for a in data["actions"] if a.get("accepted", True)] + [""]
        return "\n".join(out)

    def export(self, mid: str, kind: str) -> dict:
        m = self.meeting(mid)
        e = self.store["enhanced"].get(mid)
        if not e:
            raise ValueError("Enhance the meeting first.")
        stem = re.sub(r"[^a-z0-9]+", "-", m["title"].lower()).strip("-")[:40] + "-" + m.get("date", "")
        tickets = [t for t in e.get("jira", []) if t.get("accepted", True)]
        if kind == "jira.json":
            payload = {"issueUpdates": [{"fields": {"project": {"key": t["project"]}, "issuetype": {"name": t["issue_type"]}, "summary": t["summary"],
                                                    "description": t["description"] + (f"\n\nSuggested assignee: {t['assignee']}" if t["assignee"] else ""),
                                                    "labels": t["labels"], **({"duedate": t["due"]} if t["due"] else {})}} for t in tickets]}
            return {"filename": f"{stem}-jira.json", "type": "application/json", "content": json.dumps(payload, indent=2, ensure_ascii=False)}
        if kind == "jira.csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(["Summary", "Issue Type", "Description", "Assignee", "Due Date", "Labels", "Labels"])
            for t in tickets:
                w.writerow([t["summary"], t["issue_type"], t["description"], t["assignee"], t["due"], t["labels"][0], t["labels"][1]])
            return {"filename": f"{stem}-jira.csv", "type": "text/csv", "content": buf.getvalue()}
        if kind == "raid.csv":
            rows = en.apply_raid(self.raid, e["data"].get("raid", []), m)
            return {"filename": f"raid-log-{m.get('date', '')}.csv", "type": "text/csv", "content": sources.raid_csv(rows)}
        if kind == "notes.md":
            return {"filename": f"{stem}.md", "type": "text/markdown", "content": self.markdown(mid)}
        raise ValueError("kind must be jira.json, jira.csv, raid.csv or notes.md")

    def import_calendar(self, text: str) -> dict:
        events = sources.parse_ics(text)
        if not events:
            raise ValueError("No events found. Export your calendar as .ics, or paste its secret iCal address into settings.ini.")
        self.calendar = events
        return {"ok": True, "events": len(events)}

    # ------------------------------------------------------------------ ask

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:500]
        if not question:
            raise ValueError("question is empty")
        ms = self.meetings()
        if self.engine is not None and self.engine.cost < self.s.max_cost_usd:
            try:
                raw = ai.ask_live(self.engine, ms, question, self.guard)
                if raw:
                    return {**raw, "mode": "claude"}
            except Exception as exc:
                self.warnings.append(f"Claude's answer failed ({type(exc).__name__}); showing search results.")
        if self.demo:
            ql = norm(question)
            for item in self.saved.get("ask") or []:
                if all(k in ql for k in item["keywords"]) and not ai.ask_problems(item["answer"], ms):
                    return {**item["answer"], "mode": "saved"}
        return ai.ask_offline(ms, question)

    def run_headless(self, meeting_id: str = "", transcript: str = "", notes: str = "", title: str = "") -> dict:
        """For MCP and --check: enhance one meeting (by id, or a new one from text) and return the result."""
        if transcript.strip() or notes.strip():
            mid = self.create({"title": title or "Meeting", "transcript": transcript, "notes": notes})["id"]
        else:
            ids = [m["id"] for m in self.meetings()]
            mid = meeting_id or (ids[0] if ids else "")
            if not mid:
                raise ValueError("No meetings yet: give a transcript.")
        return self.enhance(mid)
