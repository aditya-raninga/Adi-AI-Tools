"""Salesforce, read-only: opportunities (with close-date and stage history), accounts, activities and cases.

Sign-in is OAuth 2.0 authorization code with PKCE (S256) through a one-time browser approval and a
localhost callback. Salesforce has no read-only API permission, so this code only ever runs SOQL
SELECT queries; it contains nothing that could write. The saved sign-in is readable only by you (600).
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Tuple

from ..env import save_private
from ..models import Client, Deal, Task, money, parse_day, parse_dt
from .common import UA, client_by_crm, friendly_http, http_json

ID = "salesforce"
NAME = "Salesforce"
FIELDS = [
    {"name": "client_id", "label": "Connected app consumer key", "secret": False,
     "help": "Identifies your Salesforce connected app. You approve access in a browser window once; Sentinel never sees your password.",
     "where": "Salesforce Setup > App Manager > New Connected App: enable OAuth, callback URL http://localhost:8766/callback, "
              "scopes 'api' and 'refresh_token', tick 'Require PKCE'. Copy the Consumer Key."},
    {"name": "SALESFORCE_CLIENT_SECRET", "label": "Consumer secret (optional)", "secret": True,
     "help": "Only needed if your connected app requires a secret alongside PKCE.", "where": "Same page, next to the Consumer Key."},
    {"name": "login_url", "label": "Login address", "secret": False,
     "help": "Leave blank for https://login.salesforce.com. Sandboxes use https://test.salesforce.com.", "where": "Your Salesforce login page."},
]
SCOPES = ["api (Salesforce has no read-only scope; Sentinel only runs SELECT queries)", "refresh_token (stay signed in without asking again)",
          "Reads: Opportunity and its field history, Account, Task (activity dates), Case"]
SF_VERSION = "v62.0"
Q_OPPS = ("SELECT Id, Name, AccountId, Account.Name, StageName, Amount, CloseDate, LastActivityDate, CreatedDate, Type, IsClosed, IsWon, "
          "Owner.Name, Description FROM Opportunity WHERE IsClosed = false OR CloseDate = LAST_N_DAYS:90")
Q_HISTORY = ("SELECT OpportunityId, Field, OldValue, NewValue, CreatedDate FROM OpportunityFieldHistory "
             "WHERE Field IN ('CloseDate', 'StageName') AND CreatedDate = LAST_N_DAYS:365 ORDER BY CreatedDate")
Q_ACCOUNTS = "SELECT Id, Name, Website FROM Account"
Q_TASKS = "SELECT Id, WhatId, Subject, Status, ActivityDate, CreatedDate FROM Task WHERE CreatedDate = LAST_N_DAYS:90"
Q_CASES = ("SELECT Id, CaseNumber, Subject, Status, Priority, CreatedDate, LastModifiedDate, AccountId, Account.Name, IsClosed, "
           "Description, Owner.Name FROM Case WHERE IsClosed = false OR LastModifiedDate = LAST_N_DAYS:42")


def needs() -> str:
    return ""


def _close_history(opp: dict, hist: List[dict]) -> List[date]:
    values: List[date] = []
    for h in hist:
        old, new = parse_day(h.get("OldValue")), parse_day(h.get("NewValue"))
        if old and not values:
            values.append(old)
        if new and (not values or values[-1] != new):
            values.append(new)
    current = parse_day(opp.get("CloseDate"))
    if current and (not values or values[-1] != current):
        values.append(current)
    return values


def normalise(data: dict, clients: List[Client], instance: str = "") -> Tuple[List[Deal], List[Task]]:
    """Query results {"opportunities", "history", "accounts", "tasks", "cases"} -> (Deals, case Tasks)."""
    hist: Dict[str, List[dict]] = {}
    for h in data.get("history") or []:
        hist.setdefault(h.get("OpportunityId", ""), []).append(h)
    activity: Dict[str, date] = {}
    for t in data.get("tasks") or []:
        when = parse_day(t.get("ActivityDate")) if t.get("Status") == "Completed" else None
        when = when or (parse_day(t.get("CreatedDate")) if t.get("Status") == "Completed" else None)
        if when and t.get("WhatId"):
            activity[t["WhatId"]] = max(when, activity.get(t["WhatId"], when))
    deals: List[Deal] = []
    for o in data.get("opportunities") or []:
        acct = o.get("Account") or {}
        client = client_by_crm(clients, o.get("AccountId", ""), acct.get("Name", ""))
        if client is None:
            continue
        rows = sorted(hist.get(o.get("Id", ""), []), key=lambda h: h.get("CreatedDate", ""))
        stage_rows = [h for h in rows if h.get("Field") == "StageName"]
        last = [d for d in (parse_day(o.get("LastActivityDate")), activity.get(o.get("Id", ""))) if d]
        status = "won" if o.get("IsWon") else "lost" if o.get("IsClosed") else "open"
        deals.append(Deal(
            id=f"salesforce:{o.get('Id')}", source="salesforce", client=client.name, name=o.get("Name") or "Untitled opportunity",
            stage=o.get("StageName", ""), amount=money(o.get("Amount")), close_date=parse_day(o.get("CloseDate")),
            close_date_history=_close_history(o, [h for h in rows if h.get("Field") == "CloseDate"]),
            last_activity=max(last) if last else None, owner=(o.get("Owner") or {}).get("Name", ""),
            url=f"{instance}/lightning/r/Opportunity/{o.get('Id')}/view" if instance else "",
            stage_since=parse_day(stage_rows[-1].get("CreatedDate")) if stage_rows else parse_day(o.get("CreatedDate")),
            status=status, kind="renewal" if "renew" in (o.get("Type") or "").lower() or "existing" in (o.get("Type") or "").lower() else "new",
            notes=(o.get("Description") or "")[:2000]))
    cases: List[Task] = []
    for c in data.get("cases") or []:
        client = client_by_crm(clients, c.get("AccountId", ""), (c.get("Account") or {}).get("Name", ""))
        if client is None:
            continue
        cases.append(Task(
            id=f"salesforce:{c.get('Id')}", source="salesforce", client=client.name, key=f"Case {c.get('CaseNumber', '')}",
            title=c.get("Subject") or "Untitled case", status=c.get("Status", ""), assignee=(c.get("Owner") or {}).get("Name", ""),
            updated=parse_dt(c.get("LastModifiedDate")), created=parse_dt(c.get("CreatedDate")), type="case", done=bool(c.get("IsClosed")),
            url=f"{instance}/lightning/r/Case/{c.get('Id')}/view" if instance else "", text=(c.get("Description") or "")[:2000]))
    return deals, cases


def from_fixture(path: Path, clients: List[Client], since: datetime):
    data = json.loads(path.read_text(encoding="utf-8"))
    deals, cases = normalise(data, clients, data.get("instance_url", ""))
    return deals + [c for c in cases if not c.done or (c.updated and c.updated >= since)]


# ----------------------------------------------------------------------------- OAuth with PKCE


def pkce_pair() -> Tuple[str, str]:
    """(code_verifier, S256 code_challenge) as RFC 7636 defines them."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return verifier, challenge


def authorize_url(login: str, client_id: str, redirect: str, state: str, challenge: str) -> str:
    return f"{login}/services/oauth2/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "scope": "api refresh_token",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})


def _token_request(login: str, form: Dict[str, str]) -> dict:
    req = urllib.request.Request(f"{login}/services/oauth2/token", data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def _login(cfg: Dict[str, str]) -> str:
    return (cfg.get("login_url") or "https://login.salesforce.com").strip().rstrip("/")


def sign_in(cfg: Dict[str, str], token_file: Path, port: int, wait_seconds: int = 300) -> dict:
    """Opens the browser for a one-time approval and swaps the code (with the PKCE verifier) for tokens."""
    cid, secret, login = cfg.get("client_id", "").strip(), cfg.get("SALESFORCE_CLIENT_SECRET", "").strip(), _login(cfg)
    redirect = f"http://localhost:{port}/callback"
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    result: Dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if q.get("state") == state:
                result.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<p style='font-family:sans-serif'>Salesforce connected. You can close this tab and return to Sentinel.</p>")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = wait_seconds
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    webbrowser.open(authorize_url(login, cid, redirect, state, challenge))
    thread.join(timeout=wait_seconds)
    server.server_close()
    if "code" not in result:
        raise RuntimeError("the Salesforce approval was not completed in the browser (or took longer than 5 minutes)")
    tok = _token_request(login, {"grant_type": "authorization_code", "code": result["code"], "client_id": cid, "redirect_uri": redirect,
                                 "code_verifier": verifier, **({"client_secret": secret} if secret else {})})
    save_private(token_file, json.dumps(tok))
    return tok


def _token(cfg: Dict[str, str], token_file: Path) -> dict:
    saved = json.loads(token_file.read_text(encoding="utf-8")) if token_file.is_file() else {}
    if not saved.get("refresh_token"):
        raise RuntimeError("Salesforce is not signed in yet. Use Test & connect on the Connect screen")
    secret = cfg.get("SALESFORCE_CLIENT_SECRET", "").strip()
    fresh = _token_request(_login(cfg), {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                         "client_id": cfg.get("client_id", "").strip(), **({"client_secret": secret} if secret else {})})
    saved.update(fresh)
    save_private(token_file, json.dumps(saved))
    return saved


def _soql(tok: dict, q: str, limit: int = 50) -> List[dict]:
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    url = f"{tok['instance_url']}/services/data/{SF_VERSION}/query?" + urllib.parse.urlencode({"q": q})
    out: List[dict] = []
    for _ in range(limit):
        page = http_json(url, h)
        out += page.get("records", [])
        if not page.get("nextRecordsUrl"):
            break
        url = tok["instance_url"] + page["nextRecordsUrl"]
    return out


def _token_file(cfg: Dict[str, str]) -> Path:
    return Path(cfg.get("_tool_dir", ".")) / "salesforce_token.json"


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    if not cfg.get("client_id", "").strip():
        return False, "Enter your connected app's Consumer Key."
    try:
        port = int(cfg.get("_callback_port") or 8766)
        tok = sign_in(cfg, _token_file(cfg), port)
        _soql(tok, "SELECT Id FROM Opportunity LIMIT 1", limit=1)
    except urllib.error.HTTPError as exc:
        return False, friendly_http(exc, "Salesforce")
    except Exception as exc:
        return False, f"Salesforce: {exc}."
    return True, f"Connected to {tok.get('instance_url', 'Salesforce')} (read-only queries only)."


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[object]:
    tok = _token(cfg, _token_file(cfg))
    data: Dict[str, List[dict]] = {"opportunities": _soql(tok, Q_OPPS), "accounts": _soql(tok, Q_ACCOUNTS)}
    for key, q in (("history", Q_HISTORY), ("tasks", Q_TASKS), ("cases", Q_CASES)):
        try:
            data[key] = _soql(tok, q)
        except urllib.error.HTTPError:
            data[key] = []  # field history tracking or the object may be off; the rest still works
    deals, cases = normalise(data, clients, tok.get("instance_url", ""))
    return deals + cases


def disconnect(cfg: Dict[str, str]) -> None:
    path = _token_file(cfg)
    if path.is_file():
        path.unlink()

