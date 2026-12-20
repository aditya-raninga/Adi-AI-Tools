"""Incident Command's engine: loads the team, services and incidents, reads alerts and each incident's Slack channel (read-only),
builds timelines, metrics, drafts, postmortems and status pages, keeps your changes (status, roles, severity, notes, published
updates, action items) in a local state file, and serves the web app's API.

Nothing here posts, pages, emails or changes anything outside this computer. Drafts and status-page updates are previews."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import ai, core, sources
from .claude_engine import Engine, GuardLog
from .config import APP_NAME, DEMO_DIR, DEMO_NOW, MODEL_PRICES, Settings, demo_settings, load_settings, output_dir

KEY = "ANTHROPIC_API_KEY"


def anthropic_installed() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("anthropic") is not None
    except Exception:
        return False


def write_private(path: Path, text: str) -> None:
    """Replace a complete file atomically, without following a destination symlink."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("Choose a local output folder and regular files.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text.encode("utf-8"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def validate_workspace(ws: dict, declared: list) -> dict:
    if not isinstance(ws, dict) or not isinstance(ws.get("client_contacts", {}), dict):
        raise ValueError("Check the workspace and client contacts.")
    ws.setdefault("client_contacts", {})
    if any(not isinstance(v, str) for v in ws["client_contacts"].values()):
        raise ValueError("Contact names must be text.")
    for group in ("services", "team", "incidents", "oncall"):
        rows = ws.setdefault(group, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("Expected a list of records for " + group)
        if group == "incidents":
            rows.extend(dict(i) for i in declared)
        if group != "oncall":
            ids = [r.get("id") for r in rows]
            if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
                raise ValueError("Missing or duplicate ID in " + group)
    for group, fields in (("services", ("name", "client")), ("team", ("name",)), ("oncall", ("from", "to", "role", "person"))):
        if any(not isinstance(r.get(k), str) or not r[k].strip() for r in ws[group] for k in fields):
            raise ValueError("Missing required fields in " + group)
    services = {s["id"]: s["client"] for s in ws["services"]}
    for i in ws["incidents"]:
        if not re.fullmatch(r"INC-[0-9]{1,16}", i["id"]) or i.get("status") not in core.STATUSES or i.get("severity") not in core.SEVERITIES:
            raise ValueError("Check incident ID, status and severity.")
        if (not isinstance(i.get("title"), str) or not i["title"].strip() or i.get("impact") not in core.IMPACTS
                or not isinstance(i.get("users_affected"), str) or not isinstance(i.get("roles", {}), dict)
                or not isinstance(i.get("channel", ""), str) or not isinstance(i.get("also", []), list)
                or any(not isinstance(x, str) for x in i.get("roles", {}).values())
                or i.get("service") not in services or any(services.get(x) != services[i["service"]] for x in i.get("also", []))):
            raise ValueError("Check incident fields and use services from one client.")
        i["declared"] = core.iso(core.parse(i["declared"]))
        if i["status"] == "Resolved":
            i["resolved"] = core.iso(core.parse(i["resolved"]))
            if i["resolved"] < i["declared"]:
                raise ValueError("Resolution precedes declaration.")
    return ws


class App:
    def __init__(self, demo: bool = False, no_ai: bool = False, env: Optional[dict] = None, settings_path: Optional[Path] = None,
                 out_dir: Optional[Path] = None, client=None):
        self.demo, self.no_ai, self.env, self.client = demo, no_ai, {} if demo else dict(env or {}), client
        self.s: Settings = demo_settings() if demo else load_settings(settings_path or Path("settings.ini"))
        self.port = self.s.port
        self.out_dir = Path(out_dir) if out_dir else output_dir()
        self.files_dir = self.out_dir / ("demo-files" if demo else "files")
        self.latest_path = self.out_dir / ("latest-demo.json" if demo else "latest.json")
        self.state_path = self.out_dir / ("state-demo.json" if demo else "state.json")
        self.state = self._load_state()
        self.ws: dict = {"team": [], "services": [], "incidents": [], "oncall": [], "client_contacts": {}}
        self.alerts: List[dict] = []
        self.slack: Dict[str, List[dict]] = {}
        self.warnings: List[str] = []
        self.guard = GuardLog()
        self.engine: Optional[Engine] = None
        self.saved: dict = {}
        self.ai_cache: Dict[str, dict] = {}
        self.lock = threading.RLock()
        self.generated_at = ""

    # ------------------------------------------------------------------ setup

    def now(self) -> datetime:
        return DEMO_NOW if self.demo else datetime.now(timezone.utc)

    def ai_mode(self) -> str:
        if self.no_ai:
            return "off"
        if self.client is not None or self.env.get(KEY):
            return "live"
        return "saved" if self.demo else "off"

    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.env.get(KEY, "test"), self.s.model, MODEL_PRICES, cache_dir=self.out_dir / ".claude_cache", client=self.client)
        return self.engine

    def _load_state(self) -> dict:
        if not self.state_path.exists():
            return {}
        data = json.loads(self.state_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("declared", []), list):
            raise ValueError("Invalid saved state. Restore it from a backup before continuing.")
        return data

    def _save(self) -> None:
        write_private(self.state_path, json.dumps(self.state, indent=1, ensure_ascii=False))
        self.ai_cache.clear()

    def check_lines(self) -> List[Tuple[bool, str]]:
        out = [(self.s.workspace_file.is_file(), f"Team and incidents file: {self.s.workspace_file.name}" if self.s.workspace_file.is_file()
                else "No my_data/incidents.json yet. Copy templates/incidents_template.json (or try --demo).")]
        out.append((self.s.alerts_file.is_file(), f"Alerts: {self.s.alerts_file.name}" if self.s.alerts_file.is_file() else
                    "No alerts file. Export alerts as CSV (templates/alerts_template.csv) to my_data/alerts.csv."))
        if self.s.slack_channels:
            out.append((bool(self.env.get("SLACK_TOKEN")), "Slack (read-only): " + self.s.slack_channels + ("" if self.env.get("SLACK_TOKEN") else ", but SLACK_TOKEN is missing from .env")))
        return out

    def refresh(self) -> None:
        with self.lock:
            self.warnings, self.guard, self.ai_cache = [], GuardLog(), {}
            self.generated_at = ""
            try:
                data = json.loads(self.s.workspace_file.read_text(encoding="utf-8"))
                self.ws = validate_workspace(data, self.state.get("declared", []))
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                self.warnings.append(f"Check {self.s.workspace_file.name} against the template ({type(exc).__name__}). Saved data kept.")
                self.ws = {"services": [], "incidents": [], "team": [], "oncall": [], "client_contacts": {}}
                self.alerts, self.slack = [], {}
                return
            try:
                self.alerts = sources.load_alerts(self.s.alerts_file)
            except (OSError, ValueError) as exc:
                self.alerts = []
                self.warnings.append(f"Could not read the alerts file: {exc}")
            if self.demo:
                self.slack = sources.slack_fixture(DEMO_DIR / "fixtures" / "slack.json")
                self.saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8")).get("drafts", {})
            else:
                self.slack = {}
                for inc_id, ch in sources.parse_map(self.s.slack_channels).items():
                    try:
                        self.slack[ch] = sources.slack_channel(self.env.get("SLACK_TOKEN", ""), ch)
                    except (sources.SourceError, TimeoutError, ValueError, OSError) as exc:
                        self.warnings.append(f"Could not read the Slack channel for {inc_id} ({type(exc).__name__}).")
                    for inc in self.ws["incidents"]:
                        if inc["id"] == inc_id:
                            inc["channel"] = ch
            for ch, msgs in self.slack.items():
                for m in msgs:
                    for hit in self.guard.scan(f"Slack {ch} ({m['who']})", m["text"]):
                        m.setdefault("flags", []).append(hit)
            self.generated_at = core.iso(datetime.now(timezone.utc))
            self.write_latest()

    # ------------------------------------------------------------------ one incident

    def services(self) -> Dict[str, dict]:
        return {s["id"]: s for s in self.ws["services"]}

    def team(self) -> Dict[str, dict]:
        return {t["id"]: t for t in self.ws["team"]}

    def incident(self, iid: str) -> Optional[dict]:
        base = next((i for i in self.ws["incidents"] if i["id"] == iid), None)
        if base is None:
            return None
        inc = dict(base)
        o = self.state.get("overrides", {}).get(iid, {})
        inc["roles"] = dict(base.get("roles", {}), **o.get("roles", {}))
        for k in ("status", "severity", "resolved"):
            if k in o:
                inc[k] = o[k]
        if inc["status"] != "Resolved":
            inc.pop("resolved", None)
        return inc

    def build(self, iid: str) -> Optional[dict]:
        inc = self.incident(iid)
        if inc is None:
            return None
        slack = self.slack.get(inc.get("channel", ""), [])
        flagged = [m["text"] for m in slack if m.get("flags")]
        ev = core.timeline(inc, self.alerts, slack, self.state.get("notes", {}).get(iid, []), self.state.get("status_log", {}).get(iid, []), flagged)
        met = core.metrics(inc, ev, self.now())
        svc = self.services()
        team = self.team()
        contact = self.ws["client_contacts"].get(svc.get(inc["service"], {}).get("client", ""), "")
        comms = team.get(inc["roles"].get("comms", ""), {}).get("name", "The delivery team")
        drafts = core.drafts(inc, svc, ev, met, contact, comms, self.s.agency or self.ws.get("agency") or "the team", self.now())
        pm = core.postmortem(inc, svc, ev, met, team, self.state.get("actions", {}).get(iid, []), self.state.get("actions_done", {}))
        return {"inc": inc, "ev": ev, "met": met, "drafts": drafts, "pm": pm, "flagged": flagged}

    def claude_parts(self, b: dict) -> dict:
        """Claude's drafts and summary for this incident (saved in the demo, live with a key), checked; {} if none pass."""
        inc = b["inc"]
        key = json.dumps([inc, b["met"], b["drafts"], b["ev"]], sort_keys=True)
        if key in self.ai_cache:
            return self.ai_cache[key]
        out: dict = {}
        mode = self.ai_mode()
        known = ai.facts_text(inc, b["met"], b["pm"], b["drafts"]) + "\n" + ai.timeline_text(b["ev"])
        if mode == "saved":
            changed = any(self.state.get(k, {}).get(inc["id"]) for k in ("overrides", "notes"))
            sv = {} if changed else self.saved.get(inc["id"], {})
            if sv.get("client_update") and sv.get("status") == inc["status"] and not ai.problems([sv["client_update"], sv["internal_update"]], inc, known):
                out.update(client_update=sv["client_update"], internal_update=sv["internal_update"], by="saved")
            if sv.get("summary") and inc["status"] == "Resolved" and not ai.problems([sv["summary"]], inc, known):
                out["summary"] = sv["summary"]
        elif mode == "live":
            try:
                raw, bad = ai.rewrite(self._engine(), inc, b["met"], b["ev"], b["pm"], b["drafts"])
                if raw:
                    out.update(client_update=raw["client_update"], internal_update=raw["internal_update"], by="claude")
                else:
                    out["note"] = "Claude's drafts failed the checks (" + "; ".join(bad[:2]) + "), so the template drafts are shown."
                if inc["status"] == "Resolved":
                    s = ai.summarise(self._engine(), inc, b["met"], b["ev"], b["pm"], b["drafts"])
                    if s:
                        out["summary"] = s
            except Exception as exc:
                out["note"] = f"Claude unavailable ({type(exc).__name__}); template drafts shown."
        self.ai_cache[key] = out
        return out

    def detail(self, iid: str) -> Optional[dict]:
        b = self.build(iid)
        if b is None:
            return None
        inc, team, svc = b["inc"], self.team(), self.services()
        cl = self.claude_parts(b)
        d = dict(b["drafts"])
        d["by"] = "template"
        if cl.get("client_update"):
            d.update(client_update=cl["client_update"], internal_update=cl["internal_update"], by=cl["by"])
        pm = dict(b["pm"])
        if cl.get("summary"):
            pm["narrative"] = cl["summary"]
        s = svc.get(inc["service"], {})
        return {**self.row(inc, b), "title": inc["title"], "impact": inc["impact"], "users_affected": inc["users_affected"],
                "roles": [{"role": r, "label": core.ROLES[r], "person": inc["roles"].get(r, ""), "name": team.get(inc["roles"].get(r, ""), {}).get("name", "")}
                          for r in core.ROLES],
                "timeline": b["ev"], "metrics": b["met"], "drafts": d, "ai_note": cl.get("note", ""), "postmortem": pm,
                "suggested_severity": core.suggest_severity(inc["impact"], s.get("tier", 2)),
                "published": self.state.get("published", {}).get(iid, []), "flagged": b["flagged"],
                "contact": self.ws["client_contacts"].get(s.get("client", ""), "")}

    def row(self, inc: dict, b: Optional[dict] = None) -> dict:
        b = b or self.build(inc["id"])
        s = self.services().get(inc["service"], {})
        team = self.team()
        return {"id": inc["id"], "title": inc["title"], "severity": inc["severity"], "status": inc["status"], "service": s.get("name", inc["service"]),
                "client": s.get("client", ""), "declared": inc["declared"], "resolved": inc.get("resolved"), "duration": b["met"]["duration"],
                "tta": b["met"]["tta"], "ttr": b["met"]["ttr"], "commander": team.get(inc["roles"].get("commander", ""), {}).get("name", ""),
                "events": len(b["ev"]), "open_actions": sum(1 for a in b["pm"]["actions"] if not a["done"])}

    # ------------------------------------------------------------------ lists

    def incidents(self) -> dict:
        rows = [self.row(i) for i in (self.incident(x["id"]) for x in self.ws["incidents"])]
        rows.sort(key=lambda r: (r["status"] == "Resolved", r["severity"], r["declared"]), reverse=False)
        active = [r for r in rows if r["status"] != "Resolved"]
        recent = [r for r in rows if r["status"] == "Resolved" and core.parse(r["declared"]) > self.now() - timedelta(days=90)]
        avg = lambda xs: int(round(sum(xs) / len(xs))) if xs else None
        return {"incidents": rows, "kpis": {"active": len(active), "sev1_active": sum(1 for r in active if r["severity"] == "SEV1"),
                                           "mtta": avg([r["tta"] for r in rows if r["tta"] is not None]),
                                           "mttr": avg([r["ttr"] for r in recent if r["ttr"] is not None]), "resolved_90d": len(recent),
                                           "open_actions": sum(r["open_actions"] for r in rows)}}

    def oncall(self) -> dict:
        team = self.team()
        today = self.now().date().isoformat()
        rows = [dict(o, name=team.get(o["person"], {}).get("name", o["person"]), role_title=team.get(o["person"], {}).get("role", ""),
                     current=o["from"] <= today <= o["to"]) for o in self.ws["oncall"]]
        return {"today": today, "rotation": rows, "team": self.ws["team"]}

    def statuspage(self, client: str) -> Optional[dict]:
        svcs = [s for s in self.ws["services"] if s["client"] == client]
        if not svcs:
            return None
        incs = [self.incident(x["id"]) for x in self.ws["incidents"]]
        mine = [i for i in incs if i["impact"] != "internal" and {i["service"], *i.get("also", [])} & {s["id"] for s in svcs}]
        comps = []
        for s in svcs:
            hit = [i for i in mine if i["status"] != "Resolved" and s["id"] in {i["service"], *i.get("also", [])}]
            state = "operational" if not hit else ("major_outage" if any(i["impact"] == "customer-facing outage" for i in hit) else "degraded")
            days = []
            for k in range(29, -1, -1):
                d0 = (self.now() - timedelta(days=k)).replace(hour=0, minute=0, second=0, microsecond=0)
                d1 = d0 + timedelta(days=1)
                worst = ""
                for i in mine:
                    if s["id"] not in {i["service"], *i.get("also", [])}:
                        continue
                    a, b = core.parse(i["declared"]), core.parse(i["resolved"]) if i.get("resolved") else self.now()
                    if a < d1 and b >= d0 and i["impact"] != "internal":
                        worst = "o" if i["impact"] == "customer-facing outage" else (worst or "d")
                days.append({"date": d0.date().isoformat(), "state": worst})
            comps.append({"id": s["id"], "name": s["name"], "state": state, "uptime": core.uptime(s["id"], incs, self.now()), "days": days})
        def item(i):
            pubs = self.state.get("published", {}).get(i["id"], [])
            return {"id": i["id"], "title": i["title"], "status": i["status"], "declared": i["declared"], "resolved": i.get("resolved"),
                    "updates": sorted(pubs, key=lambda p: p["at"], reverse=True)}
        active = [item(i) for i in mine if i["status"] != "Resolved"]
        past = [item(i) for i in sorted(mine, key=lambda i: i["declared"], reverse=True) if i["status"] == "Resolved"]
        overall = "major_outage" if any(c["state"] == "major_outage" for c in comps) else "degraded" if any(c["state"] == "degraded" for c in comps) else "operational"
        return {"client": client, "agency": self.ws.get("agency", ""), "overall": overall, "components": comps, "active": active, "past": past,
                "clients": sorted({s["client"] for s in self.ws["services"]})}

    # ------------------------------------------------------------------ actions (local state only)

    def _ov(self, iid: str) -> dict:
        return self.state.setdefault("overrides", {}).setdefault(iid, {})

    def set_status(self, iid: str, status: str) -> bool:
        if status not in core.STATUSES or self.incident(iid) is None:
            return False
        if self.incident(iid)["status"] == status:
            return True
        o = self._ov(iid)
        o["status"] = status
        if status == "Resolved":
            o["resolved"] = core.iso(self.now())
        else:
            o.pop("resolved", None)
        self.state.setdefault("status_log", {}).setdefault(iid, []).append(
            {"id": "S-" + hashlib.sha1(f"{iid}{status}{len(self.state['status_log'].get(iid, []))}".encode()).hexdigest()[:6],
             "at": core.iso(self.now()), "status": status, "who": "You"})
        self._save()
        return True

    def set_severity(self, iid: str, sev: str) -> bool:
        if sev not in core.SEVERITIES or self.incident(iid) is None:
            return False
        self._ov(iid)["severity"] = sev
        self._save()
        return True

    def set_role(self, iid: str, role: str, person: str) -> bool:
        if role not in core.ROLES or (person and person not in self.team()) or self.incident(iid) is None:
            return False
        self._ov(iid).setdefault("roles", {})[role] = person
        self._save()
        return True

    def add_note(self, iid: str, text: str) -> bool:
        text = (text or "").strip()[:2000]
        if not text or self.incident(iid) is None:
            return False
        notes = self.state.setdefault("notes", {}).setdefault(iid, [])
        notes.append({"id": "N-" + hashlib.sha1(f"{iid}{len(notes)}{text}".encode()).hexdigest()[:6], "at": core.iso(self.now()), "text": text, "who": "You"})
        self._save()
        return True

    def publish(self, iid: str, text: str) -> bool:
        inc = self.incident(iid)
        text = (text or "").strip()[:1000]
        if not text or inc is None:
            return False
        self.state.setdefault("published", {}).setdefault(iid, []).append({"at": core.iso(self.now()), "status": inc["status"], "text": text})
        self._save()
        return True

    def add_action(self, iid: str, text: str, owner: str, due: str) -> bool:
        text = (text or "").strip()[:300]
        if not text or self.incident(iid) is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due or ""):
            return False
        try:
            datetime.strptime(due, "%Y-%m-%d")
        except ValueError:
            return False
        acts = self.state.setdefault("actions", {}).setdefault(iid, [])
        acts.append({"id": "A-" + uuid.uuid4().hex, "text": text, "owner": owner or "Unassigned", "due": due, "from": "Added"})
        self._save()
        return True

    def action_done(self, aid: str, done: bool) -> bool:
        if not any(a["id"] == aid for i in self.ws["incidents"] for a in self.build(i["id"])["pm"]["actions"]):
            return False
        self.state.setdefault("actions_done", {})[aid] = bool(done)
        self._save()
        self.write_latest()
        return True

    def declare(self, title: str, service: str, impact: str) -> Tuple[bool, str]:
        svc = self.services().get(service)
        title = (title or "").strip()[:160]
        if not title or svc is None or impact not in core.IMPACTS:
            return False, "title, a known service and an impact are required"
        n = 1 + max([int(re.sub(r"\D", "", i["id"]) or 0) for i in self.ws["incidents"]] or [0])
        team = self.team()
        oc = next((o["person"] for o in self.ws["oncall"] if o["role"] == "Primary on-call" and o["from"] <= self.now().date().isoformat() <= o["to"]), "")
        inc = {"id": f"INC-{n}", "title": title, "service": service, "also": [], "severity": core.suggest_severity(impact, svc.get("tier", 2)),
               "status": "Investigating", "declared": core.iso(self.now()), "channel": "", "impact": impact,
               "users_affected": "To be confirmed", "roles": {"commander": oc if oc in team else "", "tech": oc if oc in team else ""}}
        self.state.setdefault("declared", []).append(inc)
        self._save()
        self.ws["incidents"].append(dict(inc))
        return True, inc["id"]

    def export_postmortem(self, iid: str) -> Optional[str]:
        d = self.detail(iid)
        if d is None:
            return None
        self.files_dir.mkdir(parents=True, exist_ok=True)
        name = f"postmortem-{iid.lower()}" + ("-demo" if self.demo else "") + ".md"
        write_private(self.files_dir / name, core.markdown(d["postmortem"], d["postmortem"].get("narrative", "")))
        return name

    # ------------------------------------------------------------------ status and latest.json

    def status(self) -> dict:
        return {"app": APP_NAME, "demo": self.demo, "ai": self.ai_mode(), "model": self.s.model, "agency": self.s.agency or self.ws.get("agency", ""),
                "now": core.iso(self.now()), "generated_at": self.generated_at, "warnings": self.warnings,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags],
                "clients": sorted({s["client"] for s in self.ws["services"]}), "services": self.ws["services"], "team": self.ws["team"],
                "statuses": core.STATUSES, "severities": core.SEVERITIES, "impacts": list(core.IMPACTS),
                "claude_usage": self.engine.telemetry.summary() if self.engine else None}

    def write_latest(self) -> Path:
        lst = self.incidents()
        data = {"tool": "incident-command", "generated_at": self.generated_at, "demo": self.demo, "ai": self.ai_mode(), "kpis": lst["kpis"],
                "incidents": lst["incidents"],
                "postmortems": {r["id"]: (lambda b: {"summary": b["pm"]["summary"], "root_cause": b["pm"]["root_cause"], "actions": b["pm"]["actions"]})(self.build(r["id"]))
                                for r in lst["incidents"]},
                "claude_usage": self.engine.telemetry.summary() if self.engine else None,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags]}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.latest_path
        write_private(path, json.dumps(data, indent=1, ensure_ascii=False))
        return path

    # ------------------------------------------------------------------ the HTTP API

    def api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        with self.lock:
            return self._api(method, parts, query, body)

    def _api(self, method: str, parts: List[str], query: dict, body: dict) -> Tuple[int, object]:
        route = (method, parts[0] if parts else "", len(parts))
        if route == ("GET", "status", 1):
            return 200, self.status()
        if route == ("GET", "incidents", 1):
            return 200, self.incidents()
        if route == ("POST", "incidents", 1):
            ok, detail = self.declare(str(body.get("title", "")), str(body.get("service", "")), str(body.get("impact", "")))
            if ok:
                self.write_latest()
            return (200, {"ok": True, "id": detail}) if ok else (400, {"error": detail})
        if method == "GET" and parts[:1] == ["incidents"] and len(parts) == 2:
            d = self.detail(parts[1])
            return (200, d) if d else (404, {"error": "no such incident"})
        if method == "POST" and parts[:1] == ["incidents"] and len(parts) == 3:
            iid, action = parts[1], parts[2]
            if self.incident(iid) is None:
                return 404, {"error": "no such incident"}
            ok = {"status": lambda: self.set_status(iid, str(body.get("status", ""))),
                  "severity": lambda: self.set_severity(iid, str(body.get("severity", ""))),
                  "role": lambda: self.set_role(iid, str(body.get("role", "")), str(body.get("person", ""))),
                  "note": lambda: self.add_note(iid, str(body.get("text", ""))),
                  "publish": lambda: self.publish(iid, str(body.get("text", ""))),
                  "action": lambda: self.add_action(iid, str(body.get("text", "")), str(body.get("owner", "")), str(body.get("due", "")))}.get(action)
            if action == "export":
                return 200, {"ok": True, "file": self.export_postmortem(iid)}
            if ok is None:
                return 404, {"error": "unknown action"}
            if not ok():
                return 400, {"error": f"invalid {action}"}
            self.ai_cache = {}
            self.write_latest()
            return 200, {"ok": True, "incident": self.detail(iid)}
        if method == "POST" and parts[:1] == ["actions"] and len(parts) == 3 and parts[2] == "done":
            return (200, {"ok": True}) if self.action_done(parts[1], bool(body.get("done", True))) else (400, {"error": "bad action id"})
        if route == ("GET", "oncall", 1):
            return 200, self.oncall()
        if method == "GET" and parts[:1] == ["statuspage"] and len(parts) == 2:
            p = self.statuspage(parts[1])
            return (200, p) if p else (404, {"error": "no services for that client"})
        return 404, {"error": "unknown API endpoint"}
