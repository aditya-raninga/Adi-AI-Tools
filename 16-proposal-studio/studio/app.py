"""The Proposal Studio engine shared by the web app and the MCP server: library, drafts, pricing, local proposal store."""
from __future__ import annotations

import copy
import math
import tempfile
import uuid
import hashlib
import json
import os
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, first_run
from .claude_engine import Engine, GuardLog
from .config import DEMO_DIR, KEY, MODEL_PRICES, TOOL_DIR, Settings, demo_settings, load_settings, output_dir
from .models import Library, library_from_folder, read_csv_text
from .pricing import medians, price

SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
STATUSES = ("draft", "sent", "won", "lost")
SECTIONS = ("summary", "approach", "assumptions", "terms")
DEFAULT_TERMS = ("Fees are fixed for the option you choose. We invoice 30% on signature, 40% at the end of the build phase and 30% at launch, "
                 "payable within 30 days. Changes to scope are quoted before any work starts. This proposal is valid for 30 days.")
LIBRARY_FILES = ("deliverables.csv", "rate_card.csv", "past_projects.csv", "past_items.csv", "library.json")


def anthropic_installed() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def brief_key(brief: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", brief or "").strip().encode("utf-8")).hexdigest()[:16]


class ProposalStudio:
    def __init__(self, demo: bool = False, settings_path: Optional[Path] = None, no_ai: bool = False, env: Optional[Dict[str, str]] = None,
                 claude_client=None, out_dir: Optional[Path] = None):
        self.demo = demo
        self.no_ai = no_ai
        self.claude_client = claude_client
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.env = dict(env) if env is not None else load_env_safe()
        if os.environ.get(first_run.TEST_NO_KEY_ENV):
            self.env.pop(KEY, None)
        self.s: Settings = demo_settings() if demo else load_settings(Path(settings_path) if settings_path else TOOL_DIR / "settings.ini")
        self.lock = threading.RLock()
        self.lib = Library()
        self.med: Dict[str, dict] = {}
        self.store_path = self.out_dir / ("proposals-demo.json" if demo else "proposals.json")
        self.proposals: Dict[str, dict] = {}
        self.guard = GuardLog()
        self.engine: Optional[Engine] = None
        self.notes: List[str] = []
        self.ready = False

    # ------------------------------------------------------------------ basics

    def today(self) -> date:
        return (self.s.now or datetime.now(timezone.utc)).date()

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.claude_client is not None or (not self.demo and self.env.get(KEY) and anthropic_installed()):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache", client=self.claude_client)
        return self.engine

    def saved(self) -> dict:
        try:
            return json.loads(SAVED_CLAUDE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def refresh(self) -> None:
        self.lib = library_from_folder(self.s.data_folder)
        self.notes = list(self.lib.notes)
        self.med = medians(self.lib)
        try:
            self.proposals = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.proposals = {}
            if self.demo:
                self.proposals = json.loads((DEMO_DIR / "proposals.json").read_text(encoding="utf-8"))
                self.save()
        self.ready = True
        self.write_latest()

    def save(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        if self.store_path.is_symlink():
            raise ValueError("Proposal store must not be a symlink")
        temp = self.store_path.with_suffix(".tmp")
        if temp.is_symlink():
            raise ValueError("Proposal temporary store must not be a symlink")
        temp.write_bytes(json.dumps(self.proposals, indent=1, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        temp.replace(self.store_path)

    # ------------------------------------------------------------------ drafting

    def scope_item(self, did: str, tier: int, quote: str = "") -> Optional[dict]:
        d = self.lib.get(did)
        if d is None:
            return None
        m = self.med.get(did, {})
        return {"id": d.id, "name": d.name, "phase": d.phase, "tier": int(tier), "included": True, "description": d.description,
                "days": dict(m.get("days", {})), "basis": m.get("projects", []), "custom_days": False, "quote": quote}

    def create(self, brief: str, client: str, title: str = "", contact: str = "") -> Tuple[Optional[dict], str]:
        brief = (brief or "").strip()
        client = (client or "").strip()[:120]
        if len(brief) < 40:
            return None, "Paste the client's brief, call notes or transcript (at least a few sentences)."
        if not client:
            return None, "Add the client's name."
        if not self.lib.deliverables:
            return None, "Your deliverable library is empty. Import deliverables.csv, rate_card.csv and past projects first."
        mode, raw, by_claude, notes = self.ai_mode(), None, False, []
        if mode == "live":
            try:
                raw = ai.run_draft(self._engine(), brief, client, self.lib, self.guard)
                problems = ai.draft_problems(raw, brief, self.lib)
                if problems:
                    notes.append("Claude's draft failed the checks twice (" + problems[0] + "), so the keyword draft is shown.")
                    raw = None
                else:
                    by_claude = True
            except Exception as exc:
                notes.append(f"Claude could not be reached ({type(exc).__name__}); the keyword draft is shown.")
        elif mode == "saved":
            self.guard.scan(f"brief {client}", brief)
            cand = self.saved().get("drafts", {}).get(brief_key(brief))
            if cand and not ai.draft_problems(cand, brief, self.lib):
                raw, by_claude = cand, True
            elif not cand:
                notes.append("This demo has a saved Claude draft for the Copperline Fitness brief only; this one used the keyword draft.")
        if raw is None:
            raw = ai.fallback_draft(brief, client, self.lib)
        flags = ai.GuardLog()
        flags.scan("brief", brief)
        if flags.injection_flags:
            notes.append("The brief contains text that looks like instructions to an AI (" + flags.injection_flags[0][1] + "). It was treated as data only.")
        scope = [x for x in (self.scope_item(d["id"], d.get("tier", 1), d.get("quote", "")) for d in raw.get("deliverables", [])) if x]
        order = {d.id: n for n, d in enumerate(self.lib.deliverables)}
        scope.sort(key=lambda x: order.get(x["id"], 99))
        for x in scope:
            if not x["days"]:
                notes.append(f"{x['name']}: none of your past projects included it, so enter its days by hand.")
        pid = "P-" + uuid.uuid4().hex[:16]
        b = raw.get("budget") or {}
        now = datetime.now(timezone.utc).isoformat() if not self.demo else self.s.now.isoformat()
        p = {"id": pid, "title": (title or "").strip()[:160] or f"Proposal for {client}", "client": client, "contact": (contact or "").strip()[:200],
             "status": "draft", "created": now, "updated": now, "brief": brief, "by_claude": by_claude, "notes": notes,
             "goals": raw.get("goals", []), "scope": scope, "budget_low": float(b.get("low") or 0), "budget_high": float(b.get("high") or 0),
             "budget_quote": b.get("quote", ""), "deadline": ai.resolve_deadline(raw.get("deadline") or {}, self.today()),
             "deadline_quote": (raw.get("deadline") or {}).get("quote", ""), "chosen": 0,
             "sections": {"summary": raw.get("summary", ""), "approach": raw.get("approach", ""),
                          "assumptions": "\n".join(f"- {a}" for a in raw.get("assumptions", [])), "terms": DEFAULT_TERMS}}
        with self.lock:
            self.proposals[pid] = p
            self.save()
        self.write_latest()
        return self.view(pid), ""

    # ------------------------------------------------------------------ edit

    def update(self, pid: str, patch: dict) -> Tuple[bool, str]:
        with self.lock:
            p = copy.deepcopy(self.proposals.get(pid))
            if p is None:
                return False, "unknown proposal"
            for k in ("title", "client", "contact"):
                if isinstance(patch.get(k), str):
                    p[k] = patch[k].strip()[:200]
            if patch.get("status") is not None:
                if patch["status"] not in STATUSES:
                    return False, f"status must be one of {', '.join(STATUSES)}"
                p["status"] = patch["status"]
            if isinstance(patch.get("sections"), dict):
                for k, v in patch["sections"].items():
                    if k in SECTIONS and isinstance(v, str):
                        p["sections"][k] = v[:8000]
            if "chosen" in patch:
                if patch["chosen"] not in (0, 1, 2, 3):
                    return False, "chosen must be 0 (none), 1, 2 or 3"
                p["chosen"] = patch["chosen"]
            for k in ("budget_low", "budget_high"):
                if k in patch:
                    if type(patch[k]) not in (int, float) or not math.isfinite(patch[k]) or patch[k] < 0:
                        return False, f"{k} must be a positive number"
                    p[k] = float(patch[k])
            if "deadline" in patch:
                try:
                    p["deadline"] = date.fromisoformat(patch["deadline"]).isoformat() if patch["deadline"] else ""
                except (TypeError, ValueError):
                    return False, "deadline must be YYYY-MM-DD"
            if isinstance(patch.get("scope"), list):
                by = {x["id"]: x for x in p["scope"]}
                for ch in patch["scope"]:
                    if not isinstance(ch, dict):
                        return False, "scope entries must be objects"
                    x = by.get(ch.get("id"))
                    if x is None and ch.get("add"):
                        if ch.get("tier", 2) not in (1, 2, 3):
                            return False, "tier must be 1, 2 or 3"
                        x = self.scope_item(ch["id"], ch.get("tier", 2))
                        if x is None:
                            return False, f"'{ch.get('id')}' is not in the library"
                        p["scope"].append(x)
                        by[x["id"]] = x
                    if x is None:
                        return False, f"'{ch.get('id')}' is not in this proposal"
                    if "tier" in ch:
                        if ch["tier"] not in (1, 2, 3):
                            return False, "tier must be 1, 2 or 3"
                        x["tier"] = ch["tier"]
                    if "included" in ch:
                        x["included"] = bool(ch["included"])
                    if isinstance(ch.get("days"), dict):
                        days = {}
                        for role, d in ch["days"].items():
                            if role not in {r.name for r in self.lib.roles} or type(d) not in (int, float) or not math.isfinite(d) or d < 0 or d > 500:
                                return False, f"days for '{role}' must be a number between 0 and 500 for a role on the rate card"
                            if d:
                                days[role] = float(d)
                        x["days"], x["custom_days"] = days, True
                    if ch.get("reset_days"):
                        x["days"], x["custom_days"] = dict(self.med.get(x["id"], {}).get("days", {})), False
            p["updated"] = datetime.now(timezone.utc).isoformat()
            self.proposals[pid] = p
            self.save()
        self.write_latest()
        return True, "saved"

    def delete(self, pid: str) -> bool:
        with self.lock:
            if pid not in self.proposals:
                return False
            del self.proposals[pid]
            self.save()
        return True

    # ------------------------------------------------------------------ views

    def view(self, pid: str) -> Optional[dict]:
        p = self.proposals.get(pid)
        if p is None:
            return None
        pr = price(p, self.lib, self.s, self.today())
        return {"proposal": p, "pricing": pr, "agency": self.s.agency, "prepared_by": self.s.user_name, "symbol": self.s.symbol,
                "today": self.today().isoformat(), "library": [{"id": d.id, "name": d.name, "phase": d.phase, "tier": d.tier,
                                                                "priced": d.id in self.med} for d in self.lib.deliverables],
                "roles": [r.name for r in self.lib.roles]}

    def listing(self) -> List[dict]:
        out = []
        for p in self.proposals.values():
            pr = price(p, self.lib, self.s, self.today())
            rec = next((o for o in pr["options"] if o["level"] == (p.get("chosen") or pr["recommended"])), None)
            out.append({"id": p["id"], "title": p["title"], "client": p["client"], "status": p["status"], "updated": p["updated"], "created": p["created"],
                        "value": rec["price"] if rec else 0, "option": rec["name"] if rec else "", "options": len(pr["options"]), "by_claude": p.get("by_claude", False),
                        "end": rec["end"] if rec else ""})
        return sorted(out, key=lambda x: x["updated"], reverse=True)

    def basis(self) -> dict:
        from .pricing import contingency
        pct, why, rows = contingency(self.lib, self.s)
        return {"deliverables": [{"id": d.id, "name": d.name, "phase": d.phase, "tier": d.tier, "days": self.med.get(d.id, {}).get("days", {}),
                                  "projects": self.med.get(d.id, {}).get("projects", [])} for d in self.lib.deliverables],
                "roles": [{"role": r.name, "rate": r.rate, "cost": r.cost, "people": r.people} for r in self.lib.roles],
                "contingency_pct": pct, "contingency_why": why, "past": rows, "management_pct": self.s.management_pct}

    def status(self) -> dict:
        return {"tool": "Proposal Studio", "demo": self.demo, "ai": self.ai_mode(), "agency": self.s.agency, "ready": self.ready, "notes": self.notes,
                "today": self.today().isoformat(), "library_size": len(self.lib.deliverables), "past_projects": len(self.lib.past),
                "injection_flags": len(self.guard.injection_flags), "usage": self.engine.telemetry.summary() if self.engine else None,
                "demo_brief": (DEMO_DIR / "briefs" / "copperline.txt").read_text(encoding="utf-8") if self.demo else "",
                "templates": sorted(p.name for p in (TOOL_DIR / "templates").glob("*.csv"))}

    # ------------------------------------------------------------------ import

    def import_files(self, files: Dict[str, str]) -> Tuple[bool, str]:
        if self.demo:
            return False, "The demo's library is read-only. Run python3 run.py (without --demo) to import your own."
        bad = [k for k in files if k not in LIBRARY_FILES]
        if bad:
            return False, "Unknown file(s): " + ", ".join(bad) + ". Use the template names."
        if not files:
            return False, "Choose library files first."
        if "library.json" in files and len(files) > 1:
            return False, "Choose either library.json or CSV files, not both."
        folder = self.s.data_folder
        if folder.is_symlink() or any((folder / name).is_symlink() for name in LIBRARY_FILES):
            return False, "Library paths must not be symlinks."
        try:
            with tempfile.TemporaryDirectory(prefix="proposal-import-") as tmp:
                candidate = Path(tmp)
                # CSV and JSON are explicit alternative snapshot modes.
                for name in LIBRARY_FILES:
                    old = folder / name
                    if name != "library.json" and old.is_file():
                        (candidate / name).write_bytes(old.read_bytes())
                for name, text in files.items():
                    if name.endswith(".csv"):
                        rows = read_csv_text(text)
                        need = {"deliverables.csv": {"id", "name"}, "rate_card.csv": {"role", "day_rate"},
                                "past_projects.csv": {"project", "estimated_days"},
                                "past_items.csv": {"project", "deliverable_id", "role", "actual_days"}}[name]
                        import csv, io
                        header = next(csv.reader(io.StringIO(text.lstrip("\ufeff"))), [])
                        if not need <= {k.strip().lower() for k in header}:
                            raise ValueError(name + " is missing required columns")
                        numeric = {"tier", "day_rate", "cost_per_day", "people", "estimated_days", "actual_days"}
                        for row in rows:
                            for key in numeric & row.keys():
                                if row[key] and (not math.isfinite(float(row[key])) or float(row[key]) < 0):
                                    raise ValueError("Numbers must be finite and non-negative")
                    (candidate / name).write_text(text, encoding="utf-8")
                lib = library_from_folder(candidate)
                if len({d.id for d in lib.deliverables}) != len(lib.deliverables):
                    raise ValueError("Deliverable IDs must be unique")
                if len({r.name for r in lib.roles}) != len(lib.roles):
                    raise ValueError("Role names must be unique")
                if any(d.tier not in (1, 2, 3) for d in lib.deliverables):
                    raise ValueError("Tiers must be 1, 2 or 3")
                if any(r.people < 1 or not math.isfinite(r.rate) or r.rate < 0 or (r.cost is not None and (not math.isfinite(r.cost) or r.cost < 0)) for r in lib.roles):
                    raise ValueError("Roles need positive people and non-negative rates")
                if any(not math.isfinite(proj.estimated) or proj.estimated < 0 or any(not math.isfinite(v) or v < 0 for days in proj.items.values() for v in days.values()) for proj in lib.past):
                    raise ValueError("History must have finite non-negative days")
                if any(role not in {r.name for r in lib.roles} for proj in lib.past for days in proj.items.values() for role in days):
                    raise ValueError("Historical roles must exist in the rate card")
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            return False, "Invalid library: " + str(exc)[:160]
        with self.lock:
            folder.mkdir(parents=True, exist_ok=True)
            for name, text in files.items():
                (folder / name).write_bytes(text.encode("utf-8"))
            if "library.json" not in files and (folder / "library.json").exists():
                (folder / "library.json").unlink()
        self.refresh()
        return True, f"Saved {len(files)} file(s): {len(self.lib.deliverables)} deliverables, {len(self.lib.past)} past projects."

    def write_latest(self) -> Path:
        data = {"tool": "proposal-studio", "generated_at": datetime.now(timezone.utc).isoformat(), "demo": self.demo, "ai": self.ai_mode(),
                "proposals": self.listing(), "library_size": len(self.lib.deliverables), "past_projects": len(self.lib.past),
                "claude_usage": self.engine.telemetry.summary() if self.engine else None, "injection_flags": len(self.guard.injection_flags)}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / "latest.json"
        path.write_bytes(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
        return path


def load_env_safe() -> Dict[str, str]:
    from .env import load_env

    return load_env([TOOL_DIR, TOOL_DIR.parent])
