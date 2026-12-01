"""Sentinel Live: the call co-pilot behind the web page, the MCP server and the evals.

One LiveApp holds the account packs and the call sessions. A session is opened only after the user confirms
everyone on the call was told AI notes are on (disclosed by design). Each line of transcript goes through the
matcher (context cards, deterministic), then Claude rewrites the suggested next line when a key is set (or the
saved demo answer is used). Ending the call writes the wrap-up to output/sessions/ and output/latest.json.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from . import ai
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, MODEL_PRICES, MY_DATA, SIBLING_SENTINEL, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .context import Account, Matcher, account_from_dict, fmt_day, load_accounts, slug, tickets_from_csv


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class Session:
    def __init__(self, sid: str, acc: Account, title: str, attendees: List[str], on: date, matcher: Matcher, disclosure: str):
        self.id = sid
        self.acc = acc
        self.title = title
        self.attendees = attendees
        self.on = on
        self.matcher = matcher
        self.disclosure = disclosure
        self.lines: List[dict] = []
        self.cards: List[dict] = []
        self.signals: List[dict] = []
        self.suggestions: List[dict] = []
        self.started = time.time()
        self.ended: Optional[float] = None
        self.wrap: Optional[dict] = None
        self.wrap_by: str = ""
        self.script_match = True  # demo only: still identical to the scripted call, so saved answers apply

    def state(self, since: int = 0) -> dict:
        return {"id": self.id, "account": self.acc.id, "account_name": self.acc.name, "title": self.title, "attendees": self.attendees,
                "date": self.on.isoformat(), "date_label": fmt_day(self.on), "ai_notes_on": self.ended is None,
                "disclosure": self.disclosure, "lines": self.lines[since:], "cards": [c for c in self.cards if c["line"] >= since],
                "suggestions": [s for s in self.suggestions if s["line"] >= since], "line_count": len(self.lines),
                "ended": self.ended is not None, "wrap": self.wrap, "wrap_by": self.wrap_by}


class LiveApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False,
                 env: Optional[dict] = None, out_dir: Optional[Path] = None, client=None):
        self.demo = demo
        self.env = env or {}
        self.no_ai = no_ai
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.warnings: List[str] = []
        self.guard = GuardLog()
        self.lock = threading.RLock()
        self.sessions: Dict[str, Session] = {}
        self.current: Optional[str] = None
        self._counter = 0
        self.saved = self._load_json(DEMO_DIR / "saved_claude.json") if demo else {}
        self.script = self._load_json(DEMO_DIR / "kestrel_call.json") if demo else {}
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception as exc:  # never stop the app over Claude
                self.warnings.append(f"Claude is off: {exc}")
        self.accounts: List[Account] = []
        self.reload()

    # ------------------------------------------------------------------ data

    @staticmethod
    def _load_json(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def reload(self) -> None:
        notes: List[str] = []
        accs = load_accounts(self.s.accounts_dir, notes)
        if not self.demo and self.s.accounts_dir != MY_DATA / "accounts":
            accs += load_accounts(MY_DATA / "accounts", notes)
        if not self.demo:
            self._merge_sentinel(accs)
        self.accounts = accs
        self.warnings = [w for w in self.warnings if w.startswith("Claude")] + notes
        for a in accs:
            for i in a.items:
                self.guard.scan(f"{a.name} record {i.id}", f"{i.title} {i.detail} {i.quote}")

    def _merge_sentinel(self, accs: List[Account]) -> None:
        """If Sentinel (tool 1) sits next to this folder and has run, its open next steps become notes on each account."""
        if not SIBLING_SENTINEL.is_file():
            return
        try:
            data = json.loads(SIBLING_SENTINEL.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for a in accs:
            for n, act in enumerate([x for x in data.get("top_actions", []) if x.get("client") == a.name][:4], 1):
                a.items.append(account_from_dict({"name": a.name, "items": [{"id": f"SN-{n}", "kind": "note", "title": act.get("title", ""),
                                                                             "detail": act.get("why", ""), "source": "Sentinel"}]}).items[0])

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and self.saved else "off"

    def today(self) -> date:
        return self.s.now.date() if self.s.now else date.today()

    def account(self, key: str) -> Optional[Account]:
        k = (key or "").strip().lower()
        return next((a for a in self.accounts if a.id == k), None) or next((a for a in self.accounts if k and k in a.name.lower()), None)

    def status(self) -> dict:
        on = self.today()
        upcoming = []
        for a in self.accounts:
            for c in a.calls:
                upcoming.append({**c, "account": a.id, "account_name": a.name})
        upcoming.sort(key=lambda c: c.get("when", ""))
        return {"demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.user_name, "company": self.s.company, "today": on.isoformat(),
                "today_label": fmt_day(on), "disclosure": self.s.disclosure, "warnings": self.warnings, "model": self.s.model,
                "accounts": [{"id": a.id, "name": a.name, "lead": a.lead, "summary": a.summary, "metrics": a.metrics(on),
                              "people": len(a.people), "items": len(a.items)} for a in self.accounts],
                "upcoming": upcoming, "current": self.current, "has_script": bool(self.script),
                "sessions": [{"id": s.id, "title": s.title, "account_name": s.acc.name, "lines": len(s.lines), "ended": s.ended is not None}
                             for s in self.sessions.values()],
                "jira": bool(self.s.jira_site and self.s.jira_projects), "injection_flags": len(self.guard.injection_flags)}

    def import_account(self, payload: dict) -> dict:
        """Save an account pack (JSON) or a ticket CSV for an account into my_data/accounts/. Nothing else is written."""
        if "csv" in payload:
            name = str(payload.get("account") or "").strip()
            acc = self.account(name)
            if acc is None and not name:
                raise ValueError("Say which account these tickets belong to.")
            items = tickets_from_csv(str(payload["csv"]))
            if not items:
                raise ValueError("No tickets found. The CSV needs an Issue key (or id) and a Summary (or title) column.")
            data = acc.to_dict(self.today()) if acc else {"name": name}
            data.pop("metrics", None)
            data["sow"] = {"in_scope": data.pop("sow_in", []), "out_of_scope": data.pop("sow_out", [])}
            keep = [i for i in data.get("items", []) if i.get("kind") != "ticket" or i["id"] not in {x["id"] for x in items}]
            data["items"] = keep + items
        else:
            data = payload.get("account") if isinstance(payload.get("account"), dict) else payload
        acc = account_from_dict(data)
        acc.metrics(self.today())  # validate before saving a pack
        # The demo keeps imports in its output folder, so trying it never writes into your own data folder.
        folder = self.out_dir / "imported_accounts" if self.demo else MY_DATA / "accounts"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{slug(acc.name)}.json").write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        with self.lock:
            self.accounts = [a for a in self.accounts if a.id != acc.id] + [acc]
        return {"ok": True, "account": acc.id, "items": len(acc.items)}

    def jira_refresh(self) -> dict:
        from .connectors import jira

        key = self.env.get("JIRA_API_TOKEN", "")
        if not (self.s.jira_site and self.s.jira_email and key and self.s.jira_projects):
            return {"ok": False, "detail": "Add [jira] site, email and projects to settings.ini and JIRA_API_TOKEN to .env."}
        added = 0
        for mapping in self.s.jira_projects:
            proj, _, acc_name = mapping.partition("=")
            acc = self.account(acc_name or proj)
            if acc is None:
                continue
            items = jira.fetch(self.s.jira_site, self.s.jira_email, key, proj.strip())
            ids = {i.id for i in items}
            acc.items = [i for i in acc.items if i.id not in ids] + items
            added += len(items)
        return {"ok": True, "detail": f"Read {added} open issue(s) from Jira (read-only)."}

    # ------------------------------------------------------------------ calls

    def start(self, account_id: str, title: str = "", attendees: Optional[List[str]] = None, disclosed: bool = False) -> dict:
        if not disclosed:
            raise ValueError("Tell everyone on the call that AI notes are on, then tick the box. Sentinel Live never runs hidden.")
        acc = self.account(account_id)
        if acc is None:
            raise ValueError(f"No account '{account_id}'. Known: {', '.join(a.name for a in self.accounts) or 'none yet'}")
        on = self.today()
        call = next((c for c in acc.calls), {})
        people = list(dict.fromkeys(attendees or call.get("attendees") or [self.s.user_name] + acc.person_names()[:3]))
        with self.lock:
            if self.current and self.current in self.sessions and self.sessions[self.current].ended is None:
                self.end(self.current)
            self._counter += 1
            sid = f"S{self._counter}"
            sess = Session(sid, acc, title or call.get("title") or f"Call with {acc.name}", [str(p) for p in people], on,
                           Matcher(acc, on, self.s.team + [self.s.user_name]), self.s.disclosure)
            sess.script_match = bool(self.script) and self.script.get("account") == acc.id
            self.sessions[sid] = sess
            self.current = sid
        return sess.state()

    def session(self, sid: str) -> Session:
        s = self.sessions.get(sid or self.current or "")
        if s is None:
            raise KeyError("no such call")
        return s

    def add_line(self, sid: str, speaker: str, text: str, t: Optional[float] = None) -> dict:
        text = " ".join(str(text or "").split())[:2000]
        speaker = " ".join(str(speaker or "").split())[:80] or "Them"
        if not text:
            raise ValueError("text is empty")
        with self.lock:
            sess = self.session(sid)
            if sess.ended is not None:
                raise ValueError("this call has ended")
            n = len(sess.lines)
            line = {"n": n, "speaker": speaker, "text": text, "side": sess.matcher.side_of(speaker),
                    "t": float(t) if isinstance(t, (int, float)) else round(time.time() - sess.started, 1)}
            if line["side"] == "us" and re.search(r"\bAI notes\b|\bnote ?taker\b|\brecording\b", text, re.I):
                line["disclosure"] = True
            flags = self.guard.scan(f"call line L{n} ({speaker})", text)
            if flags:
                line["flag"] = "This line contains text aimed at an AI. It is treated as speech only."
            sess.lines.append(line)
            if sess.script_match:
                ref = (self.script.get("lines") or [])
                sess.script_match = n < len(ref) and ref[n]["speaker"] == speaker and ref[n]["text"] == text
            cards, signals = sess.matcher.match(n, speaker, text)
            card_dicts = [c.to_dict() for c in cards]
            sess.cards.extend(card_dicts)
            sess.signals.extend(signals)
            suggestion = self._suggest(sess, line, card_dicts)
            if suggestion:
                sess.suggestions.append(suggestion)
            return {"line": line, "cards": card_dicts, "suggestion": suggestion, "signals": [s["type"] for s in signals]}

    def _suggest(self, sess: Session, line: dict, cards: List[dict]) -> Optional[dict]:
        if line["side"] != "them":
            return None
        base = next((c["say"] for c in cards if c.get("say")), "")
        if self.engine is not None and self.engine.cost < self.s.max_cost_usd:
            try:
                raw = ai.suggest_live(self.engine, sess.acc, sess.on, sess.lines, cards, self.guard)
            except Exception as exc:
                raw = None
                self._warn(f"Claude's next line failed ({type(exc).__name__}); showing the rule-based line.")
            if raw:
                return {"line": line["n"], "text": raw["next_line"], "why": raw.get("why", ""), "refs": raw.get("card_refs", []), "by": "claude"}
        if sess.script_match and self.saved:
            hit = (self.saved.get("suggestions") or {}).get(str(line["n"]))
            if hit and not ai.suggestion_problems(hit, sess.acc, sess.lines):
                return {"line": line["n"], "text": hit["next_line"], "why": hit.get("why", ""), "refs": hit.get("card_refs", []), "by": "saved"}
        if base:
            return {"line": line["n"], "text": base, "why": "from the matched record", "refs": [c["ref"] for c in cards if c.get("ref")], "by": "rules"}
        return None

    def _warn(self, text: str) -> None:
        if text not in self.warnings:
            self.warnings.append(text)

    def end(self, sid: str) -> dict:
        with self.lock:
            sess = self.session(sid)
            if sess.ended is None:
                sess.ended = time.time()
            if sess.wrap is None:
                sess.wrap, sess.wrap_by = self._wrap(sess)
                self._write(sess)
            if self.current == sess.id:
                self.current = None
            return sess.state()

    def _wrap(self, sess: Session):
        if not sess.lines:
            return {"summary": "The call ended before anything was said.", "decisions": [], "actions": [], "risks": [], "scope_requests": [],
                    "follow_up_email": {"to": "", "subject": "", "body": ""}}, "rules"
        lead = sess.acc.lead or self.s.user_name
        if self.engine is not None and self.engine.cost < self.s.max_cost_usd:
            try:
                raw = ai.wrap_live(self.engine, sess.acc, sess.on, sess.lines, sess.attendees, lead, self.guard)
                if raw:
                    return raw, "claude"
            except Exception as exc:
                self._warn(f"Claude's wrap-up failed ({type(exc).__name__}); showing the rule-based wrap-up.")
        script_lines = self.script.get("lines") or []
        if sess.script_match and self.saved.get("wrapup") and len(sess.lines) == len(script_lines):
            raw = self.saved["wrapup"]
            if not ai.wrap_problems(raw, sess.acc, sess.lines, sess.attendees, lead):
                return raw, "saved"
        return ai.wrap_offline(sess.acc, sess.on, sess.lines, sess.signals, sess.cards, sess.attendees, lead, sess.matcher.side_of), "rules"

    def ask(self, question: str, sid: str = "", account: str = "") -> dict:
        question = (question or "").strip()[:500]
        if not question:
            raise ValueError("question is empty")
        sess = self.sessions.get(sid or self.current or "")
        if sess is None and not account and self.sessions:
            sess = list(self.sessions.values())[-1]  # after hanging up, questions are about the call that just ended
        acc = sess.acc if sess else self.account(account)
        if acc is None:
            raise ValueError("Pick an account or start a call first.")
        lines = sess.lines if sess else []
        if self.engine is not None and self.engine.cost < self.s.max_cost_usd:
            try:
                raw = ai.ask_live(self.engine, acc, sess.on if sess else self.today(), lines, question, self.guard)
                if raw:
                    return {**raw, "mode": "claude"}
            except Exception as exc:
                self._warn(f"Claude's answer failed ({type(exc).__name__}); showing search results.")
        if self.demo:
            ql = question.lower()
            for item in self.saved.get("ask") or []:
                if all(k in ql for k in item["keywords"]) and not ai.ask_problems(item["answer"], acc, lines):
                    return {**item["answer"], "mode": "saved"}
        return ai.ask_offline(acc, lines, question)

    # ------------------------------------------------------------------ output

    def _write(self, sess: Session) -> None:
        folder = self.out_dir / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = f"{sess.on.isoformat()}-{slug(sess.acc.name)}-{sess.id.lower()}-{secrets.token_hex(8)}"
        record = {"tool": "sentinel-live", "id": sess.id, "account": sess.acc.name, "title": sess.title, "date": sess.on.isoformat(),
                  "attendees": sess.attendees, "disclosed": True, "disclosure": sess.disclosure, "lines": sess.lines,
                  "cards_shown": len(sess.cards), "wrap": sess.wrap, "wrap_by": sess.wrap_by}
        (folder / f"{stamp}.json").write_bytes(json.dumps(record, indent=2, ensure_ascii=False).encode("utf-8"))
        (folder / f"{stamp}.md").write_bytes(self.markdown(sess).encode("utf-8"))
        latest = {"tool": "sentinel-live", "generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(),
                  "call": {"id": sess.id, "account": sess.acc.name, "title": sess.title, "date": sess.on.isoformat(), "attendees": sess.attendees,
                           "lines": len(sess.lines), "cards_shown": len(sess.cards), "transcript_file": f"sessions/{stamp}.json"},
                  "summary": sess.wrap.get("summary", ""), "decisions": sess.wrap.get("decisions", []), "actions": sess.wrap.get("actions", []),
                  "risks": sess.wrap.get("risks", []), "scope_requests": sess.wrap.get("scope_requests", []),
                  "follow_up_email": sess.wrap.get("follow_up_email", {}), "wrap_by": sess.wrap_by,
                  "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                  "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, indent=2, ensure_ascii=False).encode("utf-8"))

    def markdown(self, sess: Session) -> str:
        w = sess.wrap or {}
        out = [f"# {sess.title}", "", f"{sess.acc.name}, {fmt_day(sess.on)}. Attendees: {', '.join(sess.attendees)}.",
               "AI notes were on and disclosed to everyone at the start of the call.", "", "## Summary", "", w.get("summary", ""), ""]
        if w.get("decisions"):
            out += ["## Decisions", ""] + [f"- {d['text']}" for d in w["decisions"]] + [""]
        if w.get("actions"):
            out += ["## Actions", "", "| Owner | Action | Due |", "|---|---|---|"]
            out += [f"| {a['owner']} | {a['what']} | {a['due'] or '-'} |" for a in w["actions"]] + [""]
        if w.get("risks"):
            out += ["## Risks raised", ""] + [f"- {r['text']}" + (f" ({r['ref']})" if r.get("ref") else "") for r in w["risks"]] + [""]
        if w.get("scope_requests"):
            out += ["## Scope requests", ""] + [f"- {s['text']}" for s in w["scope_requests"]] + [""]
        e = w.get("follow_up_email") or {}
        if e.get("body"):
            out += ["## Follow-up email (draft, not sent)", "", f"To: {e.get('to', '')}", f"Subject: {e.get('subject', '')}", "", e["body"], ""]
        out += ["## Transcript", ""] + [f"- **{l['speaker']}:** {l['text']}" for l in sess.lines]
        return "\n".join(out) + "\n"

    def replay(self, account: str = "", transcript: str = "") -> dict:
        """Headless: run a whole call (the demo script, or 'Name: text' lines) and return the wrap-up. Used by MCP and --check."""
        if transcript.strip():
            lines = []
            for raw in transcript.splitlines():
                who, sep, text = raw.partition(":")
                if sep and text.strip() and len(who) < 60:
                    lines.append((who.strip(), text.strip()))
            if not lines:
                raise ValueError("Write the transcript as one 'Name: what they said' line per turn.")
            acc_id = account
        else:
            if not self.script:
                raise ValueError("Give a transcript (the scripted call is only in demo mode).")
            lines = [(l["speaker"], l["text"]) for l in self.script["lines"]]
            acc_id = account or self.script["account"]
        st = self.start(acc_id, disclosed=True)
        for n, (who, text) in enumerate(lines):
            self.add_line(st["id"], who, text, t=float(n * 8))
        return self.end(st["id"])
