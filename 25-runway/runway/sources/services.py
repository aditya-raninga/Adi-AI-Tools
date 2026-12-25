"""Live, read-only connections: Stripe invoices, HubSpot and Pipedrive pipeline, and your own connectors.

They only read. Nothing here can create, change, send or delete anything.
"""
from __future__ import annotations

import importlib.util
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Deal, Expense, Invoice, Notes
from .csvfiles import deals_from_rows, invoices_from_rows, load_expenses_rows, norm, parse_date

UA = "Runway (read-only)"
ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}


def _get(url: str, headers: Dict[str, str]) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA, **headers})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(int(exc.headers.get("Retry-After", "5")) + 1)
                continue
            raise
    return {}


def _unix(ts) -> Optional[date]:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).date() if ts else None


# --------------------------------------------------------------------------- Stripe

def stripe_invoices_from_json(items: List[dict]) -> List[Invoice]:
    out, seen = [], set()
    for inv in items:
        if inv.get("status") not in ("open", "paid") or inv.get("id") in seen:
            continue
        seen.add(inv.get("id"))
        cur = (inv.get("currency") or "").upper()
        div = 1 if cur in ZERO_DECIMAL else 100
        total = (inv.get("total") if inv.get("total") is not None else inv.get("amount_due") or 0) / div
        if total <= 0:
            continue
        left = (inv.get("amount_remaining") or 0) / div
        issued = _unix(inv.get("created"))
        # Card-on-file invoices have no due date: they are charged when issued.
        due = _unix(inv.get("due_date")) or issued
        out.append(Invoice(client=inv.get("customer_name") or inv.get("customer_email") or str(inv.get("customer", "")),
                           number=inv.get("number") or inv.get("id", ""), issued=issued, due=due, amount=total, outstanding=left,
                           paid_on=_unix((inv.get("status_transitions") or {}).get("paid_at")) if left <= 0.005 else None,
                           currency=cur, email=inv.get("customer_email") or "", url=inv.get("hosted_invoice_url") or "",
                           memo=inv.get("description") or "", source="Stripe"))
    return out


def load_stripe(key: Optional[str], since: date, notes: Notes) -> List[Invoice]:
    if not key:
        notes.add("Stripe is switched on in settings.ini, but STRIPE_API_KEY is missing from .env. Use a restricted key with Invoices: Read.")
        return []
    if key.startswith("sk_"):
        notes.add("Your Stripe key is a full secret key. It works, but a restricted key with only 'Invoices: Read' is safer (see HOW_TO_USE.md).")
    headers = {"Authorization": f"Bearer {key}"}
    items: List[dict] = []
    try:
        for params in ({"status": "open"}, {"status": "paid", "created[gte]": str(int(datetime(since.year, since.month, since.day, tzinfo=timezone.utc).timestamp()))}):
            after = None
            for _ in range(200):
                q = {**params, "limit": "100", **({"starting_after": after} if after else {})}
                data = _get("https://api.stripe.com/v1/invoices?" + urllib.parse.urlencode(q), headers)
                batch = data.get("data", [])
                items += batch
                if not data.get("has_more") or not batch:
                    break
                after = batch[-1]["id"]
    except urllib.error.HTTPError as exc:
        notes.add(f"Stripe returned an error ({exc.code}). Check STRIPE_API_KEY and that it can read invoices.")
        return []
    except Exception as exc:
        notes.add(f"Could not read Stripe: {exc}.")
        return []
    return stripe_invoices_from_json(items)


# --------------------------------------------------------------------------- CRM pipeline (best case only)

def hubspot_deals_from_json(items: List[dict]) -> List[Deal]:
    out = []
    for d in items:
        p = d.get("properties") or {}
        if str(p.get("hs_is_closed", "")).lower() == "true":
            continue
        try:
            amount = float(p.get("amount") or 0)
            prob = float(p.get("hs_deal_stage_probability") or 0)
        except ValueError:
            continue
        if amount > 0:
            out.append(Deal(name=p.get("dealname") or "Deal", client=p.get("dealname") or "", amount=amount, close_date=parse_date(p.get("closedate")),
                            probability=max(0.0, min(1.0, prob)), stage=p.get("dealstage") or "", currency=(p.get("deal_currency_code") or "").upper(),
                            source="HubSpot"))
    return out


def load_hubspot(token: Optional[str], notes: Notes) -> List[Deal]:
    if not token:
        notes.add("HubSpot is switched on in settings.ini, but HUBSPOT_TOKEN is missing from .env.")
        return []
    headers = {"Authorization": f"Bearer {token}"}
    props = "dealname,amount,closedate,hs_deal_stage_probability,dealstage,hs_is_closed,deal_currency_code"
    items: List[dict] = []
    after = None
    try:
        for _ in range(100):
            q = {"limit": "100", "properties": props, **({"after": after} if after else {})}
            data = _get("https://api.hubapi.com/crm/v3/objects/deals?" + urllib.parse.urlencode(q), headers)
            items += data.get("results", [])
            after = ((data.get("paging") or {}).get("next") or {}).get("after")
            if not after:
                break
    except urllib.error.HTTPError as exc:
        notes.add(f"HubSpot returned an error ({exc.code}). Check HUBSPOT_TOKEN and that the private app can read deals.")
        return []
    except Exception as exc:
        notes.add(f"Could not read HubSpot: {exc}.")
        return []
    return hubspot_deals_from_json(items)


def pipedrive_deals_from_json(items: List[dict], stage_probability: Dict[int, float]) -> List[Deal]:
    out = []
    for d in items:
        if d.get("status", "open") != "open" or not d.get("value"):
            continue
        prob = d.get("probability")
        prob = float(prob) / 100 if prob is not None else stage_probability.get(d.get("stage_id"), 0.25)
        org = d.get("org_name") or (d["org_id"].get("name", "") if isinstance(d.get("org_id"), dict) else "")
        out.append(Deal(name=d.get("title") or "Deal", client=org or d.get("title") or "",
                        amount=float(d["value"]), close_date=parse_date(d.get("expected_close_date")), probability=max(0.0, min(1.0, prob)),
                        stage=str(d.get("stage_id", "")), currency=(d.get("currency") or "").upper(), source="Pipedrive"))
    return out


def load_pipedrive(token: Optional[str], notes: Notes) -> List[Deal]:
    if not token:
        notes.add("Pipedrive is switched on in settings.ini, but PIPEDRIVE_API_TOKEN is missing from .env.")
        return []
    base = "https://api.pipedrive.com/v1"
    try:
        stages = _get(f"{base}/stages?" + urllib.parse.urlencode({"api_token": token}), {}).get("data") or []
        stage_probability = {s["id"]: float(s.get("deal_probability") or 0) / 100 for s in stages if "id" in s}
        items: List[dict] = []
        start = 0
        for _ in range(100):
            data = _get(f"{base}/deals?" + urllib.parse.urlencode({"status": "open", "start": start, "limit": 500, "api_token": token}), {})
            items += data.get("data") or []
            more = ((data.get("additional_data") or {}).get("pagination") or {})
            if not more.get("more_items_in_collection"):
                break
            start = more.get("next_start", start + 500)
    except urllib.error.HTTPError as exc:
        notes.add(f"Pipedrive returned an error ({exc.code}). Check PIPEDRIVE_API_TOKEN.")
        return []
    except Exception as exc:
        notes.add(f"Could not read Pipedrive: {exc}.")
        return []
    return pipedrive_deals_from_json(items, stage_probability)


# --------------------------------------------------------------------------- your own connectors

def _headers_for(rows: List[dict]) -> Dict[str, str]:
    keys = {}
    for r in rows:
        for k in r:
            keys.setdefault(norm(k), k)
    return keys


def load_custom(names: List[str], folder: Path, since: date, settings, env: Dict[str, str],
                notes: Notes) -> Tuple[List[Invoice], List[Expense], List[Deal]]:
    """Runs connectors/<name>.py. Each may define fetch_invoices, fetch_costs and fetch_deals, returning lists of dicts."""
    invoices: List[Invoice] = []
    costs: List[Expense] = []
    deals: List[Deal] = []
    for name in names:
        path = folder / f"{name}.py"
        if not path.is_file():
            notes.add(f"Custom connector '{name}' was not found in the connectors folder.")
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"connector_{name}", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for fn, kind in (("fetch_invoices", "invoices"), ("fetch_costs", "costs"), ("fetch_deals", "deals")):
                if not hasattr(mod, fn):
                    continue
                rows = [{str(k): ("" if v is None else str(v)) for k, v in r.items()} for r in (getattr(mod, fn)(since, settings) or [])]
                if not rows:
                    continue
                label = f"connector {name}"
                if kind == "invoices":
                    invoices += invoices_from_rows(rows, _headers_for(rows), label, notes)
                elif kind == "costs":
                    costs += load_expenses_rows(rows, _headers_for(rows), label, notes)
                else:
                    deals += deals_from_rows(rows, _headers_for(rows), label, notes)
        except Exception as exc:
            notes.add(f"Custom connector '{name}' failed: {type(exc).__name__}: {exc}.")
    return invoices, costs, deals
