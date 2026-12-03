"""Client Call Intel: the call library behind the web page, the MCP server and the evals.

Calls come from demo_data/calls/ (demo) or my_data/calls/ (your transcripts), calls you import in the browser, and
calls wrapped up in Call Compass (tool 2) when it sits next to this folder. Every call is measured in code
(analysis.py); Claude writes the per-call brief and answers questions when a key is set.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from . import ai, analysis as an, sources
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, MODEL_PRICES, SIBLING_LIVE, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .text import fmt_day, parse_day
from .env import save_private


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class IntelApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None, batch: bool = False):
        self.demo = demo
        self.env = env or {}
        self.batch = batch
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.saved = self._json(DEMO_DIR / "saved_claude.json") if demo else {}
        self.engine: Optional[Engine] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            try:
                self.engine = Engine(key, self.s.model, MODEL_PRICES, cache_dir=self.out_dir / "claude_cache", client=client)
            except Exception as exc:
                self.warnings.append(f"Claude is off: {exc}")
        self.import_path = self.out_dir / ("imported_demo.json" if demo else "imported_calls.json")
        saved_imports = self._json(self.import_path)
        self.imported: List[dict] = saved_imports.get("calls", []) if isinstance(saved_imports, dict) else []
        self.calls: List[dict] = []
        self.metrics: Dict[str, dict] = {}
        self.briefs: Dict[str, dict] = {}
        self.brief_by: Dict[str, str] = {}
        self.refresh()

    @staticmethod
    def _json(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------------ loading and analysis

    def _load(self) -> List[dict]:
        folder = (DEMO_DIR if self.demo else self.s.data_dir) / "calls"
        calls: List[dict] = []
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                if not p.is_file():
                    continue
                if p.suffix == ".json":
                    c = self._json(p)
                    if c.get("id") and c.get("lines"):
                        calls.append(c)
                elif p.suffix.lower() in (".vtt", ".srt", ".txt", ".md", ".docx"):
                    try:
                        text = sources.docx_text(p.read_bytes()) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8-sig", errors="replace")
                    except Exception as exc:
                        self.warnings.append(f"Could not read {p.name}: {exc}")
                        continue
                    calls.append(self._from_text(p.stem, text, p.name))
        if not self.demo:
            calls += sources.live_sessions(SIBLING_LIVE)
        return calls + list(self.imported)

    def _from_text(self, name: str, text: str, source: str, account: str = "", day: str = "", kind: str = "") -> dict:
        m = re.search(r"(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)", name)
        title = re.sub(r"\s*20\d\d[-_.]?\d\d[-_.]?\d\d\s*", " ", name).strip(" -_") or name
        return {"id": "c-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60], "title": title, "account": account or title.split(" ")[0],
                "date": day or (f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else date.today().isoformat()), "type": kind or "client call",
                "lines": sources.parse_transcript(text), "source": source}

    def side_of(self, name: str) -> str:
        n = (name or "").strip().lower()
        team = [t.lower() for t in self.s.team + [self.s.user_name]]
        return "us" if n and (n in team or any(t.split(" ")[0] == n.split(" ")[0] for t in team if t)) else "them"

    def refresh(self) -> None:
        with self.lock:
            calls = sorted(self._load(), key=lambda c: c.get("date", ""), reverse=True)
            metrics = {c["id"]: an.analyse(c, self.side_of) for c in calls}
            for c in calls:
                self.guard.scan(f"call \"{c['title']}\"", " ".join(l["text"] for l in c.get("lines") or []))
            briefs: Dict[str, dict] = {}
            by: Dict[str, str] = {}
            if self.engine is not None and calls:
                try:
                    briefs = ai.briefs_live(self.engine, calls, metrics, self.guard, batch=self.batch)
                    by = {k: "claude" for k in briefs}
                except Exception as exc:
                    self.warnings.append(f"Claude's call briefs failed ({type(exc).__name__}); showing rule-based briefs.")
            elif self.demo:
                for c in calls:
                    s = (self.saved.get("briefs") or {}).get(c["id"])
                    if s and not ai.brief_problems(s, c, metrics[c["id"]]):
                        briefs[c["id"]], by[c["id"]] = s, "saved"
            for c in calls:
                if c["id"] not in briefs:
                    briefs[c["id"]], by[c["id"]] = an.brief_rules(c, metrics[c["id"]]), "rules"
            self.calls, self.metrics, self.briefs, self.brief_by = calls, metrics, briefs, by
            self._write_latest()

    def ai_mode(self) -> str:
        if self.engine is not None:
            return "live"
        return "saved" if self.demo and self.saved else "off"

    def today(self) -> date:
        return self.s.now.date() if self.s.now else date.today()

    # ------------------------------------------------------------------ views

    def status(self) -> dict:
        return {"demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.user_name, "company": self.s.company, "today": self.today().isoformat(),
                "warnings": self.warnings, "calls": len(self.calls), "trackers": {k: v["label"] for k, v in an.TRACKERS.items()},
                "accounts": sorted({c.get("account", "") for c in self.calls}), "team": self.s.team, "injection_flags": len(self.guard.injection_flags)}

    def library(self) -> List[dict]:
        out = []
        for c in self.calls:
            m = self.metrics[c["id"]]
            out.append({"id": c["id"], "title": c["title"], "account": c.get("account", ""), "date": c.get("date", ""), "type": c.get("type", ""),
                        "duration": m["duration"], "talk_ratio": m["talk_ratio"], "sentiment": m["sentiment"], "risk": m["risk"], "risk_level": m["risk_level"],
                        "coaching_score": m["coaching_score"], "counts": m["counts"], "lead": m["lead"], "source": c.get("source", ""),
                        "participants": [s["name"] for s in m["speakers"]], "summary": self.briefs[c["id"]]["summary"]})
        return out

    def call(self, cid: str) -> dict:
        c = next((x for x in self.calls if x["id"] == cid), None)
        if c is None:
            raise KeyError("no such call")
        return {**c, "date_label": fmt_day(parse_day(c.get("date"))), "metrics": self.metrics[cid], "brief": self.briefs[cid], "brief_by": self.brief_by[cid]}

    def accounts(self) -> List[dict]:
        return an.account_trends(self.calls, self.metrics)

    def coaching(self) -> List[dict]:
        return an.coaching_table(self.calls, self.metrics, self.s.team or sorted({m["lead"] for m in self.metrics.values() if m["lead"]}))

    def trackers(self) -> dict:
        accts = sorted({c.get("account", "") for c in self.calls})
        grid = {k: {a: 0 for a in accts} for k in list(an.TRACKERS) + ["commitment"]}
        for c in self.calls:
            for mo in self.metrics[c["id"]]["moments"]:
                grid[mo["tracker"]][c.get("account", "")] += 1
        labels = {**{k: v["label"] for k, v in an.TRACKERS.items()}, "commitment": "Commitment"}
        return {"accounts": accts, "rows": [{"tracker": k, "label": labels[k], "total": sum(v.values()), "by_account": v,
                                             "pattern": an.TRACKERS[k]["rx"] if k in an.TRACKERS else "I'll / we'll + a delivery verb"} for k, v in grid.items()]}

    def search(self, query: str = "", tracker: str = "", account: str = "") -> dict:
        if tracker and tracker not in an.TRACKERS and tracker != "commitment":
            raise ValueError("unknown tracker")
        return {"hits": ai.search(self.calls, self.metrics, query[:200], tracker, account)}

    def ask(self, question: str) -> dict:
        question = (question or "").strip()[:500]
        if not question:
            raise ValueError("question is empty")
        if self.engine is not None:
            try:
                raw = ai.ask_live(self.engine, self.calls, self.metrics, question, self.guard)
                if raw:
                    return {**raw, "mode": "claude"}
            except Exception as exc:
                self.warnings.append(f"Claude's answer failed ({type(exc).__name__}); showing search results.")
        if self.demo:
            ql = question.lower()
            for item in self.saved.get("ask") or []:
                if all(k in ql for k in item["keywords"]) and not ai.ask_problems(item["answer"], self.calls, self.metrics):
                    return {**item["answer"], "mode": "saved"}
        hits = ai.search(self.calls, self.metrics, question, limit=4)
        if not hits:
            return {"answer": "No call line matches that. Try a client, a person or a topic.", "citations": [], "mode": "search"}
        return {"answer": " ".join(f"{h['call']} ({h['date']}), {h['speaker']}: {h['text']}" for h in hits[:3]), "citations": [h["ref"] for h in hits[:3]],
                "mode": "search"}

    def import_call(self, body: dict) -> dict:
        for key in ("transcript", "docx_b64", "title", "account", "date", "type"):
            if key in body and not isinstance(body[key], str):
                raise ValueError(f"{key} must be a string")
        text = body.get("transcript") or ""
        if body.get("docx_b64"):
            import base64
            try:
                text = sources.docx_text(base64.b64decode(body["docx_b64"], validate=True))
            except Exception:
                raise ValueError("Choose a valid Word .docx document.") from None
        title = str(body.get("title") or "Imported call").strip()[:120]
        day = str(body.get("date") or self.today().isoformat())[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            raise ValueError("date must be a valid YYYY-MM-DD date") from None
        c = self._from_text(f"{day} {title}", text, "imported here", str(body.get("account") or "").strip()[:80], day, str(body.get("type") or "")[:40])
        if len(c["lines"]) < 2:
            raise ValueError("That transcript has fewer than two lines. Use 'Name: what they said' lines, or a .vtt/.srt export.")
        c["title"] = title
        c["id"] = f"{c['id']}-{uuid.uuid4().hex[:12]}"
        with self.lock:
            pending = self.imported + [c]
            temp = self.import_path.with_suffix(".tmp")
            save_private(temp, json.dumps({"calls": pending}, ensure_ascii=False))
            temp.replace(self.import_path)
            self.imported.append(c)
            # Imported calls are analysed with the rules straight away; Claude briefs them on the next refresh.
            self.calls = sorted(self.calls + [c], key=lambda x: x.get("date", ""), reverse=True)
            self.metrics[c["id"]] = an.analyse(c, self.side_of)
            self.briefs[c["id"]], self.brief_by[c["id"]] = an.brief_rules(c, self.metrics[c["id"]]), "rules"
            self.guard.scan(f"call \"{c['title']}\"", " ".join(l["text"] for l in c["lines"]))
            self._write_latest()
        return self.call(c["id"])

    def _write_latest(self) -> None:
        lib = self.library()
        latest = {"tool": "client-call-intel", "generated_at": datetime.now().isoformat(timespec="seconds"), "demo": self.demo, "ai": self.ai_mode(),
                  "calls_analysed": len(lib), "riskiest_calls": [{k: c[k] for k in ("id", "title", "account", "date", "risk", "risk_level", "sentiment", "summary")}
                                                                for c in sorted(lib, key=lambda c: -c["risk"])[:5]],
                  "accounts": [{k: a[k] for k in ("account", "calls", "last_risk", "last_sentiment", "trend", "escalations", "scope_requests")} for a in self.accounts()],
                  "coaching": self.coaching(), "briefs_by": dict(sorted(self.brief_by.items())),
                  "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                  "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        (self.out_dir / "latest.json").write_bytes(json.dumps(latest, indent=2, ensure_ascii=False).encode("utf-8"))
