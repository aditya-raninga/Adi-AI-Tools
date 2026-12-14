"""Read-only CRM connections: HubSpot (private app token) and Salesforce (browser sign-in with PKCE).

They only read deals, their close-date, stage and forecast-category history, the buyer contacts on them and (HubSpot)
the logged emails and meetings. Nothing here can create, change or delete anything in your CRM: every HubSpot call is a
GET or a batch *read*, and Salesforce gets SOQL SELECT queries only.

The same parsers read the demo's saved HubSpot files, so the demo runs the real connector code.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ..env import save_private
from ..models import Activity, Deal, category_value, history, money, parse_day

UA = "Forecast Truth (read-only)"
HUBSPOT = "https://api.hubapi.com"
SF_VERSION = "v62.0"
REDIRECT_PORT = 8768
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"
HUBSPOT_PROPS = ["dealname", "amount", "closedate", "dealstage", "hubspot_owner_id", "hs_next_step", "createdate", "hs_manual_forecast_category",
                 "hs_deal_stage_probability", "hs_is_closed_won", "hs_is_closed", "notes_last_contacted", "notes_next_activity_date"]
READ_POSTS = ("/batch/read",)  # the only POSTs ever sent to HubSpot are batch reads


def request(url: str, headers: Dict[str, str], body: Optional[bytes] = None) -> dict:
    if body is not None and not (url.endswith(READ_POSTS) or "/services/oauth2/token" in url):
        raise PermissionError("only read requests are allowed")
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET",
                                 headers={"Accept": "application/json", "User-Agent": UA, **headers})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(int(exc.headers.get("Retry-After", "5") or 5) + 1)
                continue
            raise
    return {}


# --------------------------------------------------------------------------- HubSpot parsers


def hubspot_stages(pipelines: List[dict]) -> Dict[str, dict]:
    out = {}
    for pl in pipelines or []:
        for st in pl.get("stages") or []:
            md = st.get("metadata") or {}
            prob = money(md.get("probability")) if md.get("probability") not in (None, "") else None
            out[st.get("id")] = {"label": st.get("label", ""), "probability": prob * 100 if prob is not None and prob <= 1 else prob,
                                 "closed": str(md.get("isClosed")).lower() == "true", "won": prob == 1.0 and str(md.get("isClosed")).lower() == "true"}
    return out


def hubspot_deals(items: List[dict], companies: Dict[str, dict], contacts: Dict[str, str], owners: Dict[str, str],
                  stages: Dict[str, dict], portal: str = "") -> List[Deal]:
    out = []
    for it in items:
        p = it.get("properties") or {}
        st = stages.get(p.get("dealstage") or "", {})
        assoc = it.get("associations") or {}
        comp_ids = [a.get("id") for a in (assoc.get("companies") or {}).get("results", [])]
        cont_ids = [a.get("id") for a in (assoc.get("contacts") or {}).get("results", [])]
        comp = next((companies[c] for c in comp_ids if c in companies), {})
        prob = money(p.get("hs_deal_stage_probability")) if p.get("hs_deal_stage_probability") not in (None, "") else st.get("probability")
        if prob is not None and prob <= 1:
            prob *= 100
        won = str(p.get("hs_is_closed_won")).lower() == "true" or bool(st.get("won"))
        closed = str(p.get("hs_is_closed")).lower() == "true" or bool(st.get("closed"))
        close = parse_day(p.get("closedate"))
        hist = it.get("propertiesWithHistory") or {}
        d = Deal(id=f"HS-{it.get('id')}", name=p.get("dealname") or "Untitled deal", company=comp.get("name") or "",
                 owner=owners.get(str(p.get("hubspot_owner_id") or ""), ""), stage=st.get("label") or p.get("dealstage") or "",
                 amount=money(p.get("amount")), close_date=close, created=parse_day(p.get("createdate")),
                 category=category_value(p.get("hs_manual_forecast_category") or ""), probability=prob,
                 next_step=(p.get("hs_next_step") or "").strip(), next_step_date=parse_day(p.get("notes_next_activity_date")),
                 status="won" if won else "lost" if closed else "open", closed_on=close if closed else None,
                 contacts=sorted({contacts[c] for c in cont_ids if contacts.get(c)}), last_activity=parse_day(p.get("notes_last_contacted")),
                 source="HubSpot", url=f"https://app.hubspot.com/contacts/{portal}/record/0-3/{it.get('id')}" if portal else "")
        d.close_history = history([(parse_day(h.get("timestamp")), parse_day(h.get("value"))) for h in hist.get("closedate") or []])
        d.stage_history = history([(parse_day(h.get("timestamp")), stages.get(h.get("value") or "", {}).get("label") or h.get("value"))
                                   for h in hist.get("dealstage") or []])
        d.category_history = history([(parse_day(h.get("timestamp")), category_value(h.get("value") or ""))
                                      for h in hist.get("hs_manual_forecast_category") or []])
        out.append(d)
    return out


def hubspot_activities(engagements: List[dict], team_domains: List[str]) -> List[Activity]:
    """HubSpot email and meeting objects (with their deal association) -> activities. Inbound emails are the buyer's side."""
    out = []
    for e in engagements:
        p = e.get("properties") or {}
        deals = [a.get("id") for a in ((e.get("associations") or {}).get("deals") or {}).get("results", [])]
        when = p.get("hs_timestamp")
        if not deals or not when:
            continue
        try:
            dt = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if "hs_meeting_title" in p:
            kind, side, who = "meeting", "buyer", p.get("hs_attendee_names") or p.get("hs_meeting_title") or "Meeting"
            subject, text = p.get("hs_meeting_title") or "", re.sub(r"<[^>]+>", " ", p.get("hs_meeting_body") or "").strip()
        else:
            sender = (p.get("hs_email_from_email") or "").lower()
            inbound = p.get("hs_email_direction") == "INCOMING_EMAIL" or (sender and sender.rsplit("@", 1)[-1] not in team_domains)
            kind, side = "email", "buyer" if inbound else "us"
            who = " ".join(x for x in (p.get("hs_email_from_firstname"), p.get("hs_email_from_lastname")) if x) or sender
            subject, text = p.get("hs_email_subject") or "", (p.get("hs_email_text") or "").strip()
        out.append(Activity(id=f"HA-{e.get('id')}", deal=f"HS-{deals[0]}", when=dt, kind=kind, side=side, who=who, text=text[:3000], subject=subject))
    return out


def load_hubspot_saved(folder: Path) -> Tuple[List[Deal], List[Activity]]:
    def j(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))
    deals = hubspot_deals(j("deals.json")["results"], {c["id"]: c["properties"] for c in j("companies.json")["results"]},
                          {c["id"]: c["properties"]["email"].lower() for c in j("contacts.json")["results"]},
                          {str(o["id"]): f"{o['firstName']} {o['lastName']}" for o in j("owners.json")["results"]},
                          hubspot_stages(j("pipelines.json")["results"]))
    return deals, hubspot_activities(j("engagements.json")["results"], j("engagements.json").get("team_domains", []))


def load_hubspot(token: str, notes: List[str], team_domains: List[str]) -> Tuple[List[Deal], List[Activity]]:
    h = {"Authorization": f"Bearer {token}"}
    try:
        stages = hubspot_stages(request(f"{HUBSPOT}/crm/v3/pipelines/deals", h).get("results", []))
        owners: Dict[str, str] = {}
        try:
            for o in request(f"{HUBSPOT}/crm/v3/owners?limit=500", h).get("results", []):
                owners[str(o.get("id"))] = " ".join(x for x in (o.get("firstName"), o.get("lastName")) if x) or o.get("email", "")
        except urllib.error.HTTPError:
            notes.append("HubSpot didn't share deal owners. Add the crm.objects.owners.read scope to see them.")
        items, after = [], None
        for _ in range(100):
            q = {"limit": 50, "properties": ",".join(HUBSPOT_PROPS), "propertiesWithHistory": "closedate,dealstage,hs_manual_forecast_category",
                 "associations": "companies,contacts", "archived": "false"}
            if after:
                q["after"] = after
            page = request(f"{HUBSPOT}/crm/v3/objects/deals?" + urllib.parse.urlencode(q), h)
            items += page.get("results", [])
            after = ((page.get("paging") or {}).get("next") or {}).get("after")
            if not after:
                break
        companies: Dict[str, dict] = {}
        contacts: Dict[str, str] = {}
        for kind, props in (("companies", ["name", "domain"]), ("contacts", ["email"])):
            ids = sorted({a.get("id") for it in items for a in ((it.get("associations") or {}).get(kind) or {}).get("results", []) if a.get("id")})
            for i in range(0, len(ids), 100):
                body = json.dumps({"inputs": [{"id": x} for x in ids[i:i + 100]], "properties": props}).encode()
                try:
                    res = request(f"{HUBSPOT}/crm/v3/objects/{kind}/batch/read", {**h, "Content-Type": "application/json"}, body)
                except urllib.error.HTTPError:
                    notes.append(f"HubSpot didn't share {kind}. Add the crm.objects.{kind}.read scope.")
                    break
                for r in res.get("results", []):
                    if kind == "companies":
                        companies[r.get("id")] = r.get("properties") or {}
                    else:
                        contacts[r.get("id")] = ((r.get("properties") or {}).get("email") or "").lower()
        deals = hubspot_deals(items, companies, contacts, owners, stages)
        acts: List[Activity] = []
        for kind, props in (("emails", "hs_timestamp,hs_email_subject,hs_email_text,hs_email_direction,hs_email_from_email,hs_email_from_firstname,hs_email_from_lastname"),
                            ("meetings", "hs_timestamp,hs_meeting_title,hs_meeting_body")):
            try:
                after, rows = None, []
                for _ in range(40):
                    q = {"limit": 100, "properties": props, "associations": "deals"}
                    if after:
                        q["after"] = after
                    page = request(f"{HUBSPOT}/crm/v3/objects/{kind}?" + urllib.parse.urlencode(q), h)
                    rows += page.get("results", [])
                    after = ((page.get("paging") or {}).get("next") or {}).get("after")
                    if not after:
                        break
                acts += hubspot_activities(rows, team_domains)
            except urllib.error.HTTPError:
                notes.append(f"HubSpot didn't share logged {kind}; buyer silence uses the last-contacted date instead.")
        return deals, acts
    except urllib.error.HTTPError as exc:
        notes.append("HubSpot refused the token. Check HUBSPOT_TOKEN and the app's read scopes." if exc.code in (401, 403)
                     else f"HubSpot stopped part-way through: HTTP {exc.code}")
    except Exception as exc:
        notes.append(f"Could not read HubSpot: {exc}")
    return [], []


def hubspot_test(token: str) -> str:
    request(f"{HUBSPOT}/crm/v3/pipelines/deals", {"Authorization": f"Bearer {token}"})
    return "HubSpot accepted the token (read-only scopes)."


# --------------------------------------------------------------------------- Salesforce

SF_OPPS = ("SELECT Id, Name, Account.Name, Owner.Name, StageName, Amount, Probability, CloseDate, CreatedDate, ForecastCategoryName, "
           "NextStep, LastActivityDate, IsClosed, IsWon FROM Opportunity WHERE IsClosed = false OR CloseDate = LAST_N_DAYS:365")
SF_HISTORY = ("SELECT OpportunityId, Field, OldValue, NewValue, CreatedDate FROM OpportunityFieldHistory "
              "WHERE Field IN ('CloseDate', 'StageName', 'ForecastCategoryName') AND CreatedDate = LAST_N_DAYS:365 ORDER BY CreatedDate")
SF_CONTACTS = "SELECT OpportunityId, Contact.Email FROM OpportunityContactRole"


def salesforce_deals(opps: List[dict], hist_rows: List[dict], roles: List[dict], instance: str = "") -> List[Deal]:
    hist: Dict[Tuple[str, str], list] = {}
    for h in hist_rows or []:
        key = (h.get("OpportunityId"), h.get("Field"))
        when = parse_day(h.get("CreatedDate"))
        lst = hist.setdefault(key, [])
        parse = parse_day if h.get("Field") == "CloseDate" else (lambda x: x)
        if when and h.get("OldValue") and not lst:
            lst.append((when, parse(h.get("OldValue"))))
        if when and h.get("NewValue"):
            lst.append((when, parse(h.get("NewValue"))))
    emails: Dict[str, set] = {}
    for r in roles or []:
        e = ((r.get("Contact") or {}).get("Email") or "").lower()
        if e:
            emails.setdefault(r.get("OpportunityId"), set()).add(e)
    out = []
    for o in opps or []:
        oid = o.get("Id")
        status = "won" if o.get("IsWon") else "lost" if o.get("IsClosed") else "open"
        d = Deal(id=f"SF-{oid}", name=o.get("Name") or "Untitled opportunity", company=(o.get("Account") or {}).get("Name") or "",
                 owner=(o.get("Owner") or {}).get("Name", ""), stage=o.get("StageName", ""), probability=o.get("Probability"),
                 amount=money(o.get("Amount")), close_date=parse_day(o.get("CloseDate")), created=parse_day(o.get("CreatedDate")),
                 category=category_value(o.get("ForecastCategoryName") or ""), next_step=(o.get("NextStep") or "").strip(), status=status,
                 closed_on=parse_day(o.get("CloseDate")) if status != "open" else None, last_activity=parse_day(o.get("LastActivityDate")),
                 contacts=sorted(emails.get(oid, set())), source="Salesforce", url=f"{instance}/lightning/r/Opportunity/{oid}/view" if instance else "")
        d.close_history = history(hist.get((oid, "CloseDate"), []))
        d.stage_history = history(hist.get((oid, "StageName"), []))
        d.category_history = history([(w, category_value(v)) for w, v in hist.get((oid, "ForecastCategoryName"), [])])
        out.append(d)
    return out


def pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def _sf_token(login: str, form: Dict[str, str]) -> dict:
    return request(f"{login}/services/oauth2/token", {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())


def salesforce_authorize_url(client_id: str, login: str, challenge: str, state: str) -> str:
    return f"{login}/services/oauth2/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI, "scope": "api refresh_token", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def salesforce_sign_in(client_id: str, login: str, token_file: Path, done: Callable[[bool, str], None], open_browser: bool = True) -> str:
    """Starts the one-time browser sign-in (PKCE S256) and returns the URL. A local callback server waits up to 5 minutes."""
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    url = salesforce_authorize_url(client_id, login, challenge, state)
    result: Dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if q.get("state") == state:
                result.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<p style='font-family:sans-serif'>Salesforce connected (read-only). You can close this tab.</p>")

        def log_message(self, *args):
            pass

    def wait():
        try:
            srv = http.server.HTTPServer(("localhost", REDIRECT_PORT), Handler)
        except OSError:
            done(False, f"Port {REDIRECT_PORT} is busy, so the sign-in could not finish.")
            return
        srv.timeout = 300
        srv.handle_request()
        srv.server_close()
        if "code" not in result:
            done(False, "The Salesforce sign-in was not completed.")
            return
        try:
            tok = _sf_token(login, {"grant_type": "authorization_code", "code": result["code"], "client_id": client_id,
                                    "redirect_uri": REDIRECT_URI, "code_verifier": verifier})
            save_private(token_file, json.dumps(tok))
            done(True, "Salesforce connected.")
        except Exception as exc:
            done(False, f"Salesforce did not issue a token: {exc}")

    threading.Thread(target=wait, daemon=True).start()
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    return url


def _soql(tok: dict, query: str) -> List[dict]:
    if not query.lstrip().upper().startswith("SELECT"):
        raise PermissionError("only SELECT queries are allowed")
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    url = f"{tok['instance_url']}/services/data/{SF_VERSION}/query?" + urllib.parse.urlencode({"q": query})
    out: List[dict] = []
    for _ in range(200):
        page = request(url, h)
        out += page.get("records", [])
        nxt = page.get("nextRecordsUrl")
        if not nxt:
            break
        url = tok["instance_url"] + nxt
    return out


def load_salesforce(env: Dict[str, str], token_file: Path, notes: List[str]) -> List[Deal]:
    if not token_file.is_file():
        notes.append("Salesforce is not signed in yet. Use Connect on the Import & connect page.")
        return []
    tok = json.loads(token_file.read_text(encoding="utf-8"))
    login = (env.get("SALESFORCE_LOGIN_URL") or "https://login.salesforce.com").rstrip("/")
    try:
        try:
            opps = _soql(tok, SF_OPPS)
        except urllib.error.HTTPError as exc:
            if exc.code != 401 or not tok.get("refresh_token"):
                raise
            tok.update(_sf_token(login, {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": env.get("SALESFORCE_CLIENT_ID", "")}))
            save_private(token_file, json.dumps(tok))
            opps = _soql(tok, SF_OPPS)
        try:
            hist = _soql(tok, SF_HISTORY)
        except urllib.error.HTTPError:
            hist = []
            notes.append("Salesforce did not return field history; turn on history tracking for Close Date, Stage and Forecast Category.")
        try:
            roles = _soql(tok, SF_CONTACTS)
        except urllib.error.HTTPError:
            roles = []
        return salesforce_deals(opps, hist, roles, tok.get("instance_url", ""))
    except Exception as exc:
        notes.append(f"Could not read Salesforce: {exc}")
    return []
