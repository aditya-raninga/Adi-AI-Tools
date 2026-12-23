"""Getting the portfolio in: a CSV with flexible headers (templates/projects_template.csv), the tool's JSON, and an Asana
portfolio (read-only API). Nothing here writes to Asana or any other system."""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
import urllib.request
from datetime import date, datetime
from typing import Dict, List, Optional

COLS = {
    "id": ["id", "project id", "key", "ref"],
    "name": ["project", "name", "project name", "title"],
    "client": ["client", "customer", "account"],
    "sponsor": ["sponsor", "owner", "lead"],
    "goal": ["strategic goal", "goal", "objective", "okr"],
    "stage": ["stage", "type", "pipeline"],
    "status": ["status", "rag", "health"],
    "pct_complete": ["% complete", "percent complete", "pct complete", "progress"],
    "start": ["start", "start date"],
    "end": ["end", "end date", "due", "due date", "finish"],
    "spent": ["budget spent", "spent", "actual cost", "cost to date"],
    "remaining": ["budget remaining", "remaining", "cost to complete", "budget left", "budget"],
    "value": ["expected value", "value", "benefit", "revenue"],
    "fte": ["fte", "people", "headcount", "team size"],
    "odds": ["delivery odds", "confidence", "odds", "probability"],
    "mandatory": ["mandatory", "required", "regulatory"],
    "note": ["sponsor note", "note", "notes", "comment", "update"],
    "urgency": ["urgency", "class of service"],
    "deadline": ["deadline", "fixed date"],
    "penalty": ["penalty", "cost of missing the deadline"],
    "weeks": ["weeks", "duration weeks", "weeks to deliver", "duration"],
}
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d %b %Y", "%b %d, %Y", "%d %B %Y", "%B %d, %Y"]


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", (h or "").lower()).strip()


def parse_date(v) -> Optional[str]:
    t = str(v or "").strip()[:30]
    if not t:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}", t):
        return t[:10]
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(t, f).date().isoformat()
        except ValueError:
            pass
    return None


def money(v) -> Optional[float]:
    t = str(v or "").strip().lower().replace(",", "")
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(k|m)?\b", t)
    if not m:
        return None
    return float(m.group(1)) * {"k": 1e3, "m": 1e6}.get(m.group(2) or "", 1)


def rows_to_projects(rows: List[Dict[str, str]]) -> List[dict]:
    if not rows:
        return []
    lookup = {_norm(h): h for r in rows for h in r.keys() if h}
    m: Dict[str, Optional[str]] = {}
    used = set()
    for key, names in COLS.items():
        hit = next((lookup[_norm(n)] for n in names if _norm(n) in lookup and lookup[_norm(n)] not in used), None)
        m[key] = hit
        if hit:
            used.add(hit)
    if not m["name"]:
        raise ValueError("The file needs a Project or Name column (see templates/projects_template.csv).")
    out = []
    for i, r in enumerate(rows, 1):
        def get(k: str) -> str:
            return str(r.get(m[k]) or "").strip() if m[k] else ""
        if not get("name"):
            continue
        stage = get("stage").lower()
        out.append({"id": get("id") or f"P{i:02d}", "name": get("name"), "client": get("client"), "sponsor": get("sponsor"), "goal": get("goal"),
                    "stage": "proposed" if stage.startswith(("prop", "idea", "pipe", "request")) else "active", "status": get("status"),
                    "pct_complete": money(get("pct_complete")), "start": parse_date(get("start")), "end": parse_date(get("end")),
                    "spent": money(get("spent")) or 0, "remaining": money(get("remaining")), "value": money(get("value")), "fte": money(get("fte")) or 0,
                    "odds": money(get("odds")), "mandatory": get("mandatory").lower().startswith(("y", "true", "required", "legal", "contract")),
                    "mandatory_why": re.sub(r"^\s*(?:y|yes|true)\b[\s:;,.-]*", "", get("mandatory"), flags=re.I) if get("mandatory") else "",
                    "note": get("note")[:600], "urgency": (get("urgency") or "standard").lower(), "deadline": parse_date(get("deadline")),
                    "penalty": money(get("penalty")) or 0, "weeks": money(get("weeks"))})
    return out


def from_csv(text: str) -> List[dict]:
    rows = list(csv.DictReader(io.StringIO((text or "").lstrip("﻿"))))
    if not rows:
        raise ValueError("The CSV file has no rows.")
    return rows_to_projects(rows)


def to_csv(pf, assessed: Dict[str, object], queue_rows: Dict[str, dict], sym: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "project", "client", "stage", "call", "score", "fit", "delivery_odds", "budget_remaining", "risk_adjusted_value", "value_ratio", "fte",
                "cd3", "funded", "reasons"])
    for p in pf.projects:
        a = assessed.get(p.id)
        q = queue_rows.get(p.id, {})
        w.writerow([p.id, p.name, p.client, p.stage, getattr(a, "decision", ""), getattr(a, "score", ""), getattr(a, "fit", ""),
                    f"{a.odds:.2f}" if a else "", p.remaining if p.remaining is not None else "", getattr(a, "risk_value", "") or "",
                    getattr(a, "ratio", "") or "", p.fte, q.get("cd3", ""), ("yes" if q.get("funded") else "no") if q else "", " ".join(getattr(a, "reasons", []) or [])])
    return buf.getvalue()


# ----------------------------------------------------------------------------- Asana portfolio (read-only)

ASANA_STATUS = {"on_track": "On track", "at_risk": "At risk", "off_track": "Off track", "on_hold": "On hold", "complete": "Complete"}


def asana_rows(items: List[dict]) -> List[Dict[str, str]]:
    rows = []
    for it in items:
        if it.get("resource_type", "project") != "project":
            continue
        st = it.get("current_status_update") or {}
        row = {"ID": "", "Project": it.get("name", ""), "Sponsor": (it.get("owner") or {}).get("name", ""), "Start": it.get("start_on") or "",
               "End": it.get("due_on") or "", "Status": ASANA_STATUS.get(st.get("status_type", ""), ""), "Sponsor note": (st.get("text") or "")[:400]}
        for f in it.get("custom_fields") or []:
            if f.get("name") and f.get("display_value") not in (None, ""):
                row[f["name"]] = str(f["display_value"])
        rows.append(row)
    return rows


def fetch_asana(token: str, portfolio: str) -> List[dict]:
    """GET requests only."""
    if not token:
        raise ValueError("Add ASANA_TOKEN to the .env file and [connector:asana] portfolio to settings.ini.")
    m = re.search(r"(\d{8,})", portfolio or "")
    if not m:
        raise ValueError("Set [connector:asana] portfolio in settings.ini to the Asana portfolio link.")
    fields = ("name,owner.name,start_on,due_on,resource_type,current_status_update.status_type,current_status_update.text,"
              "custom_fields.name,custom_fields.display_value")
    items, offset = [], None
    for _ in range(20):
        url = f"https://app.asana.com/api/1.0/portfolios/{m.group(1)}/items?limit=100&opt_fields={urllib.parse.quote(fields)}" + (f"&offset={offset}" if offset else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "Portfolio Command (read-only)"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items += data.get("data", [])
        offset = (data.get("next_page") or {}).get("offset")
        if not offset:
            break
    return items
