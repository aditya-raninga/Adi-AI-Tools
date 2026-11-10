"""HubSpot, read-only: deals (with close-date and stage history), their companies, and recent engagements.

Uses a private app token with read scopes only. Sentinel cannot create, change or delete anything in HubSpot.
"""
from __future__ import annotations

import json
import urllib.error
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Tuple

from ..models import Client, Deal, money, parse_day
from .common import client_by_crm, friendly_http, http_json, query

ID = "hubspot"
NAME = "HubSpot"
FIELDS = [
    {"name": "HUBSPOT_TOKEN", "label": "Private app token", "secret": True,
     "help": "A private app token limited to the read scopes listed here (it starts pat-).",
     "where": "HubSpot > Settings > Integrations > Private Apps > Create a private app > Scopes: tick only the read scopes listed. Copy the token."},
    {"name": "portal_id", "label": "HubSpot account ID (optional)", "secret": False,
     "help": "Used only to build links back to each deal.", "where": "The number in your HubSpot address bar, after /contacts/."},
]
SCOPES = ["crm.objects.deals.read", "crm.objects.companies.read", "crm.objects.owners.read",
          "sales-email-read (optional: recent engagements, for last-activity dates)"]
BASE = "https://api.hubapi.com"
PROPS = ["dealname", "amount", "closedate", "dealstage", "hubspot_owner_id", "createdate", "notes_last_contacted", "notes_last_updated",
         "dealtype", "description"]


def needs() -> str:
    return ""


def _history(entries: List[dict]) -> List[Tuple[str, str]]:
    """HubSpot lists history newest first; returns [(timestamp, value)] oldest first."""
    return sorted(((e.get("timestamp") or "", e.get("value") or "") for e in entries or []), key=lambda x: x[0])


def normalise(data: dict, clients: List[Client]) -> List[Deal]:
    """{"deals", "companies", "owners", "stages", "engagements", "portal_id"} -> Deals."""
    companies = data.get("companies") or {}
    owners = data.get("owners") or {}
    stages = data.get("stages") or {}
    portal = str(data.get("portal_id") or "")
    touched: Dict[str, date] = {}
    for e in data.get("engagements") or []:
        when = parse_day((e.get("engagement") or {}).get("timestamp"))
        for did in (e.get("associations") or {}).get("dealIds") or []:
            if when:
                touched[str(did)] = max(when, touched.get(str(did), when))
    out: List[Deal] = []
    for it in data.get("deals") or []:
        p = it.get("properties") or {}
        comp_ids = [str(a.get("id")) for a in ((it.get("associations") or {}).get("companies") or {}).get("results", [])]
        client = None
        for cid in comp_ids:
            client = client_by_crm(clients, f"HS-{cid}", (companies.get(cid) or {}).get("name", ""))
            if client:
                break
        if client is None:
            continue
        hist = it.get("propertiesWithHistory") or {}
        closes: List[date] = []
        for _, value in _history(hist.get("closedate")):
            d = parse_day(value)
            if d and (not closes or closes[-1] != d):
                closes.append(d)
        current = parse_day(p.get("closedate"))
        if current and (not closes or closes[-1] != current):
            closes.append(current)
        stage_hist = _history(hist.get("dealstage"))
        st = stages.get(p.get("dealstage") or "", {})
        last = [d for d in (parse_day(p.get("notes_last_contacted")), parse_day(p.get("notes_last_updated")), touched.get(str(it.get("id")))) if d]
        status = "won" if st.get("won") else "lost" if st.get("closed") else "open"
        out.append(Deal(
            id=f"hubspot:{it.get('id')}", source="hubspot", client=client.name, name=p.get("dealname") or "Untitled deal",
            stage=st.get("label") or p.get("dealstage") or "", amount=money(p.get("amount")), close_date=current, close_date_history=closes,
            last_activity=max(last) if last else None, owner=owners.get(str(p.get("hubspot_owner_id") or ""), ""),
            url=f"https://app.hubspot.com/contacts/{portal}/record/0-3/{it.get('id')}" if portal else "",
            stage_since=parse_day(stage_hist[-1][0]) if stage_hist else parse_day(p.get("createdate")), status=status,
            kind="renewal" if (p.get("dealtype") or "") == "existingbusiness" else "new", notes=(p.get("description") or "")[:2000]))
    return out


def from_fixture(path: Path, clients: List[Client], since: datetime) -> List[Deal]:
    return normalise(json.loads(path.read_text(encoding="utf-8")), clients)


def _h(cfg: Dict[str, str]) -> Dict[str, str]:
    return {"Authorization": f"Bearer {cfg.get('HUBSPOT_TOKEN', '').strip()}"}


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    if not cfg.get("HUBSPOT_TOKEN", "").strip():
        return False, "Paste your private app token."
    try:
        http_json(f"{BASE}/crm/v3/objects/deals?limit=1", _h(cfg))
    except Exception as exc:
        return False, friendly_http(exc, "HubSpot")
    return True, "Connected to HubSpot (read-only scopes)."


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[Deal]:
    h = _h(cfg)
    stages: Dict[str, dict] = {}
    for pl in http_json(f"{BASE}/crm/v3/pipelines/deals", h).get("results", []):
        for st in pl.get("stages") or []:
            md = st.get("metadata") or {}
            closed = str(md.get("isClosed")).lower() == "true"
            stages[st.get("id")] = {"label": st.get("label", ""), "closed": closed, "won": closed and str(md.get("probability")) in ("1", "1.0")}
    owners: Dict[str, str] = {}
    try:
        for o in http_json(f"{BASE}/crm/v3/owners?limit=500", h).get("results", []):
            owners[str(o.get("id"))] = " ".join(x for x in (o.get("firstName"), o.get("lastName")) if x) or o.get("email", "")
    except urllib.error.HTTPError:
        pass
    deals: List[dict] = []
    after = None
    for _ in range(100):
        page = http_json(f"{BASE}/crm/v3/objects/deals?" + query({"limit": 50, "properties": ",".join(PROPS), "archived": "false",
                                                                   "propertiesWithHistory": "closedate,dealstage", "associations": "companies",
                                                                   "after": after}), h)
        deals += page.get("results", [])
        after = ((page.get("paging") or {}).get("next") or {}).get("after")
        if not after:
            break
    companies: Dict[str, dict] = {}
    ids = sorted({str(a.get("id")) for d in deals for a in ((d.get("associations") or {}).get("companies") or {}).get("results", [])})
    for i in range(0, len(ids), 100):
        body = json.dumps({"inputs": [{"id": x} for x in ids[i:i + 100]], "properties": ["name", "domain"]}).encode()
        res = http_json(f"{BASE}/crm/v3/objects/companies/batch/read", {**h, "Content-Type": "application/json"}, body)  # a batch READ
        for r in res.get("results", []):
            companies[str(r.get("id"))] = r.get("properties") or {}
    engagements: List[dict] = []
    try:
        since_ms = int(since.timestamp() * 1000)
        engagements = http_json(f"{BASE}/engagements/v1/engagements/recent/modified?" + query({"count": 100, "since": since_ms}), h).get("results", [])
    except urllib.error.HTTPError:
        pass  # without the engagements scope, last-activity comes from the deal's own activity dates
    return normalise({"deals": deals, "companies": companies, "owners": owners, "stages": stages, "engagements": engagements,
                      "portal_id": cfg.get("portal_id", "")}, clients)
