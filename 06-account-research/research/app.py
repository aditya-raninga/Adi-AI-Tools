"""The app: accounts and their saved pages, research threads (question, answer, follow-ups), briefings, crawling new
pages (your own data only), the web API and output/latest.json.

Reading the web is read-only and polite: robots.txt is respected, pages behind a login are skipped, and nothing is
posted or submitted anywhere.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import engine as E
from .claude_engine import GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_TODAY, MY_DATA, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .models import Account, Notes
from .web import Fetcher, needs_login, useful_links


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "account"


class ResearchApp:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[dict] = None,
                 out_dir: Optional[Path] = None, client=None, data_dir: Optional[Path] = None):
        self.demo = demo
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or TOOL_DIR / "settings.ini")
        self.env = env or {}
        self.no_ai = no_ai
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = Path(data_dir) if data_dir else (DEMO_DIR if demo else MY_DATA)
        self.state_path = self.out_dir / ("research-demo.json" if demo else "research.json")
        self.state = self._load_state()
        self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")) if demo else {}
        self.researcher: Optional[E.Researcher] = None
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not no_ai and (client is not None or (not demo and key and anthropic_installed())):
            self.researcher = E.Researcher(key, self.s.model, cache_dir=self.out_dir / "cache", client=client)
        self.accounts: List[Account] = []
        self.guard = GuardLog()
        self.warnings: List[str] = []
        self.crawling: Dict[str, str] = {}
        self._lock = threading.Lock()
        self.load()

    # ------------------------------------------------------------------------------ basics

    def ai_mode(self) -> str:
        if self.researcher is not None:
            return "live"
        return "saved" if self.demo and not self.no_ai else "off"

    def today(self) -> date:
        return DEMO_TODAY if self.demo else datetime.now(timezone.utc).date()

    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        self.state_path.write_bytes(json.dumps(self.state, indent=1, ensure_ascii=False).encode("utf-8"))

    def who(self) -> str:
        return f"THE USER: {self.s.your_name or 'the owner'} at {self.s.company or 'their company'}. What they sell: {self.s.what_you_sell or 'not given'}"

    def context_text(self, a: Account) -> str:
        return f"{a.name} {a.contact} {a.purpose} {self.s.what_you_sell} {self.s.company}"

    def load(self) -> None:
        self.warnings = []
        path = self.data_dir / "accounts.json"
        accs = []
        if path.is_file():
            try:
                accs = json.loads(path.read_text(encoding="utf-8")).get("accounts", [])
            except ValueError as exc:
                self.warnings.append(f"accounts.json is not valid JSON ({exc}).")
        elif not self.demo:
            self.warnings.append("No accounts yet. Add one in the app (name and website), or copy templates/accounts_template.json to my_data/accounts.json.")
        self.accounts = []
        self.guard = GuardLog()
        for acc in accs:
            if not isinstance(acc, dict) or not acc.get("name"):
                continue
            acc.setdefault("slug", slugify(acc["name"]))
            a = E.load_library(self.data_dir / "crawl" / acc["slug"], acc)
            for p in a.pages:
                for f in p.flags:
                    self.guard.injection_flags.append((f"{a.name} {p.id} {p.site}", f))
            self.accounts.append(a)

    def account(self, name: str) -> Optional[Account]:
        low = (name or "").lower().strip()
        return next((a for a in self.accounts if a.name.lower() == low or a.slug == low), None) or \
            next((a for a in self.accounts if low and low in a.name.lower()), None)

    # ------------------------------------------------------------------------------ views

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "user_name": self.s.your_name, "company": self.s.company,
                "today": self.today().isoformat(), "warnings": self.warnings, "crawling": self.crawling,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags],
                "claude_usage": self.researcher.engine.telemetry.summary() if self.researcher else None}

    def source_row(self, p) -> dict:
        return {"id": p.id, "url": p.url, "site": p.site, "title": p.title, "kind": p.kind, "fetched": p.fetched.isoformat() if p.fetched else "",
                "chars": len(p.text), "flagged": bool(p.flags), "flags": p.flags, "hidden_chars": p.hidden_chars, "description": p.description}

    def accounts_view(self) -> dict:
        return {"accounts": [{"name": a.name, "slug": a.slug, "kind": a.kind, "website": a.website, "contact": a.contact, "purpose": a.purpose,
                              "suggested": a.suggested, "sources": [self.source_row(p) for p in a.pages],
                              "has_briefing": a.name in (self.state.get("briefings") or {})} for a in self.accounts]}

    def source(self, account: str, sid: str) -> Optional[dict]:
        a = self.account(account)
        p = a.page(sid.upper()) if a else None
        if not p:
            return None
        return {**self.source_row(p), "text": p.text, "account": a.name}

    def threads(self) -> List[dict]:
        return [{"id": t["id"], "account": t["account"], "title": t["title"], "created": t["created"], "turns": len(t["turns"])}
                for t in reversed(self.state.get("threads") or [])]

    def thread(self, tid: str) -> Optional[dict]:
        return next((t for t in self.state.get("threads") or [] if t["id"] == tid), None)

    # ------------------------------------------------------------------------------ research

    def _decorate(self, a: Account, ans: dict) -> dict:
        """Numbers the cited sources [1], [2]... in order of first use, for the page."""
        order: List[str] = []
        for para in ans.get("answer") or []:
            for sid in para.get("sources") or []:
                if sid not in order:
                    order.append(sid)
        ans["sources"] = [{"n": i + 1, **self.source_row(a.page(sid))} for i, sid in enumerate(order) if a.page(sid)]
        for para in ans.get("answer") or []:
            para["refs"] = [order.index(s) + 1 for s in para.get("sources") or [] if s in order]
        return ans

    def ask(self, question: str, account: str = "", thread_id: str = "") -> Tuple[Optional[dict], str]:
        question = (question or "").strip()[:500]
        if not question:
            return None, "Type a question."
        th = self.thread(thread_id) if thread_id else None
        a = self.account(account) if account else None
        if th and not a:
            a = self.account(th["account"])
        if th and a and a.name != th["account"]:
            return None, "That conversation belongs to another account. Start a new question."
        mentioned = next((x for x in self.accounts if x.name.lower().split()[0] in question.lower()), None)
        if mentioned and not th:
            a = mentioned
        if a is None:
            return None, "Pick an account first (or name it in the question)."
        history = [(t["question"], " ".join(p["text"] for p in t["answer"])) for t in (th["turns"] if th else [])]
        turn = self._answer(a, question, history)
        with self._lock:
            if th is None:
                tid = "q" + hashlib.sha1(f"{a.name}|{question}|{len(self.state.get('threads') or [])}".encode("utf-8")).hexdigest()[:10]
                th = {"id": tid, "account": a.name, "title": question, "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "turns": []}
                self.state.setdefault("threads", []).append(th)
            th["turns"].append(turn)
            self._save_state()
            self.write_latest(last={"account": a.name, "question": question, "answer": [p["text"] for p in turn["answer"]], "mode": turn["mode"]})
        return th, ""

    def _answer(self, a: Account, question: str, history: List[Tuple[str, str]]) -> dict:
        raw, trace, mode, notes = None, [], "search", []
        if self.researcher is not None:
            try:
                got, trace, problems = self.researcher.answer(a, question, history, self.who())
                raw, dropped = E.check_answer(got, a, question)
                if raw is None:
                    notes.append("Claude's answer did not match its sources, so the matching sentences are shown instead.")
                else:
                    mode = "claude"
                    if dropped:
                        notes.append(f"{dropped} sentence(s) did not match their sources and were left out.")
            except Exception as exc:
                notes.append(f"Claude could not answer ({type(exc).__name__}: {exc}); showing the matching sentences.")
        elif self.ai_mode() == "saved":
            saved = (self.saved.get("answers") or {}).get(a.name) or {}
            hit = next((v for k, v in saved.items() if E._n(k) == E._n(question)), None)
            if hit:
                raw, dropped = E.check_answer(hit, a, question)
                mode = "saved" if raw else "search"
            else:
                notes.append("This demo has saved Claude answers for the suggested questions only; other questions are answered from the matching sentences. "
                             "Add an API key for live research.")
        if raw is None:
            ext = E.extractive_answer(a, question)
            raw = {"answer": ext["answer"], "follow_ups": ext["follow_ups"]}
            if ext.get("note"):
                notes.append(ext["note"])
        raw = json.loads(json.dumps(raw))
        out = self._decorate(a, raw)
        steps = [{"tool": t["tool"], "input": t["input"]} for t in trace]
        if mode == "saved":
            steps = [{"tool": "search_pages", "input": {"query": question}}] + [{"tool": "read_page", "input": {"id": s["id"]}} for s in out["sources"]]
        return {"question": question, "answer": out["answer"], "sources": out["sources"], "follow_ups": out.get("follow_ups") or [],
                "mode": mode, "steps": steps, "notes": notes}

    def briefing(self, account: str, regenerate: bool = False) -> Tuple[Optional[dict], str]:
        a = self.account(account)
        if a is None:
            return None, "unknown account"
        store = self.state.setdefault("briefings", {})
        if a.name in store and not regenerate:
            return store[a.name], ""
        ctx = self.context_text(a)
        raw, mode, notes, steps = None, "rules", [], []
        if self.researcher is not None:
            try:
                got, trace, _ = self.researcher.briefing(a, self.who(), ctx)
                raw, dropped = E.check_briefing(got, a, ctx)
                steps = [{"tool": t["tool"], "input": t["input"]} for t in trace]
                if raw is not None:
                    mode = "claude"
                    if dropped:
                        notes.append(f"{dropped} item(s) did not match their sources and were left out.")
                else:
                    notes.append("Claude's briefing did not match its sources, so the plain briefing is shown.")
            except Exception as exc:
                notes.append(f"Claude could not write the briefing ({type(exc).__name__}: {exc}); this is the plain briefing.")
        elif self.ai_mode() == "saved":
            hit = (self.saved.get("briefings") or {}).get(a.name)
            if hit:
                raw, _ = E.check_briefing(hit, a, ctx)
                mode = "saved" if raw else "rules"
            else:
                notes.append("No saved Claude briefing for this account in the demo; this is the plain briefing. Add an API key for live research.")
        if raw is None:
            raw = E.rule_briefing(a, ctx)
        raw = json.loads(json.dumps(raw))
        cited = []
        for sec in ("summary", "facts", "news", "priorities", "questions", "watch_outs"):
            items = [raw[sec]] if sec == "summary" else raw.get(sec) or []
            for it in items:
                for sid in it.get("sources") or []:
                    if sid not in cited:
                        cited.append(sid)
        raw["sources"] = [{"n": i + 1, **self.source_row(a.page(s))} for i, s in enumerate(cited) if a.page(s)]
        num = {s: i + 1 for i, s in enumerate(cited)}
        for sec in ("summary", "facts", "news", "priorities", "questions", "watch_outs"):
            for it in ([raw[sec]] if sec == "summary" else raw.get(sec) or []):
                it["refs"] = [num[s] for s in it.get("sources") or [] if s in num]
        out = {"account": a.name, "contact": a.contact, "purpose": a.purpose, "mode": mode, "notes": notes, "steps": steps,
               "as_of": self.today().isoformat(), **raw}
        store[a.name] = out
        self._save_state()
        self.write_latest(briefing=out)
        return out, ""

    # ------------------------------------------------------------------------------ your own accounts and pages

    def _save_accounts(self, accs: List[dict]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "accounts.json").write_bytes(json.dumps({"accounts": accs}, indent=1, ensure_ascii=False).encode("utf-8"))

    def add_account(self, name: str, website: str, kind: str = "prospect", contact: str = "", purpose: str = "") -> Tuple[bool, str]:
        if self.demo:
            return False, "Adding accounts is off in the demo. Run without --demo to research your own accounts."
        name = (name or "").strip()[:80]
        if not name or not re.match(r"^https?://[^\s/]+", website or ""):
            return False, "Give a name and a website starting with http:// or https://."
        path = self.data_dir / "accounts.json"
        accs = json.loads(path.read_text(encoding="utf-8")).get("accounts", []) if path.is_file() else []
        if any(x.get("name", "").lower() == name.lower() for x in accs):
            return False, f"{name} already exists."
        slug = slugify(name)
        used = {x.get("slug", slugify(x.get("name", ""))) for x in accs}
        base, suffix = slug, 2
        while slug in used:
            slug = f"{base}-{suffix}"
            suffix += 1
        accs.append({"name": name, "slug": slug, "kind": "client" if kind == "client" else "prospect", "website": website,
                     "contact": contact[:80], "purpose": purpose[:200], "suggested": [f"What is {name} focused on right now?", f"What has {name} announced recently?"]})
        self._save_accounts(accs)
        self.load()
        threading.Thread(target=self.crawl, args=(name, [website], True), daemon=True).start()
        return True, f"Added {name}. Reading its website now (robots.txt respected)."

    def add_source(self, account: str, url: str) -> Tuple[bool, str]:
        if self.demo:
            return False, "Adding pages is off in the demo."
        a = self.account(account)
        if a is None or not re.match(r"^https?://[^\s/]+", url or ""):
            return False, "Pick an account and give a page address starting with http:// or https://."
        if needs_login(url):
            return False, "That site needs a login, so it can't be read. Paste what you need into your notes instead."
        threading.Thread(target=self.crawl, args=(a.name, [url], False), daemon=True).start()
        return True, "Reading the page now."

    def save_notes(self, account: str, text: str) -> bool:
        a = self.account(account)
        if a is None or self.demo:
            return False
        folder = self.data_dir / "crawl" / a.slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "notes.txt").write_bytes(text[:20000].encode("utf-8"))
        self.load()
        return True

    def crawl(self, account: str, urls: List[str], follow: bool) -> None:
        a = self.account(account)
        if a is None:
            return
        self.crawling[a.name] = "reading"
        folder = self.data_dir / "crawl" / a.slug
        folder.mkdir(parents=True, exist_ok=True)
        mp = folder / "manifest.json"
        manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
        notes = Notes()
        f = Fetcher(self.out_dir / "web_cache", self.s.cache_days, self.today(), None, notes)
        todo, done = list(urls), []
        while todo and len(done) < self.s.max_pages:
            url = todo.pop(0)
            if url in manifest or url in done:
                continue
            page = f.get(url, f"S{len(manifest) + 1}")
            done.append(url)
            if page is None:
                continue
            name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".html"
            cached = self.out_dir / "web_cache" / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".json")
            raw = json.loads(cached.read_text(encoding="utf-8"))["raw"] if cached.is_file() else page.text
            (folder / name).write_bytes(raw.encode("utf-8"))
            manifest[url] = {"file": name, "fetched": self.today().isoformat()}
            mp.write_bytes(json.dumps(manifest, indent=1).encode("utf-8"))
            if follow:
                todo += [u for u in useful_links([page], set(manifest) | set(done), self.s.max_pages) if u not in todo]
        self.warnings += notes.items
        self.crawling.pop(a.name, None)
        self.load()

    # ------------------------------------------------------------------------------ output

    def write_latest(self, last: Optional[dict] = None, briefing: Optional[dict] = None) -> None:
        path = self.out_dir / "latest.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.update({"tool": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "as_of": self.today().isoformat(),
                     "accounts": [{"name": a.name, "kind": a.kind, "sources": len(a.public), "flagged_sources": [p.id for p in a.pages if p.flags]}
                                  for a in self.accounts],
                     "claude_usage": self.researcher.engine.telemetry.summary() if self.researcher else None,
                     "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]})
        if last:
            data["last_answer"] = last
        if briefing:
            data.setdefault("briefings", {})[briefing["account"]] = {k: briefing[k] for k in ("summary", "priorities", "questions", "mode", "as_of")}
        path.write_bytes(json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8"))
