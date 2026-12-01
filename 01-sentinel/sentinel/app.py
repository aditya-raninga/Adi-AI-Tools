"""The Sentinel engine shared by the web app, the headless reports and the MCP server.

refresh() reads every connected system (read-only), scans third-party text for prompt injection,
computes client health, runs the detectors and the ranking, then lets Claude (when on) refine tone,
reorder and reword the top actions. Everything the browser sees is built from the result.
"""
from __future__ import annotations

import json
import os
import threading
import traceback
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import agent, detect, first_run, rank
from .claude_engine import Engine, GuardLog
from .config import (DEMO_DIR, FIXTURES, MODEL_PRICES, PLUGIN_DIR, TOOL_DIR, Settings, demo_settings, load_settings, output_dir,
                     update_ini)
from .connectors import BY_ID, BUILTIN, files as files_conn, gmail as gmail_conn, plugins
from .connectors.common import mark_replies
from .env import ensure_private_dir, load_env, save_secrets, write_private_bytes
from .models import Dataset, Deal, Message, Task, iso
from .state import ActionState

SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
KEY = "ANTHROPIC_API_KEY"


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class Sentinel:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, batch: bool = False,
                 env: Optional[Dict[str, str]] = None, claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.settings_path = Path(settings_path) if settings_path else TOOL_DIR / "settings.ini"
        self.no_ai = no_ai
        self.batch = batch
        self.claude_client = claude_client
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = dict(env) if env is not None else load_env([TOOL_DIR, TOOL_DIR.parent])
        if os.environ.get(first_run.TEST_NO_KEY_ENV):  # evals: behave as if no key were saved
            self.env.pop(KEY, None)
        self.s: Settings = demo_settings() if demo else load_settings(self.settings_path)
        self.state = ActionState(self.out_dir / ("state-demo.json" if demo else "state.json"))
        self._lock = threading.Lock()
        self.refreshing = False
        self.progress = ""
        self.last_refresh: Optional[datetime] = None
        self.conn: Dict[str, dict] = {}
        self.plugin_status: List[dict] = []
        self.warnings: List[str] = []
        self.ds = Dataset(clients=list(self.s.clients))
        self.health: Dict[str, detect.Health] = {}
        self.ranked: List[rank.Ranked] = []
        self.actions: List[dict] = []
        self.summary = ""
        self.ai_note = ""
        self.trace: List[dict] = []
        self.usage: Optional[dict] = None
        self.injection_flags: List[Tuple[str, str]] = []
        self.engine: Optional[Engine] = None
        self.ready = False

    # ------------------------------------------------------------------------------------------- clock and mode

    def now(self) -> datetime:
        return self.s.now or datetime.now(timezone.utc)

    def local(self, dt: datetime) -> datetime:
        return dt if self.demo else dt.astimezone()

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.claude_client is not None:
            return "live"
        if self.env.get(KEY) and anthropic_installed():
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache",
                                 client=self.claude_client)
        return self.engine

    def _saved(self) -> dict:
        try:
            return json.loads(SAVED_CLAUDE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------------------------------------- connectors

    def connected_ids(self) -> List[str]:
        return [m.ID for m in BUILTIN if self.s.enabled(m.ID)]

    def cfg(self, cid: str) -> Dict[str, str]:
        mod = BY_ID[cid]
        out = dict(self.s.connectors.get(cid) or {})
        for f in mod.FIELDS:
            if f["secret"]:
                out[f["name"]] = self.env.get(f["name"], "")
        out.update({"_tool_dir": str(TOOL_DIR), "_callback_port": str(self.s.salesforce_callback_port),
                    "_email_domains": ",".join(self.s.email_domains), "_user_email": self.s.user_email})
        return out

    def _read(self, since: datetime, notes: List[str]) -> Dataset:
        ds = Dataset(clients=list(self.s.clients))
        if self.s.enabled("files") and not self.demo:
            known = {c.name.lower() for c in ds.clients}
            ds.clients += [c for c in files_conn.load_clients(files_conn.folder(self.cfg("files"))) if c.name.lower() not in known]
        for mod in BUILTIN:
            cid = mod.ID
            if not self.s.enabled(cid):
                self.conn[cid] = {"status": "not_connected", "detail": "", "last_sync": None, "counts": _counts([])}
                continue
            self.progress = f"Reading {mod.NAME}..."
            try:
                if self.demo:
                    records = self._fixture(cid, ds, since)
                else:
                    missing = mod.needs()
                    if missing:
                        raise RuntimeError(missing)
                    records = list(mod.fetch(self.cfg(cid), ds.clients, since))
                _add(ds, records)
                c = _counts(records)
                detail = ("Recorded demo data. " if self.demo else "") + f"{c['messages']} messages, {c['tasks']} tasks, {c['deals']} deals."
                self.conn[cid] = {"status": "connected", "detail": detail, "last_sync": iso(self.now(), self.demo), "counts": c}
            except Exception as exc:  # one system failing never stops the others
                msg = str(exc).replace(str(TOOL_DIR), "the tool folder")[:300]
                self.conn[cid] = {"status": "error", "detail": f"{type(exc).__name__}: {msg}",
                                  "last_sync": (self.conn.get(cid) or {}).get("last_sync"), "counts": _counts([])}
                notes.append(f"{mod.NAME} could not be read: {msg}")
        self.plugin_status = []
        for pid, path in plugins.discover(PLUGIN_DIR):
            if self.demo:
                self.plugin_status.append({"id": pid, "name": pid, "status": "not_connected", "detail": "Plugins are not run in the demo."})
                continue
            self.progress = f"Running plugin {pid}..."
            name, records, detail = plugins.run(pid, path, self.s.plugins.get(pid, {}), ds.clients, since)
            _add(ds, records)
            ok = not detail.startswith(("Could not", "fetch() failed"))
            self.plugin_status.append({"id": pid, "name": name, "status": "connected" if ok else "error", "detail": detail})
            if not ok:
                notes.append(f"Plugin {pid}: {detail}")
        return ds

    def _fixture(self, cid: str, ds: Dataset, since: datetime) -> list:
        mod = BY_ID[cid]
        if cid == "gmail":
            return gmail_conn.from_fixture(FIXTURES / "gmail.mbox", ds.clients, since, self.s.email_domains, self.s.user_email)
        if cid == "files":
            return files_conn.from_fixture(FIXTURES / "inbox", ds.clients, since, self.cfg("files"))
        return list(mod.from_fixture(FIXTURES / f"{cid}.json", ds.clients, since))

    # ------------------------------------------------------------------------------------------- refresh

    def refresh_async(self) -> bool:
        if self.refreshing:
            return False
        self.refreshing = True
        threading.Thread(target=self.refresh, kwargs={"already_flagged": True}, daemon=True).start()
        return True

    def refresh(self, already_flagged: bool = False) -> None:
        if not already_flagged:
            self.refreshing = True
        try:
            with self._lock:
                self._refresh()
        except Exception:
            self.warnings = [f"The refresh failed: {traceback.format_exc(limit=1).strip().splitlines()[-1]}"]
        finally:
            self.refreshing = False
            self.progress = ""

    def _refresh(self) -> None:
        now = self.now()
        notes: List[str] = []
        if not self.demo:
            self.s = load_settings(self.settings_path)
        since = now - timedelta(days=int(self.s.t("history_days")))
        ds = self._read(since, notes)
        mark_replies(ds.messages)

        self.progress = "Checking for instructions hidden in the data..."
        guard = GuardLog()
        for m in ds.messages:
            guard.scan(f"{m.source} {m.channel or m.subject or ''} from {m.sender} on {m.when:%b %d}".replace("  ", " "), f"{m.subject} {m.text}")
        for t in ds.tasks:
            guard.scan(f"{t.source} {t.key or t.title}", f"{t.title} {t.text}")
        for d in ds.deals:
            guard.scan(f"{d.source} deal {d.name}", f"{d.name} {d.notes}")
        for where, phrase in guard.injection_flags:
            notes.append(f'Possible prompt-injection text in {where}: "{phrase}". It was treated as data, not as an instruction.')

        detect.build_evidence(ds)
        self.progress = "Scoring client health..."
        health = detect.compute_health(ds, self.s, now)
        mode = self.ai_mode()
        ai_bits: List[str] = []
        self.engine = None
        ctx = agent.Context(ds, health, [], now, self.s.user_name)

        # Sentiment reads (Claude refines tone; deterministic health stands without it).
        jobs = agent.sentiment_jobs(ctx)
        if mode == "off" and self.env.get(KEY) and not self.no_ai and not anthropic_installed():
            notes.append("An API key is saved, but the Claude add-on is not installed. Run: python3 -m pip install -r requirements.txt")
        if mode == "live" and self.claude_client is None:
            estimate = self._estimate(jobs, ds)
            if estimate > self.s.max_cost_usd:
                mode = "off"
                ai_bits.append(f"Claude was skipped this time: the estimated cost (${estimate:.2f}) is above your limit of "
                               f"${self.s.max_cost_usd:.2f} (max_cost_usd in settings.ini).")
        reads: Dict[str, dict] = {}
        if mode == "live" and jobs:
            self.progress = f"Claude is reading the tone of {len(jobs)} client(s)..."
            answers = agent.run_sentiment(self._engine(), jobs, self.batch)
            for name, raw in answers.items():
                if isinstance(raw, dict):
                    reads[name] = raw
                else:
                    notes.append(f"Claude's sentiment read failed for {name}: {raw}")
        elif mode == "saved":
            saved = self._saved().get("sentiment", {})
            reads = {n: r for n, r in saved.items() if n in jobs}
        dropped = 0
        for name, raw in reads.items():
            ids = jobs[name][1]
            esc = agent.verified_escalations(raw, ids)
            dropped += len(raw.get("escalations") or []) - len(esc)
            known = set(health[name].escalations)
            extra = sum(1 for eid, _ in esc if eid not in known)
            tone = raw.get("tone") if raw.get("tone") in (-2, -1, 0, 1, 2) else None
            detect.apply_tone(health[name], tone, extra, self.s, str(raw.get("headline", "")).strip())
        if dropped:
            ai_bits.append(f"{dropped} escalation quote(s) from Claude were dropped because they were not word for word in the message.")

        self.progress = "Finding what needs you..."
        cands = detect.detect(ds, self.s, now, health)
        clients = {c.name: c for c in ds.clients}
        amounts: Dict[str, float] = {}
        for d in ds.deals:
            if d.status == "open" and d.amount:
                amounts[d.client] = max(amounts.get(d.client, 0.0), d.amount)
        ranked = rank.rank(cands, clients, health, self.s, amounts)
        ctx.ranked = [r for r in ranked if self.state.get(r.cand.id, now) == "open"]

        # Briefing: Claude reorders and rewords the top of the list, or the deterministic list stands.
        answer, trace, fallback = None, [], ""
        if mode == "live" and ctx.ranked:
            self.progress = "Claude is preparing your briefing..."
            try:
                answer, trace, problems, repaired = agent.run_briefing(self._engine(), ctx, self.s.daily_focus, self.out_dir / ".claude_cache")
                if problems:
                    fallback = (f"Claude's briefing failed {len(problems)} check(s) even after one repair "
                                f"(for example: {problems[0]}), so the deterministic ranking is shown.")
                    answer = None
                elif repaired:
                    ai_bits.append("Claude's first briefing failed the evidence checks and was repaired once.")
            except Exception as exc:
                fallback = f"Claude could not prepare the briefing ({type(exc).__name__}: {exc}), so the deterministic ranking is shown."
        elif mode == "saved" and ctx.ranked:
            saved = self._saved()
            answer, trace = saved.get("briefing"), saved.get("briefing_trace", [])
            problems = agent.briefing_problems(answer, ctx) if answer else ["no saved briefing"]
            if problems:
                fallback = "The saved example briefing no longer matches the data, so the deterministic ranking is shown."
                answer = None
        self.actions, self.summary = self._build_actions(ds, ranked, health, answer, now)
        if fallback:
            ai_bits.insert(0, fallback)
        self.trace = trace

        usage = self.engine.telemetry.summary() if self.engine else None
        if mode == "live":
            head = f"Claude ({self.s.model}) refined tone and ranked your briefing."
            if usage:
                head += (f" How Claude was used: {usage['calls']} call(s){' via the Batch API' if usage['batched_calls'] else ''}, "
                         f"{usage['tool_calls']} tool look-up(s), {usage['cache_hit_rate']:.0%} of prompt tokens from the prompt cache, "
                         f"{usage['repaired_answers']} answer(s) repaired after failing a check, {usage['reused_answers']} reused, "
                         f"about ${usage['cost_usd']:.2f}.")
        elif mode == "saved":
            head = ("Demo: a saved example of Claude's briefing and tone reads, checked against the same evidence rules. "
                    "Add an API key to run Claude live.")
        else:
            head = "Claude is off: the ranking is the deterministic score (impact x urgency / effort)."
        if trace:
            looked = sorted({t.get("tool", "") for t in trace})
            head += f" Claude checked the evidence with {len(trace)} tool call(s) ({', '.join(looked)})."
        self.ai_note = " ".join([head] + ai_bits)
        self.usage = usage
        self.injection_flags = list(guard.injection_flags)
        self.warnings = notes
        self.ds, self.health, self.ranked = ds, health, ranked
        self.last_refresh = now if self.demo else datetime.now(timezone.utc)
        self.ready = True
        self.write_latest()

    def _estimate(self, jobs: dict, ds: Dataset) -> float:
        """A rough upper estimate of one refresh: every tone read, plus about six agent turns over the candidate list."""
        p_in, p_out = MODEL_PRICES.get(self.s.model, MODEL_PRICES["claude-opus-5-5"])
        tokens_in = sum(len(text) for text, _ in jobs.values()) / 3.5 + 6 * (12000 + 150 * len(ds.evidence) / 10)
        tokens_out = 800 * len(jobs) + 6 * 1500
        return tokens_in / 1e6 * p_in + tokens_out / 1e6 * p_out

    def _build_actions(self, ds: Dataset, ranked: List[rank.Ranked], health: Dict[str, detect.Health], answer: Optional[dict],
                       now: datetime) -> Tuple[List[dict], str]:
        by_id = {r.cand.id: r for r in ranked}
        order: List[Tuple[rank.Ranked, Optional[dict]]] = []
        if answer:
            for a in answer.get("actions") or []:
                r = by_id.get(a.get("candidate_id", ""))
                if r and all(r is not x for x, _ in order):
                    order.append((r, a))
        placed = {r.cand.id for r, _ in order}
        order += [(r, None) for r in ranked if r.cand.id not in placed]
        out = []
        score_rank = {r.cand.id: i for i, r in enumerate(ranked, 1)}
        for pos, (r, a) in enumerate(order, 1):
            c = r.cand
            reasons = list(r.reasons)
            if a is not None and score_rank[c.id] != pos:
                reasons.append(f"Claude placed this #{pos}; the score alone would put it #{score_rank[c.id]}")
            if a is not None and _minutes(a, c.est_minutes) != c.est_minutes:
                reasons.append(f"Claude estimates about {_minutes(a, c.est_minutes)} min for the whole job")
            ev_ids = [e for e in ((a or {}).get("evidence_ids") or []) if e in ds.evidence]
            ev_ids += [e for e in c.evidence_ids if e not in ev_ids]
            out.append({"id": c.id, "title": (a or {}).get("title") or c.title, "client": c.client, "category": c.category,
                        "why": (a or {}).get("why") or c.why, "est_minutes": _minutes(a, c.est_minutes), "draft": (a or {}).get("draft") or c.draft,
                        "score": r.score, "score_reasons": reasons, "quote": (a or {}).get("quote", ""), "kind": c.kind,
                        "by_claude": a is not None, "evidence": [ds.evidence[e] for e in ev_ids], "also_covers": [], "covers": []})
        out = fold(ds, out)
        summary = (answer or {}).get("summary", "") if answer else ""
        if not summary:
            top = [x for x in out if self.state.get(x["id"], now) == "open"][:1]
            reds = [c.name for c in ds.clients if c.name in health and health[c.name].status == "Red"]
            summary = (f"Start with {top[0]['client']}: {top[0]['title'][0].lower() + top[0]['title'][1:]}." if top else "Nothing needs you right now.")
            if reds:
                summary += f" Red: {', '.join(reds)}."
        return out, summary

    # ------------------------------------------------------------------------------------------- views for the API

    def status(self) -> dict:
        conns = []
        for mod in BUILTIN:
            st = self.conn.get(mod.ID) or {"status": "connected" if self.s.enabled(mod.ID) else "not_connected", "detail": "",
                                            "last_sync": None, "counts": _counts([])}
            values = self.s.connectors.get(mod.ID) or {}
            fields = []
            for f in mod.FIELDS:
                saved = bool(self.env.get(f["name"])) if f["secret"] else bool(values.get(f["name"]))
                fields.append({"name": f["name"], "label": f["label"], "secret": f["secret"], "help": f["help"], "where": f.get("where", ""),
                               "value": "" if f["secret"] else str(values.get(f["name"], "")), "saved": saved})
            conns.append({"id": mod.ID, "name": mod.NAME, "status": st["status"], "detail": st["detail"], "last_sync": st["last_sync"],
                          "counts": st["counts"], "fields": fields, "scopes": list(mod.SCOPES), "needs": "" if self.demo else mod.needs()})
        if not self.plugin_status and not self.ready:
            self.plugin_status = [{"id": pid, "name": pid, "status": "not_connected", "detail": "Runs on the next refresh."}
                                  for pid, _ in plugins.discover(PLUGIN_DIR)]
        return {"demo": self.demo, "user_name": self.s.user_name, "ai": self.ai_mode(), "refreshing": self.refreshing,
                "last_refresh": iso(self.last_refresh, self.demo), "connections": conns, "plugins": list(self.plugin_status),
                "warnings": list(self.warnings), "progress": self.progress, "ready": self.ready,
                "plugin_help": {"folder": "connectors/", "template": "connectors/example_connector.py", "readme": "connectors/README.md",
                                "inbox": "my_data/inbox/" if not self.demo else "demo_data/fixtures/inbox/",
                                "templates": ["/templates/" + p.name for p in sorted((TOOL_DIR / "templates").glob("*.csv"))]}}

    def briefing(self, include_all: bool = True) -> dict:
        """All actions, open ones first, each with its state (the browser hides the others). include_all=False drops them."""
        now = self.now()
        visible, hidden = [], []
        for a in self.actions:
            st = self.state.get(a["id"], now)
            (visible if st == "open" else hidden).append((a, st))
        rows = visible + (hidden if include_all else [])
        wall = self.demo
        focus_n = self.s.daily_focus
        actions = []
        for i, (a, st) in enumerate(rows, 1):
            p = rank.priority(a["score"])
            actions.append({"id": a["id"], "rank": i, "title": a["title"], "client": a["client"], "category": a["category"], "why": a["why"],
                            "est_minutes": a["est_minutes"], "draft": a["draft"], "score": p, "priority": rank.level(p), "raw_score": a["score"],
                            "score_reasons": a["score_reasons"], "state": st, "evidence": [e.api(wall) for e in a["evidence"]],
                            "quote": a["quote"], "by_claude": a["by_claude"], "also_covers": list(a["also_covers"]),
                            "focus": ("today" if i <= focus_n else "later") if st == "open" else "handled"})
        today = [x for x in actions if x["focus"] == "today"]
        counts = {"total": len(visible), "today": len(today), "later": len(visible) - len(today),
                  "today_minutes": sum(x["est_minutes"] for x in today)}
        for cat in detect.CATEGORIES:
            counts[cat] = sum(1 for a, _ in visible if a["category"] == cat)
        clients, pipeline = [], []
        order = {"Red": 0, "Amber": 1, "Green": 2}
        for c in sorted(self.ds.clients, key=lambda c: (order.get(self.health[c.name].status, 3) if c.name in self.health else 3,
                                                         self.health[c.name].health if c.name in self.health else 100, c.name)):
            loops = sum(1 for a, _ in visible if a["client"] == c.name)
            if c.prospect:  # prospects have no relationship health yet: they are shown as pipeline
                deals = sorted((d for d in self.ds.deals if d.client == c.name and d.status == "open"),
                               key=lambda d: d.close_date or datetime.max.date())
                d = deals[0] if deals else None
                pipeline.append({"name": c.name, "deal": d.name if d else "", "stage": d.stage if d else "", "amount": d.amount if d else None,
                                 "close_date": iso(datetime.combine(d.close_date, time()), True) if d and d.close_date else None,
                                 "close_date_moves": sum(1 for x, y in zip(d.close_date_history, d.close_date_history[1:]) if y > x) if d else 0,
                                 "open_loops": loops})
                continue
            h = self.health.get(c.name)
            if h is None:
                continue
            clients.append({"name": c.name, "health": h.health, "status": h.status, "trend": list(h.trend), "change": h.change,
                            "open_loops": loops, "prospect": False, "monthly_value": c.monthly_value, "headline": h.headline,
                            "reasons": list(h.reasons)})
        n = len(today)
        hour = self.local(now).hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        who = f", {self.s.user_name}" if self.s.user_name else ""
        if not self.ready:
            greeting = f"Good {part}{who}. Sentinel is reading your systems."
        elif not self.connected_ids():
            greeting = f"Good {part}{who}. Connect a system to get started."
        else:
            greeting = f"Good {part}{who}. " + (f"{n} thing{'s' if n != 1 else ''} need{'s' if n == 1 else ''} you today." if n else "You're clear: nothing needs you right now.")
            if counts["later"]:
                greeting += f" {counts['later']} more can wait."
        c = {k: 0 for k in ("messages", "tasks", "deals")}
        for st in self.conn.values():
            for k in c:
                c[k] += (st.get("counts") or {}).get(k, 0)
        n_sys = sum(1 for st in self.conn.values() if st["status"] == "connected") + sum(1 for p in self.plugin_status if p["status"] == "connected")
        systems = (f"Read {n_sys} system{'s' if n_sys != 1 else ''}: {c['messages']} messages, {c['tasks']} tasks and cases, {c['deals']} deals"
                   + (" (demo data)." if self.demo else ".")) if n_sys else "No systems connected yet."
        return {"greeting": greeting, "generated_at": iso(self.last_refresh, wall), "summary": self.summary if self.ready else "",
                "counts": counts, "daily_focus": focus_n, "actions": actions, "clients": clients, "pipeline": pipeline, "systems_summary": systems, "ai_note": self.ai_note,
                "ready": self.ready, "notes": list(self.warnings), "agent_trace": [{"tool": t.get("tool"), "input": t.get("input")} for t in self.trace]}

    def set_action(self, action_id: str, state: str, until: Optional[datetime] = None) -> bool:
        a = next((x for x in self.actions if x["id"] == action_id), None)
        if a is None:
            return False
        for aid in [action_id] + a["covers"]:  # the jobs folded into this one share its state
            self.state.set(aid, state, self.now(), until)
        self.write_latest()
        return True

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:1000]
        ds = self.ds
        mode = self.ai_mode()
        ctx = agent.Context(ds, self.health, [r for r in self.ranked if self.state.get(r.cand.id, self.now()) == "open"], self.now(), self.s.user_name)
        if not question:
            return {"answer": "Ask a question about your clients, for example: what is going on with Kestrel?", "citations": [], "mode": "search"}
        if mode == "live":
            try:
                raw, _, problems = agent.run_ask(self._engine(), ctx, question)
                if not problems:
                    ids = _cited(raw)
                    return {"answer": raw.get("answer", ""), "citations": [ds.evidence[i].api() for i in ids if i in ds.evidence], "mode": "claude"}
                lead = "Claude's answer failed the citation check, so here is what matches your words instead:"
            except Exception as exc:
                lead = f"Claude could not answer ({type(exc).__name__}). Here is what matches your words:"
        elif mode == "saved":
            words = set(w.lower() for w in agent.re.findall(r"[A-Za-z&']+", question))
            for item in self._saved().get("ask", []):
                if all(any(k in w for w in words) for k in item.get("keywords", [])):
                    raw = item.get("answer", {})
                    if not agent.ask_problems(raw, ctx):
                        ids = _cited(raw)
                        return {"answer": raw.get("answer", ""), "citations": [ds.evidence[i].api() for i in ids], "mode": "claude", "saved": True}
            examples = "; ".join(f'"{x["question"]}"' for x in self._saved().get("ask", [])[:4])
            lead = f"This demo has saved Claude answers for a few questions (try {examples}). For anything else, Claude is off; here's what matches:"
        else:
            lead = "Claude is off; here's what matches:"
        raw = agent.search_answer(ds, question, lead)
        return {"answer": raw["answer"], "citations": [ds.evidence[i].api() for i in raw["citations"]], "mode": "search"}

    # ------------------------------------------------------------------------------------------- connect / disconnect

    def connect(self, cid: str, fields: Dict[str, object]) -> Tuple[bool, str]:
        mod = BY_ID.get(cid)
        if mod is None:
            return False, f"Unknown system '{cid}'."
        if self.demo:
            return False, "This is the demo: its systems are recorded sample data. Run python3 run.py (without --demo) to connect your own."
        if not isinstance(fields, dict):
            return False, "fields must be an object."
        missing = mod.needs()
        if missing:
            return False, missing
        cfg = self.cfg(cid)
        names = {f["name"]: f for f in mod.FIELDS}
        new_secrets, new_values = {}, {}
        for name, value in fields.items():
            if name not in names or not isinstance(value, (str, int, float)):
                continue
            value = str(value).replace("\r", "").replace("\n", "").strip()[:4096]
            if names[name]["secret"]:
                if value:  # blank means keep the saved secret
                    new_secrets[name] = value
                    cfg[name] = value
            else:
                new_values[name] = value
                cfg[name] = value
        ok, detail = mod.test(cfg)
        if not ok:
            self.conn[cid] = {"status": "error", "detail": detail, "last_sync": (self.conn.get(cid) or {}).get("last_sync"), "counts": _counts([])}
            return False, detail
        if new_secrets:
            save_secrets(first_run.env_file(TOOL_DIR), new_secrets)
            self.env.update(new_secrets)
        update_ini(self.settings_path, f"connector:{cid}", {**new_values, "enabled": "yes"})
        self.s = load_settings(self.settings_path)
        self.conn[cid] = {"status": "connected", "detail": detail, "last_sync": None, "counts": _counts([])}
        self.refresh_async()
        return True, detail

    def disconnect(self, cid: str) -> Tuple[bool, str]:
        mod = BY_ID.get(cid)
        if mod is None:
            return False, f"Unknown system '{cid}'."
        if self.demo:
            return False, "The demo's systems cannot be disconnected."
        cfg = self.cfg(cid)
        secrets = {f["name"]: "" for f in mod.FIELDS if f["secret"]}
        if secrets:
            save_secrets(first_run.env_file(TOOL_DIR), secrets)
            for k in secrets:
                self.env.pop(k, None)
        if hasattr(mod, "disconnect"):
            try:
                mod.disconnect(cfg)
            except OSError:
                pass
        update_ini(self.settings_path, f"connector:{cid}", {"enabled": "no"})
        self.s = load_settings(self.settings_path)
        self.conn[cid] = {"status": "not_connected", "detail": "Disconnected. Its saved secrets and sign-in were removed.", "last_sync": None,
                          "counts": _counts([])}
        return True, "Disconnected."

    # ------------------------------------------------------------------------------------------- summary file

    def write_latest(self) -> Path:
        b = self.briefing(include_all=False)
        data = {"tool": "sentinel", "generated_at": b["generated_at"], "demo": self.demo, "ai": self.ai_mode(),
                "summary": b["summary"], "counts": b["counts"],
                "top_actions": [{"rank": a["rank"], "id": a["id"], "title": a["title"], "client": a["client"], "category": a["category"],
                                 "score": a["score"], "priority": a["priority"], "focus": a["focus"], "by_claude": a["by_claude"],
                                 "also_covers": a["also_covers"]} for a in b["actions"][:12]],
                "clients": [{"client": c["name"], "health": c["health"], "status": c["status"], "change": c["change"],
                             "open_loops": c["open_loops"]} for c in b["clients"]],
                "pipeline": b["pipeline"],
                "claude_usage": self.usage, "injection_flags": len(self.injection_flags), "agent_tool_calls": len(self.trace)}
        ensure_private_dir(self.out_dir)
        path = self.out_dir / "latest.json"
        write_private_bytes(path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path


def fold(ds: Dataset, actions: List[dict]) -> List[dict]:
    """One action per job. Walking down the final order (Claude's, then the score's), an action for the same client
    that shares evidence with a higher one, or answers the same client person, folds into it as an "also covers" line."""
    senders = {m.id: m.sender for m in ds.messages if m.side == "client"}

    def people(a: dict) -> set:
        return {senders[e.ref] for e in a["evidence"] if e.kind == "message" and e.ref in senders}

    kept: List[dict] = []
    for a in actions:
        ids, who = {e.id for e in a["evidence"]}, people(a)
        lead = next((k for k in kept if k["client"] == a["client"]
                     and ({e.id for e in k["evidence"]} & ids or people(k) & who)), None)
        if lead is None:
            kept.append(a)
            continue
        lead["also_covers"] += [a["title"]] + a["also_covers"]
        lead["covers"] += [a["id"]] + a["covers"]
        have = {e.id for e in lead["evidence"]}
        lead["evidence"] += [e for e in a["evidence"] if e.id not in have]
        lead["score_reasons"].append(f"Also covers: {a['title']}")
    return kept


def _minutes(answer: Optional[dict], default: int) -> int:
    """Claude's own time estimate for the job it wrote (it may cover several candidates), kept within 5 to 240 minutes."""
    try:
        return max(5, min(240, int((answer or {}).get("est_minutes") or default)))
    except (TypeError, ValueError):
        return default


def _cited(raw: dict) -> List[str]:
    ids = []
    for i in agent.CITE_RE.findall(raw.get("answer", "")) + [str(x).strip("[] ") for x in raw.get("citations") or []]:
        if i not in ids:
            ids.append(i)
    return ids


def _counts(records: list) -> Dict[str, int]:
    return {"messages": sum(1 for r in records if isinstance(r, Message)), "tasks": sum(1 for r in records if isinstance(r, Task)),
            "deals": sum(1 for r in records if isinstance(r, Deal))}


def _add(ds: Dataset, records: list) -> None:
    seen = {m.id for m in ds.messages} | {t.id for t in ds.tasks} | {d.id for d in ds.deals}
    for r in records:
        if r.id in seen:
            continue
        seen.add(r.id)
        if isinstance(r, Message):
            ds.messages.append(r)
        elif isinstance(r, Task):
            ds.tasks.append(r)
        elif isinstance(r, Deal):
            ds.deals.append(r)
