"""Live accounting connections: Xero, QuickBooks Online and FreshBooks. Read-only.

They read your sales invoices (open and paid), unpaid bills and, where the tool
allows, your bank balance. Nothing is created, changed, sent or deleted.

- Xero is connected with read-only permissions (invoices and the bank summary).
- QuickBooks has no read-only permission, so it asks for its standard accounting
  permission; this code only ever reads (GET requests and queries) and contains
  nothing that could write to QuickBooks.
- FreshBooks is connected with read-only permissions. It only accepts secure
  (https) return addresses, so after signing in you copy the address your
  browser lands on and paste it into the terminal.

Each uses a one-time sign-in in your browser (OAuth authorization code with PKCE,
S256). Your approval is saved in accounting_token.json in the tool's folder, readable
only by your user account (file mode 600); delete it to disconnect.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Expense, Invoice, Notes
from .csvfiles import parse_date, parse_money

REDIRECT_PORT = 8765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"
UA = "Runway (read-only)"

PROVIDERS = {
    "xero": {
        "name": "Xero",
        "authorize": "https://login.xero.com/identity/connect/authorize",
        "token": "https://identity.xero.com/connect/token",
        "scope": "offline_access accounting.invoices.read accounting.reports.banksummary.read",
        "env": ("XERO_CLIENT_ID", "XERO_CLIENT_SECRET"),
        "redirect": REDIRECT_URI,
    },
    "quickbooks": {
        "name": "QuickBooks",
        "authorize": "https://appcenter.intuit.com/connect/oauth2",
        "token": "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
        "scope": "com.intuit.quickbooks.accounting",
        "env": ("QUICKBOOKS_CLIENT_ID", "QUICKBOOKS_CLIENT_SECRET"),
        "redirect": REDIRECT_URI,
    },
    "freshbooks": {
        "name": "FreshBooks",
        "authorize": "https://auth.freshbooks.com/oauth/authorize",
        "token": "https://api.freshbooks.com/auth/oauth/token",
        "scope": "user:profile:read user:invoices:read user:bills:read",
        "env": ("FRESHBOOKS_CLIENT_ID", "FRESHBOOKS_CLIENT_SECRET"),
        "redirect": f"https://localhost:{REDIRECT_PORT}/callback",
        "paste": True,
        "json_token": True,
    },
}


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


def _token_request(provider: str, client_id: str, client_secret: str, form: Dict[str, str]) -> dict:
    """Asks the provider for an access token (this is part of signing in, not a change to your data)."""
    cfg = PROVIDERS[provider]
    if cfg.get("json_token"):
        body = json.dumps({**form, "client_id": client_id, "client_secret": client_secret}).encode()
        headers = {"Content-Type": "application/json"}
    else:
        body = urllib.parse.urlencode(form).encode()
        auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        headers = {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"}
    req = urllib.request.Request(cfg["token"], data=body, method="POST", headers={"Accept": "application/json", "User-Agent": UA, **headers})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def save_token(token_file: Path, data: dict) -> None:
    """Only your user account can read the saved sign-in (file mode 600)."""
    fd = os.open(str(token_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data))
    os.chmod(token_file, 0o600)


def pkce_pair() -> Tuple[str, str]:
    """(code_verifier, code_challenge) for PKCE with S256 (RFC 7636)."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return verifier, challenge


def _browser_sign_in(provider: str, client_id: str, challenge: str) -> Dict[str, str]:
    cfg = PROVIDERS[provider]
    state = secrets.token_urlsafe(16)
    url = cfg["authorize"] + "?" + urllib.parse.urlencode({"client_id": client_id, "response_type": "code", "scope": cfg["scope"],
                                                           "redirect_uri": cfg["redirect"], "state": state,
                                                           "code_challenge": challenge, "code_challenge_method": "S256"})
    print(f"\n  Opening your browser to connect {cfg['name']} (read-only). If it doesn't open, visit:\n  {url}\n")
    if cfg.get("paste"):
        webbrowser.open(url)
        print(f"  After you approve, your browser will show an error page. That's expected.\n"
              f"  Copy the whole address from the browser's address bar (it starts with {cfg['redirect']}) and paste it here.")
        pasted = input("  Address: ").strip()
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(pasted).query))
        if query.get("state") != state or "code" not in query:
            raise RuntimeError("that address didn't contain the approval code. Run again and paste the full address")
        return query

    result: Dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if query.get("state") == state:
                result.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<p style='font-family:sans-serif'>Connected. You can close this tab and return to the terminal.</p>")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("localhost", REDIRECT_PORT), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    webbrowser.open(url)
    thread.join(timeout=300)
    server.server_close()
    if "code" not in result:
        raise RuntimeError("the sign-in was not completed (or took longer than 5 minutes)")
    return result


def get_token(provider: str, env: Dict[str, str], token_file: Path, interactive: bool) -> dict:
    cfg = PROVIDERS[provider]
    client_id, client_secret = env.get(cfg["env"][0], ""), env.get(cfg["env"][1], "")
    if not (client_id and client_secret):
        raise RuntimeError(f"{cfg['env'][0]} and {cfg['env'][1]} are missing from your .env file (see HOW_TO_USE.md)")
    saved = json.loads(token_file.read_text(encoding="utf-8")) if token_file.is_file() else {}
    if saved.get("provider") == provider and saved.get("refresh_token"):
        if saved.get("expires_at", 0) > time.time() + 60:
            return saved
        try:
            fresh = _token_request(provider, client_id, client_secret, {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                                                        **({"redirect_uri": cfg["redirect"]} if cfg.get("json_token") else {})})
            saved.update(fresh, expires_at=time.time() + int(fresh.get("expires_in", 1800)))
            save_token(token_file, saved)
            return saved
        except urllib.error.HTTPError:
            pass  # approval expired: sign in again
    if not interactive:
        raise RuntimeError(f"{cfg['name']} needs a one-time sign-in. Run python3 run.py in a terminal window")
    verifier, challenge = pkce_pair()
    callback = _browser_sign_in(provider, client_id, challenge)
    tok = _token_request(provider, client_id, client_secret, {"grant_type": "authorization_code", "code": callback["code"],
                                                              "redirect_uri": cfg["redirect"], "code_verifier": verifier})
    tok.update(provider=provider, realm_id=callback.get("realmId", ""), expires_at=time.time() + int(tok.get("expires_in", 1800)))
    save_token(token_file, tok)
    return tok


# --------------------------------------------------------------------------- Xero

def xero_invoices_from_json(items: List[dict]) -> List[Invoice]:
    out, seen = [], set()
    for inv in items:
        if inv.get("Type", "ACCREC") != "ACCREC" or inv.get("Status") not in ("AUTHORISED", "PAID", "SUBMITTED"):
            continue
        key = inv.get("InvoiceID") or inv.get("InvoiceNumber")
        if key in seen:
            continue
        seen.add(key)
        contact = inv.get("Contact") or {}
        total = float(inv.get("Total") or 0)
        due_amt = float(inv.get("AmountDue") if inv.get("AmountDue") is not None else total)
        out.append(Invoice(client=contact.get("Name", ""), number=str(inv.get("InvoiceNumber", "")),
                           issued=parse_date(str(inv.get("DateString") or inv.get("Date") or "")[:19]),
                           due=parse_date(str(inv.get("DueDateString") or inv.get("DueDate") or "")[:19]),
                           amount=total, outstanding=max(0.0, due_amt), paid_on=parse_date(inv.get("FullyPaidOnDate")) if due_amt <= 0.005 else None,
                           currency=inv.get("CurrencyCode", ""), email=contact.get("EmailAddress", ""), memo=inv.get("Reference", ""),
                           source="Xero"))
    return out


def xero_bills_from_json(items: List[dict]) -> List[Expense]:
    out = []
    for b in items:
        if b.get("Type") != "ACCPAY" or b.get("Status") != "AUTHORISED" or not float(b.get("AmountDue") or 0):
            continue
        due = parse_date(str(b.get("DueDateString") or b.get("DueDate") or "")[:19]) or parse_date(str(b.get("DateString") or "")[:19])
        if due:
            out.append(Expense(name=f"Bill: {(b.get('Contact') or {}).get('Name', 'supplier')}" + (f" {b.get('InvoiceNumber')}" if b.get("InvoiceNumber") else ""),
                               amount=float(b["AmountDue"]), frequency="once", next_date=due, category="bill", source="Xero"))
    return out


def xero_balance_from_report(report: dict) -> Optional[float]:
    """Closing balance of all bank accounts, from Xero's Bank Summary report."""
    reports = report.get("Reports") or []
    if not reports:
        return None
    total, found = 0.0, False
    for section in reports[0].get("Rows", []):
        for row in section.get("Rows", []) or []:
            if row.get("RowType") == "Row":
                cells = row.get("Cells") or []
                value = parse_money((cells[-1] or {}).get("Value", "")) if cells else None
                if value is not None:
                    total += value
                    found = True
    return round(total, 2) if found else None


def _xero(tok: dict, s, as_of: date, since: date, notes: Notes) -> Tuple[List[Invoice], List[Expense], Optional[float]]:
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    tenants = _get("https://api.xero.com/connections", auth)
    if not tenants:
        raise RuntimeError("no Xero organisation is connected")
    if len(tenants) > 1:
        notes.add(f"Several Xero organisations are connected; reading the first one ({tenants[0].get('tenantName', '')}).")
    headers = {**auth, "xero-tenant-id": tenants[0]["tenantId"]}

    def pages(params: Dict[str, str]) -> List[dict]:
        items: List[dict] = []
        for page in range(1, 200):
            data = _get("https://api.xero.com/api.xro/2.0/Invoices?" + urllib.parse.urlencode({**params, "page": page}), headers)
            batch = data.get("Invoices", [])
            items += batch
            if len(batch) < 100:
                break
        return items

    sales = pages({"where": 'Type=="ACCREC"', "Statuses": "AUTHORISED"})
    sales += pages({"where": f'Type=="ACCREC" AND Date>=DateTime({since.year},{since.month},{since.day})', "Statuses": "PAID"})
    bills = pages({"where": 'Type=="ACCPAY"', "Statuses": "AUTHORISED"}) if s.read_bills else []
    balance = None
    if s.read_bank_balance:
        try:
            report = _get("https://api.xero.com/api.xro/2.0/Reports/BankSummary?" +
                          urllib.parse.urlencode({"fromDate": (as_of - timedelta(days=30)).isoformat(), "toDate": as_of.isoformat()}), headers)
            balance = xero_balance_from_report(report)
        except urllib.error.HTTPError:
            notes.add("Xero did not share the bank balance (the app may not have the bank summary permission). You'll be asked for it instead.")
    return xero_invoices_from_json(sales), xero_bills_from_json(bills), balance


# --------------------------------------------------------------------------- QuickBooks

def quickbooks_invoices_from_json(items: List[dict], payments: List[dict]) -> List[Invoice]:
    paid_dates: Dict[str, date] = {}
    for p in payments:
        d = parse_date(p.get("TxnDate"))
        for line in p.get("Line", []) or []:
            for link in line.get("LinkedTxn", []) or []:
                if link.get("TxnType") == "Invoice" and d:
                    tid = str(link.get("TxnId"))
                    paid_dates[tid] = max(d, paid_dates.get(tid, d))
    out, seen = [], set()
    for inv in items:
        if inv.get("Id") in seen:
            continue
        seen.add(inv.get("Id"))
        balance = float(inv.get("Balance") or 0)
        out.append(Invoice(client=(inv.get("CustomerRef") or {}).get("name", ""), number=str(inv.get("DocNumber") or inv.get("Id", "")),
                           issued=parse_date(inv.get("TxnDate")), due=parse_date(inv.get("DueDate")), amount=float(inv.get("TotalAmt") or 0),
                           outstanding=balance, paid_on=paid_dates.get(str(inv.get("Id"))) if balance <= 0.005 else None,
                           currency=(inv.get("CurrencyRef") or {}).get("value", ""), email=(inv.get("BillEmail") or {}).get("Address", ""),
                           memo=inv.get("PrivateNote", "")[:200], source="QuickBooks"))
    return out


def quickbooks_bills_from_json(items: List[dict]) -> List[Expense]:
    out = []
    for b in items:
        due = parse_date(b.get("DueDate")) or parse_date(b.get("TxnDate"))
        if due and float(b.get("Balance") or 0) > 0:
            out.append(Expense(name=f"Bill: {(b.get('VendorRef') or {}).get('name', 'supplier')}" + (f" {b.get('DocNumber')}" if b.get("DocNumber") else ""),
                               amount=float(b["Balance"]), frequency="once", next_date=due, category="bill", source="QuickBooks"))
    return out


def _quickbooks(tok: dict, s, as_of: date, since: date, notes: Notes) -> Tuple[List[Invoice], List[Expense], Optional[float]]:
    realm = tok.get("realm_id")
    if not realm:
        raise RuntimeError("QuickBooks did not say which company to read. Delete accounting_token.json and connect again")
    auth = {"Authorization": f"Bearer {tok['access_token']}"}

    def query(q: str, entity: str) -> List[dict]:
        items: List[dict] = []
        for start in range(1, 50000, 1000):
            url = f"https://quickbooks.api.intuit.com/v3/company/{realm}/query?" + urllib.parse.urlencode(
                {"query": f"{q} STARTPOSITION {start} MAXRESULTS 1000", "minorversion": "75"})
            batch = (_get(url, auth).get("QueryResponse") or {}).get(entity, [])
            items += batch
            if len(batch) < 1000:
                break
        return items

    invoices = query("SELECT * FROM Invoice WHERE Balance > '0'", "Invoice")
    invoices += query(f"SELECT * FROM Invoice WHERE TxnDate >= '{since.isoformat()}'", "Invoice")
    payments = query(f"SELECT * FROM Payment WHERE TxnDate >= '{since.isoformat()}'", "Payment")
    bills = query("SELECT * FROM Bill WHERE Balance > '0'", "Bill") if s.read_bills else []
    balance = None
    if s.read_bank_balance:
        accounts = query("SELECT * FROM Account WHERE AccountType = 'Bank'", "Account")
        live = [a for a in accounts if a.get("Active", True)]
        if live:
            balance = round(sum(float(a.get("CurrentBalance") or 0) for a in live), 2)
    return quickbooks_invoices_from_json(invoices, payments), quickbooks_bills_from_json(bills), balance


# --------------------------------------------------------------------------- FreshBooks

def freshbooks_invoices_from_json(items: List[dict]) -> List[Invoice]:
    out = []
    for inv in items:
        status = str(inv.get("v3_status") or inv.get("status") or "").lower()
        if status in ("draft", "deleted", "void", "voided") or inv.get("vis_state") not in (None, 0):
            continue
        amount = parse_money((inv.get("amount") or {}).get("amount")) or 0.0
        outstanding = parse_money((inv.get("outstanding") or {}).get("amount"))
        outstanding = amount if outstanding is None else outstanding
        who = inv.get("organization") or " ".join(x for x in (inv.get("fname"), inv.get("lname")) if x)
        out.append(Invoice(client=who, number=str(inv.get("invoice_number") or inv.get("invoiceid", "")), issued=parse_date(inv.get("create_date")),
                           due=parse_date(inv.get("due_date")), amount=amount, outstanding=max(0.0, outstanding),
                           paid_on=parse_date(inv.get("date_paid")) if outstanding <= 0.005 else None,
                           currency=(inv.get("amount") or {}).get("code", ""), email=inv.get("email", "") or "",
                           contact=" ".join(x for x in (inv.get("fname"), inv.get("lname")) if x), source="FreshBooks"))
    return out


def freshbooks_bills_from_json(items: List[dict]) -> List[Expense]:
    out = []
    for b in items:
        left = parse_money((b.get("outstanding") or {}).get("amount")) or 0.0
        due = parse_date(b.get("due_date")) or parse_date(b.get("issue_date"))
        if left > 0 and due and b.get("vis_state") in (None, 0):
            out.append(Expense(name=f"Bill: {(b.get('vendor') or {}).get('vendor_name', 'supplier')}", amount=left, frequency="once",
                               next_date=due, category="bill", source="FreshBooks"))
    return out


def _freshbooks(tok: dict, s, as_of: date, since: date, notes: Notes) -> Tuple[List[Invoice], List[Expense], Optional[float]]:
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    me = _get("https://api.freshbooks.com/auth/api/v1/users/me", auth)
    accounts = [m.get("business", {}).get("account_id") for m in (me.get("response") or {}).get("business_memberships", [])]
    accounts = [a for a in accounts if a]
    if not accounts:
        raise RuntimeError("no FreshBooks business was found for this login")
    acct = accounts[0]

    def pages(path: str, key: str) -> List[dict]:
        items: List[dict] = []
        for page in range(1, 500):
            data = _get(f"https://api.freshbooks.com/accounting/account/{acct}/{path}?" + urllib.parse.urlencode({"page": page, "per_page": 100}), auth)
            result = (data.get("response") or {}).get("result") or {}
            items += result.get(key, [])
            if page >= int(result.get("pages") or 1):
                break
        return items

    invoices = [i for i in pages("invoices/invoices", "invoices")
                if (parse_date(i.get("create_date")) or as_of) >= since or (parse_money((i.get("outstanding") or {}).get("amount")) or 0) > 0]
    bills = pages("bills/bills", "bills") if s.read_bills else []
    notes.add("FreshBooks doesn't share your bank balance, so you'll be asked for it.")
    return freshbooks_invoices_from_json(invoices), freshbooks_bills_from_json(bills), None


READERS = {"xero": _xero, "quickbooks": _quickbooks, "freshbooks": _freshbooks}


def load_accounting(s, env: Dict[str, str], tool_dir: Path, as_of: date, since: date, interactive: bool,
                    notes: Notes) -> Tuple[List[Invoice], List[Expense], Optional[float]]:
    provider = s.accounting
    if provider not in PROVIDERS:
        if provider not in ("", "none"):
            notes.add(f"Unknown accounting tool '{provider}' in settings.ini. Use xero, quickbooks, freshbooks or none.")
        return [], [], None
    name = PROVIDERS[provider]["name"]
    try:
        tok = get_token(provider, env, tool_dir / "accounting_token.json", interactive)
        return READERS[provider](tok, s, as_of, since, notes)
    except urllib.error.HTTPError as exc:
        notes.add(f"{name} returned an error ({exc.code}). Delete accounting_token.json and connect again, or check your app settings.")
    except Exception as exc:
        notes.add(f"Could not read {name}: {exc}.")
    return [], [], None
