"""Contract Guard's engine: reads the contracts, reviews each against your playbook, works out obligations and key dates,
keeps your decisions (status, which redlines to send, obligations done) in a local state file, and answers the web app's API.

Nothing here sends, posts or changes anything outside this computer. Exports are files for you to send yourself."""
from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, ask as asker, clauses as C, obligations as O, redline, rules as R
from .claude_engine import GuardLog
from .config import (APP_NAME, DEMO_DIR, DEMO_TODAY, MY_DATA, PLUGIN_DIR, STANDARDS, Settings, demo_settings, load_settings,
                     output_dir, write_standards)
from .models import RATINGS, Doc, Notes, Result
from .sources import cap, load_confluence, load_custom, load_notion, read_files, read_folder

KEY = "ANTHROPIC_API_KEY"
STATUSES = ["Draft", "In review", "Negotiation", "Signed", "Expired"]
OPEN_STATUSES = ("Draft", "In review", "Negotiation")
WEIGHTS = {"high": 25, "medium": 10, "low": 3, "ok": 0}
TYPES = {"MSA": "Master services", "SOW": "Statement of work", "NDA": "Non-disclosure", "Retainer": "Retainer", "Support": "Support",
         "Consulting": "Consulting", "Other": "Other"}


def anthropic_installed() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("anthropic") is not None
    except Exception:
        return False


def finding_key(f) -> str:
    return f"{f.area}|{f.clause}|" + hashlib.sha1((f.title + f.quote).encode("utf-8")).hexdigest()[:8]


def risk_score(findings) -> int:
    return min(100, sum(WEIGHTS.get(f.rating, 0) for f in findings))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:48] or "contract"


def contract_name(d: Doc) -> str:
    for line in d.text.splitlines()[:8]:
        t = line.strip().lstrip("#").strip()
        if 3 < len(t) < 80 and re.search(r"\b(agreement|contract|terms|order|statement of work|sow|engagement letter|addendum|amendment)\b", t, re.I):
            return t
    return Path(d.source or d.title).stem


class View:
    """One contract in the repository: its review, terms, obligations and key dates."""

    def __init__(self, cid: str, meta: dict, result: Result, terms: O.Terms, obligations: List[O.Obligation], dates: List[O.KeyDate]):
        self.id, self.meta, self.r, self.terms, self.obligations, self.dates = cid, meta, result, terms, obligations, dates
        self.by_claude = False

    @property
    def risk(self) -> int:
        return risk_score(self.r.findings)


class App:
    def __init__(self, demo: bool = False, no_ai: bool = False, env: Optional[dict] = None, settings_path: Optional[Path] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo, self.no_ai, self.env, self.client = demo, no_ai, dict(env or {}), client
        self.settings_path = settings_path
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or Path("settings.ini"))
        self.port = self.s.port
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.files_dir = self.out_dir / "files"
        self.state_path = self.out_dir / "state.json"
        self.state = self._load_state()
        if demo and self.state.get("standards"):
            for k, v in self.state["standards"].items():
                setattr(self.s, k, int(v))
        self.views: Dict[str, View] = {}
        self.order: List[str] = []
        self.warnings: List[str] = []
        self.notes = Notes()
        self.guard = GuardLog()
        self.writer: Optional[ai.Writer] = None
        self.lock = threading.RLock()
        self.generated_at = ""

    # ------------------------------------------------------------------ modes and state

    def today(self) -> date:
        return DEMO_TODAY if self.demo else date.today()

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.demo and self.client is None:
            return "saved"
        if self.client is not None or self.env.get(KEY):
            return "live"
        return "saved" if self.demo else "off"

    def _writer(self) -> ai.Writer:
        if self.writer is None:
            self.writer = ai.Writer(self.env.get(KEY, "test"), self.s.model, client=self.client, cache_dir=self.out_dir / ".claude_cache")
        return self.writer

    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.state_path.write_bytes(json.dumps(self.state, indent=1, ensure_ascii=False).encode("utf-8"))

    def check_lines(self) -> List[Tuple[bool, str]]:
        out = []
        folder = self.s.contracts_folder
        n = len([p for p in folder.iterdir() if p.suffix.lower() in (".docx", ".pdf", ".txt", ".md", ".html")]) if folder and folder.is_dir() else 0
        out.append((n > 0, f"{n} contract file(s) in {folder.name if folder else 'my_data/contracts'}" if n else
                    "No contracts yet. Put Word or PDF files in my_data/contracts, or import one in the app."))
        out.append((bool(self.s.company), f"Your company: {self.s.company}" if self.s.company else "Your company is not set ([you] company in settings.ini)"))
        if self.s.notion_pages:
            out.append((bool(self.env.get("NOTION_TOKEN")), f"Notion: {len(self.s.notion_pages)} page(s)" + ("" if self.env.get("NOTION_TOKEN") else ", but NOTION_TOKEN is missing")))
        if self.s.confluence_pages:
            ok = all(self.env.get(k) for k in ("CONFLUENCE_SITE", "CONFLUENCE_EMAIL", "CONFLUENCE_API_TOKEN"))
            out.append((ok, f"Confluence: {len(self.s.confluence_pages)} page(s)" + ("" if ok else ", but its keys are missing from .env")))
        return out

    # ------------------------------------------------------------------ reading

    def _metadata(self) -> Dict[str, dict]:
        if self.demo:
            data = json.loads((DEMO_DIR / "repository.json").read_text(encoding="utf-8"))
            return {c["file"]: c for c in data["contracts"]}
        path = (self.s.contracts_folder or MY_DATA / "contracts") / "repository.csv"
        if not path.is_file():
            return {}
        with open(path, newline="", encoding="utf-8") as fh:
            return {r["file"].strip(): {k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh) if (r.get("file") or "").strip()}

    def _import_dir(self) -> Path:
        return self.out_dir / "imported" if self.demo else (self.s.contracts_folder or MY_DATA / "contracts")

    def _docs(self) -> List[Doc]:
        docs = read_folder(self.s.contracts_folder, self.notes)
        if self.demo:
            docs += read_folder(self._import_dir(), self.notes)
        else:
            docs += load_notion(self.env.get("NOTION_TOKEN", ""), self.s.notion_pages, self.notes)
            docs += load_confluence(self.env, self.s.confluence_pages, self.notes)
            docs += load_custom(self.s.connectors, PLUGIN_DIR, {}, self.env, self.notes)
        return cap(docs, self.notes)

    def _prepare(self, d: Doc, meta: dict) -> View:
        parties, _ = C.find_parties(d.text, self.s.company, self.s.side, {"side": meta.get("side", "")})
        value, value_text = C.find_value(d.text)
        r = Result(meta.get("title") or contract_name(d), d, C.split(d.text), parties, value, value_text, [])
        R.review(r, self.s)
        if meta.get("type") == "NDA":  # the service-contract checks (caps, IP, payment) do not apply to a non-disclosure agreement
            r.findings = [f for f in r.findings if f.area in ("confidentiality", "governing_law", "non_solicit")]
        R.headline(r, self.s)
        R.plain_email(r, self.s)
        if meta.get("contact"):
            r.email["body"] = r.email["body"].replace("Hi,", f"Hi {meta['contact'].split()[0]},", 1)
            r.email["to_name"] = meta["contact"]
        cid = meta.get("id") or "c-" + slug(Path(d.source or d.title).stem)
        terms = O.terms(d.text, r.clauses)
        status = self.state.get("status", {}).get(cid) or meta.get("status") or "In review"
        if status in ("Signed", "Expired"):
            terms = O.roll_forward(terms, self.today())
        obs = O.extract(cid, d.text, r.clauses, parties)
        dates = O.key_dates(cid, terms, obs)
        return View(cid, dict(meta, status=status), r, terms, obs, dates)

    def refresh(self) -> None:
        with self.lock:
            self._refresh()

    def _refresh(self) -> None:
        self.notes, self.guard, self.warnings = Notes(), GuardLog(), []
        meta = self._metadata()
        views: Dict[str, View] = {}
        saved = None
        mode = self.ai_mode()
        if mode == "saved":
            saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        for d in self._docs():
            m = dict(meta.get(d.source, {}))
            if not m and not self.demo:
                m = {"status": "In review", "type": "Other", "owner": self.s.your_name}
            m.setdefault("file", d.source)
            v = self._prepare(d, m)
            if v.id in views:
                v.id = v.id + "-" + hashlib.sha1(d.source.encode("utf-8")).hexdigest()[:4]
            ai.scan_contract(v.r, self.guard)
            if mode != "off" and v.meta["status"] in OPEN_STATUSES:
                errors: List[str] = []
                before = len(v.r.findings)
                if mode == "saved":
                    if (saved.get("contracts") or {}).get(d.source):
                        ai.review(v.r, self.s, None, saved, None, errors)
                        v.by_claude = any(f.source == "claude" for f in v.r.findings)
                else:
                    ai.review(v.r, self.s, self._writer(), None, None, errors)
                    v.by_claude = any(f.source == "claude" for f in v.r.findings)
                if v.by_claude:
                    R.headline(v.r, self.s)
                for e in errors:
                    self.notes.add(f"{v.r.name}: {e}")
                del before
            views[v.id] = v
        self.views = views
        self.order = sorted(views, key=lambda k: (STATUSES.index(views[k].meta["status"]) if views[k].meta["status"] in STATUSES else 9,
                                                  -views[k].risk, views[k].r.name))
        self.warnings = list(self.notes.items)
        self.generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.write_latest()

    # ------------------------------------------------------------------ views for the API

    def _decision(self, cid: str, f) -> str:
        d = self.state.get("decisions", {}).get(cid, {}).get(finding_key(f))
        if d in ("accepted", "rejected"):
            return d
        return "accepted" if f.rating in ("high", "medium") and f.redlines else "open"

    def summary(self, v: View) -> dict:
        counts = {k: sum(1 for f in v.r.findings if f.rating == k) for k in RATINGS}
        upcoming = sorted((k for k in v.dates if k.when >= self.today() and k.kind != "start"), key=lambda k: k.when)
        nxt = upcoming[0] if upcoming else None
        return {"id": v.id, "name": v.r.name, "file": v.r.doc.source, "client": v.meta.get("client") or v.r.parties.them_name or v.r.parties.them,
                "type": v.meta.get("type", "Other"), "type_label": TYPES.get(v.meta.get("type", "Other"), v.meta.get("type", "")),
                "status": v.meta["status"], "owner": v.meta.get("owner", ""), "value": v.r.value, "risk": v.risk, "verdict": v.r.verdict,
                "counts": counts, "by_claude": v.by_claude, "paper": v.meta.get("paper", ""),
                "start": v.terms.start.isoformat() if v.terms.start else None, "end": v.terms.end.isoformat() if v.terms.end else None,
                "auto_renew": v.terms.auto_renew, "next_date": {"label": nxt.label, "date": nxt.when.isoformat()} if nxt else None,
                "obligations": len(v.obligations)}

    def detail(self, v: View) -> dict:
        r = v.r
        done = self.state.get("obligations_done", {})
        worst = {}
        for f in r.findings:
            if f.clause:
                n = f.clause.split(".")[0]
                if n not in worst or RATINGS.index(f.rating) < RATINGS.index(worst[n]):
                    worst[n] = f.rating
        findings = []
        for f in r.findings:
            findings.append({"key": finding_key(f), "area": f.area, "area_label": C.label(f.area), "rating": f.rating, "title": f.title,
                             "quote": f.quote, "why": f.why, "ask": f.ask, "fallback": f.fallback, "source": f.source, "clause": f.clause,
                             "decision": self._decision(v.id, f),
                             "redlines": [{"original": rl.original, "replacement": rl.replacement,
                                           "diff": [{"text": t, "kind": k} for t, k in redline.diff(rl.original, rl.replacement)]}
                                          for rl in f.redlines]})
        return {**self.summary(v), "headline": r.headline, "summary": r.summary,
                "parties": {"us": r.parties.us, "them": r.parties.them, "us_name": r.parties.us_name, "them_name": r.parties.them_name,
                            "side": r.parties.side},
                "value_text": r.value_text, "payment_days": r.payment_days, "contact": v.meta.get("contact", ""),
                "contact_email": v.meta.get("contact_email", ""), "received": v.meta.get("received"), "signed": v.meta.get("signed"),
                "findings": findings, "email": r.email,
                "clauses": [{"num": c.num, "heading": c.heading, "text": c.text.strip(), "areas": [C.label(a) for a in c.areas],
                             "rating": worst.get(c.num, "")} for c in r.clauses],
                "obligations": [self._ob(o, done) for o in v.obligations],
                "dates": [self._date(k) for k in sorted(v.dates, key=lambda k: k.when)],
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags if w.startswith(r.doc.source or r.name)]}

    def _ob(self, o: O.Obligation, done: dict) -> dict:
        v = self.views.get(o.contract_id)
        return {"id": o.id, "contract_id": o.contract_id, "contract": v.r.name if v else "", "client": (v.meta.get("client") if v else "") or "",
                "category": o.category, "category_label": O.CATEGORIES.get(o.category, o.category), "owner": o.owner,
                "owner_label": {"us": "You", "them": "Them", "both": "Both"}[o.owner], "text": o.text, "clause": o.clause, "cadence": o.cadence,
                "due": o.due.isoformat() if o.due else None, "done": bool(done.get(o.id))}

    def _date(self, k: O.KeyDate) -> dict:
        v = self.views.get(k.contract_id)
        days = (k.when - self.today()).days
        return {"contract_id": k.contract_id, "contract": v.r.name if v else "", "client": (v.meta.get("client") if v else "") or "",
                "status": v.meta["status"] if v else "", "kind": k.kind, "label": k.label, "date": k.when.isoformat(), "days": days,
                "evidence": k.evidence, "clause": k.clause or (C.clause_of(v.r.clauses, k.evidence) if v and k.evidence else "")}

    def calendar(self) -> dict:
        done = self.state.get("obligations_done", {})
        live = [v for v in self.views.values() if v.meta["status"] in ("Signed",)]
        dates = sorted((self._date(k) for v in live for k in v.dates if k.kind != "start"), key=lambda x: x["date"])
        obs = [self._ob(o, done) for v in live for o in v.obligations]
        return {"today": self.today().isoformat(), "dates": dates, "upcoming": [d for d in dates if 0 <= d["days"] <= 120],
                "obligations": sorted(obs, key=lambda o: (o["done"], o["owner"] != "us", o["category"], o["contract"]))}

    def kpis(self) -> dict:
        vs = list(self.views.values())
        open_vs = [v for v in vs if v.meta["status"] in OPEN_STATUSES]
        signed = [v for v in vs if v.meta["status"] == "Signed"]
        cal = self.calendar()
        return {"contracts": len(vs), "in_flight": len(open_vs), "signed": len(signed),
                "value_signed": sum(v.r.value or 0 for v in signed), "value_in_flight": sum(v.r.value or 0 for v in open_vs),
                "high_risks_open": sum(1 for v in open_vs for f in v.r.findings if f.rating == "high"),
                "renewals_90": sum(1 for d in cal["dates"] if d["kind"] == "renewal_notice" and 0 <= d["days"] <= 90),
                "dates_30": sum(1 for d in cal["dates"] if 0 <= d["days"] <= 30)}

    def status(self) -> dict:
        usage = self.writer.engine.telemetry.summary() if self.writer else None
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "company": self.s.company,
                "user": self.s.your_name, "as_of": self.today().isoformat(), "generated_at": self.generated_at, "warnings": self.warnings,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags], "claude_usage": usage,
                "statuses": STATUSES, "types": TYPES}

    def playbook(self) -> dict:
        return {"standards": [{"key": k, "label": lab, "unit": unit, "help": hlp, "value": int(getattr(self.s, k))}
                              for k, (lab, unit, hlp) in STANDARDS.items()],
                "side": self.s.side, "company": self.s.company, "symbol": self.s.symbol}

    # ------------------------------------------------------------------ actions

    def set_status(self, cid: str, status: str) -> bool:
        if cid not in self.views or status not in STATUSES:
            return False
        self.state.setdefault("status", {})[cid] = status
        self._save_state()
        self.refresh()
        return True

    def set_decision(self, cid: str, key: str, decision: str) -> bool:
        v = self.views.get(cid)
        if v is None or decision not in ("accepted", "rejected", "open") or not any(finding_key(f) == key for f in v.r.findings):
            return False
        self.state.setdefault("decisions", {}).setdefault(cid, {})[key] = decision
        self._save_state()
        return True

    def set_done(self, oid: str, done: bool) -> bool:
        if not any(o.id == oid for v in self.views.values() for o in v.obligations):
            return False
        self.state.setdefault("obligations_done", {})[oid] = bool(done)
        self._save_state()
        return True

    def set_playbook(self, values: dict) -> Tuple[bool, str]:
        clean = {}
        for k in STANDARDS:
            if k in values:
                try:
                    n = int(values[k])
                except (TypeError, ValueError):
                    return False, f"{STANDARDS[k][0]} must be a whole number"
                if not 0 <= n <= 3650:
                    return False, f"{STANDARDS[k][0]} must be between 0 and 3650"
                clean[k] = n
        for k, n in clean.items():
            setattr(self.s, k, n)
        if self.demo:
            self.state["standards"] = self.s.standards()
            self._save_state()
        elif self.settings_path:
            write_standards(clean, self.settings_path)
        self.refresh()
        return True, f"Playbook saved; {len(self.views)} contract(s) re-reviewed."

    def export(self, cid: str) -> dict:
        v = self.views[cid]
        keep = [f for f in v.r.findings if self._decision(cid, f) == "accepted" or (f.rating == "ok")]
        r = Result(v.r.name, v.r.doc, v.r.clauses, v.r.parties, v.r.value, v.r.value_text, keep, v.r.payment_days, v.r.headline,
                   v.r.verdict, v.r.email, v.r.summary)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        stem = slug(Path(v.r.doc.source or v.r.name).stem) + f"-{self.today():%Y-%m-%d}" + ("-demo" if self.demo else "")
        markup, review = f"{stem}-redlined.docx", f"{stem}-review.docx"
        placed, unplaced = redline.write_markup(r, self.s, self.files_dir / markup, self.today())
        redline.write_docx(r, self.s, self.files_dir / review, self.today())
        return {"ok": True, "files": {"redlined": markup, "review": review}, "placed": placed, "unplaced": unplaced,
                "accepted": sum(1 for f in keep if f.rating != "ok")}

    def export_calendar(self) -> str:
        """The key dates as an .ics file for your own calendar (nothing is added anywhere by the tool)."""
        cal = self.calendar()
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Contract Guard//EN"]
        for d in cal["dates"]:
            if d["days"] < 0:
                continue
            day = d["date"].replace("-", "")
            uid = hashlib.sha1(f"{d['contract_id']}{d['kind']}{day}".encode()).hexdigest()[:16]
            lines += ["BEGIN:VEVENT", f"UID:{uid}@contract-guard.local", f"DTSTAMP:{day}T090000Z", f"DTSTART;VALUE=DATE:{day}",
                      "SUMMARY:" + f"{d['contract']}: {d['label']}".replace(",", "\\,")[:200], "END:VEVENT"]
        lines.append("END:VCALENDAR")
        self.files_dir.mkdir(parents=True, exist_ok=True)
        name = "contract-key-dates" + ("-demo" if self.demo else "") + ".ics"
        (self.files_dir / name).write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
        return name

    def import_file(self, filename: str, data_b64: str) -> Tuple[bool, str, str]:
        name = Path(str(filename or "")).name
        if name != filename or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._&()'-]{0,120}\.(docx|txt|md|html|htm)", name):
            return False, "Use a Word (.docx), text, Markdown or HTML file with a plain file name.", ""
        try:
            raw = base64.b64decode(data_b64 or "", validate=True)
        except (ValueError, TypeError):
            return False, "The file could not be read.", ""
        if not raw or len(raw) > 1_500_000:
            return False, "The file is empty or larger than 1.5 MB.", ""
        notes = Notes()
        from .sources import text_from_bytes

        if not text_from_bytes(name, raw, notes).strip():
            return False, (notes.items[0] if notes.items else "No readable text in that file."), ""
        folder = self._import_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if any(slug(Path(v.r.doc.source).stem) == slug(Path(name).stem) for v in self.views.values()):
            return False, "A contract with that name already exists. Rename the new file before importing.", ""
        try:
            with (folder / name).open("xb") as fh:
                fh.write(raw)
        except FileExistsError:
            return False, "That file already exists. Rename the new file before importing.", ""
        self.refresh()
        cid = next((k for k, v in self.views.items() if v.r.doc.source == name), "")
        return True, f"Imported {name} and reviewed it against your playbook.", cid

    # ------------------------------------------------------------------ latest.json (for the MCP server)

    def write_latest(self) -> Path:
        cal = self.calendar()
        data = {"tool": "contract-guard", "generated_at": self.generated_at, "as_of": self.today().isoformat(), "demo": self.demo,
                "ai": self.ai_mode(), "kpis": self.kpis(),
                "contracts": [dict(self.summary(self.views[k]), findings=[{"rating": f.rating, "area": f.area, "clause": f.clause, "title": f.title,
                                                                           "quote": f.quote, "ask": f.ask, "source": f.source}
                                                                          for f in self.views[k].r.findings if f.rating != "ok"])
                              for k in self.order],
                "key_dates": cal["dates"], "obligations": cal["obligations"],
                "claude_usage": self.writer.engine.telemetry.summary() if self.writer else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=1, ensure_ascii=False, default=str).encode("utf-8"))
        return path

    # ------------------------------------------------------------------ the HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "contracts", 1):
            return 200, {"contracts": [self.summary(self.views[k]) for k in self.order], "kpis": self.kpis()}
        if method == "GET" and parts[:1] == ["contracts"] and len(parts) == 2:
            v = self.views.get(parts[1])
            return (200, self.detail(v)) if v else (404, {"error": "no such contract"})
        if method == "POST" and parts[:1] == ["contracts"] and len(parts) == 3:
            cid, action = parts[1], parts[2]
            if cid not in self.views:
                return 404, {"error": "no such contract"}
            if action == "status":
                ok = self.set_status(cid, str(body.get("status", "")))
                return (200, {"ok": True, "contract": self.detail(self.views[cid])}) if ok else (400, {"error": "status must be one of " + ", ".join(STATUSES)})
            if action == "decision":
                ok = self.set_decision(cid, str(body.get("key", "")), str(body.get("decision", "")))
                return (200, {"ok": True}) if ok else (400, {"error": "unknown finding or decision"})
            if action == "export":
                return 200, self.export(cid)
            return 404, {"error": "unknown action"}
        if route == ("GET", "calendar", 1):
            return 200, self.calendar()
        if route == ("POST", "calendar", 2) and parts[1] == "export":
            return 200, {"ok": True, "file": self.export_calendar()}
        if method == "POST" and parts[:1] == ["obligations"] and len(parts) == 3 and parts[2] == "done":
            ok = self.set_done(parts[1], bool(body.get("done", True)))
            return (200, {"ok": True}) if ok else (404, {"error": "no such obligation"})
        if route == ("GET", "playbook", 1):
            return 200, self.playbook()
        if route == ("POST", "playbook", 1):
            ok, detail = self.set_playbook(body.get("values") or {})
            return (200, {"ok": True, "detail": detail, "playbook": self.playbook()}) if ok else (400, {"error": detail})
        if route == ("POST", "ask", 1):
            q = body.get("question")
            if not isinstance(q, str) or not q.strip():
                return 400, {"error": "question must be a non-empty string"}
            return 200, asker.answer(self, q.strip()[:500])
        if route == ("POST", "import", 1):
            ok, detail, cid = self.import_file(str(body.get("filename", "")), str(body.get("data", "")))
            return (200, {"ok": True, "detail": detail, "id": cid}) if ok else (400, {"error": detail})
        if route == ("POST", "refresh", 1):
            self.refresh()
            return 200, {"ok": True, "generated_at": self.generated_at}
        return 404, {"error": "unknown API endpoint"}
