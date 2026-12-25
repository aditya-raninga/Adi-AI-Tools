"""Reads CSV files: invoice exports from any tool, your costs, payroll exports, retainers, pipeline and client contacts.

Column names don't need to match exactly. Common names from QuickBooks, Xero,
FreshBooks, Wave, Zoho Books, Harvest, Gusto, ADP, Deel, HubSpot, Pipedrive and
spreadsheets are recognised.
"""
from __future__ import annotations

import csv
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Contact, Deal, Expense, Invoice, Notes, Scheduled

DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y", "%B %d, %Y", "%d %B %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%d-%b-%Y", "%d-%b-%y", "%b %d %Y"]
DATE_ORDER = {"MDY": ["%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m/%d/%Y %H:%M"], "DMY": ["%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%Y", "%d/%m/%Y %H:%M"]}
_order = "MDY"

INVOICE_COLUMNS = {
    "client": ["client", "customer", "customer name", "client name", "contactname", "contact name", "contact", "company", "organization", "bill to", "name"],
    "number": ["invoice number", "invoicenumber", "invoice no", "invoice", "invoice id", "number", "no", "num", "doc number", "reference", "id"],
    "issued": ["invoice date", "invoicedate", "date issued", "issue date", "issued", "date", "txn date", "created", "created date"],
    "due": ["due date", "duedate", "due", "payment due", "due on"],
    "amount": ["total", "invoice total", "invoice amount", "total amount", "amount", "total due", "value"],
    "outstanding": ["amount due", "amountdue", "open balance", "balance due", "balance", "outstanding", "outstanding amount", "due amount", "remaining", "unpaid"],
    "paid_amount": ["amount paid", "amountpaid", "paid amount", "paid"],
    "paid_on": ["paid date", "date paid", "paid on", "fully paid on date", "fullypaidondate", "payment date", "last payment date", "paid at"],
    "status": ["status", "payment status", "invoice status", "state"],
    "currency": ["currency", "currency code", "currencycode"],
    "email": ["email", "client email", "customer email", "contact email", "emailaddress", "email address", "bill email"],
    "contact": ["contact person", "attention", "primary contact", "billing contact"],
    "reminders": ["reminders sent", "reminders", "times chased", "chases"],
    "url": ["payment link", "invoice link", "link", "url", "online invoice"],
    "memo": ["memo", "description", "notes", "project"],
}
EXPENSE_COLUMNS = {
    "name": ["name", "expense", "cost", "description", "vendor", "payee", "item"],
    "amount": ["amount", "cost per payment", "amount each time", "payment", "total", "value", "monthly cost"],
    "frequency": ["frequency", "how often", "repeats", "interval", "schedule", "recurrence"],
    "next": ["next date", "next payment", "next due", "next due date", "due date", "date", "start date", "first date"],
    "category": ["category", "type", "kind"],
    "end": ["end date", "until", "ends", "last date"],
}
PAYROLL_COLUMNS = {
    "date": ["pay date", "check date", "payday", "payment date", "pay day", "paid on", "date"],
    "amount": ["total company cost", "total employer cost", "company cost", "employer cost", "total cost", "total payroll cost", "payroll cost",
               "total cash requirement", "cash requirement", "total debit", "total", "gross pay", "gross earnings", "gross", "net pay", "amount"],
}
SCHEDULE_COLUMNS = {
    "client": ["client", "customer", "company", "account"],
    "amount": ["amount", "fee", "monthly fee", "retainer", "value", "invoice amount"],
    "frequency": ["frequency", "how often", "type", "billing", "repeats"],
    "date": ["next invoice date", "invoice date", "next invoice", "date", "start date", "milestone date", "bill on"],
    "terms": ["payment terms days", "payment terms", "terms", "net days", "terms days"],
    "end": ["end date", "until", "ends", "contract end"],
    "description": ["description", "what", "milestone", "project", "notes"],
    "currency": ["currency", "currency code"],
}
DEAL_COLUMNS = {
    "name": ["deal", "deal name", "dealname", "title", "opportunity", "opportunity name", "name"],
    "client": ["client", "company", "organization", "organisation", "org name", "account", "account name", "associated company"],
    "amount": ["amount", "value", "deal value", "deal amount", "expected revenue", "total"],
    "close": ["close date", "closedate", "expected close date", "expected close", "close"],
    "probability": ["probability", "deal probability", "win probability", "deal stage probability", "likelihood", "chance"],
    "stage": ["stage", "deal stage", "dealstage", "pipeline stage", "status"],
    "currency": ["currency", "currency code"],
}
CONTACT_COLUMNS = {
    "client": ["client", "customer", "company", "account"],
    "name": ["contact name", "contact", "billing contact", "name", "person"],
    "email": ["email", "contact email", "billing email", "email address"],
    "terms": ["payment terms days", "payment terms", "terms", "net days"],
}
SENTIMENT_COLUMNS = {"client": ["client", "customer", "account"], "status": ["status", "health", "rag"], "score": ["score", "health score"]}

FREQ_WORDS = {
    "weekly": "weekly", "every week": "weekly", "week": "weekly",
    "biweekly": "biweekly", "bi weekly": "biweekly", "every two weeks": "biweekly", "every 2 weeks": "biweekly", "fortnightly": "biweekly",
    "semimonthly": "semimonthly", "semi monthly": "semimonthly", "twice a month": "semimonthly", "twice monthly": "semimonthly",
    "monthly": "monthly", "every month": "monthly", "month": "monthly", "retainer": "monthly", "monthly retainer": "monthly",
    "quarterly": "quarterly", "every quarter": "quarterly", "quarter": "quarterly", "every 3 months": "quarterly",
    "annually": "annually", "annual": "annually", "yearly": "annually", "every year": "annually",
    "once": "once", "one off": "once", "one time": "once", "oneoff": "once", "single": "once", "milestone": "once", "fixed": "once", "project": "once",
}
CATEGORY_WORDS = ("payroll", "rent", "software", "contractors", "tax", "loan", "insurance", "bill", "other")
SKIP_STATUS = {"void", "voided", "draft", "deleted", "cancelled", "canceled", "written off", "write off", "uncollectible"}
PAID_STATUS = {"paid", "fully paid", "closed", "settled"}


def set_date_order(order: str) -> None:
    global _order
    _order = "DMY" if (order or "").strip().upper() == "DMY" else "MDY"


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


SUFFIXES = {"inc", "incorporated", "ltd", "limited", "llc", "llp", "lp", "plc", "co", "corp", "corporation", "company", "the", "pty", "gmbh", "sa", "bv"}


def client_key(name: str) -> str:
    """The same client written differently ('Kestrel Logistics Ltd', 'kestrel logistics') gets the same key."""
    words = [w for w in norm(name).split() if w not in SUFFIXES]
    return " ".join(words) or norm(name)


def parse_date(value) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    m = re.match(r"^/Date\((-?\d+)", text)  # Xero's /Date(1696118400000+0000)/
    if m:
        return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc).date()
    if re.match(r"^\d{4}-\d{2}-\d{2}T", text):
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            text = text[:10]
    for fmt in DATE_FORMATS + DATE_ORDER[_order]:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_money(value) -> Optional[float]:
    text = str(value if value is not None else "").strip()
    negative = (text.startswith("(") and text.endswith(")")) or text.startswith("-")
    if re.search(r",\d{2}$", text) and "." not in text:
        text = text.replace(",", ".")  # 1250,50 written with a decimal comma
    cleaned = re.sub(r"[^0-9.]", "", text)
    try:
        n = float(cleaned) if cleaned not in ("", ".") else None
    except ValueError:
        return None
    return -n if (n is not None and negative) else n


def parse_frequency(value: str) -> Optional[str]:
    return FREQ_WORDS.get(norm(value))


def parse_percent(value) -> Optional[float]:
    n = parse_money(str(value or "").replace("%", ""))
    if n is None:
        return None
    return n / 100 if n > 1 else n


def _read(path: Path, notes: Notes) -> Tuple[List[dict], Dict[str, str]]:
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8-sig", errors="replace").splitlines()))
    except OSError as exc:
        notes.add(f"Could not open {path.name}: {exc}.")
        return [], {}
    headers = {norm(h): h for h in (rows[0].keys() if rows else []) if h}
    return rows, headers


def _cols(headers: Dict[str, str], wanted: Dict[str, List[str]]) -> Dict[str, Optional[str]]:
    taken, out = set(), {}
    for k, aliases in wanted.items():
        col = next((headers[a] for a in aliases if a in headers and headers[a] not in taken), None)
        out[k] = col
        if col:
            taken.add(col)
    return out


def _getter(row: dict, c: Dict[str, Optional[str]]):
    return lambda k: (row.get(c[k]) or "").strip() if c.get(k) else ""


# --------------------------------------------------------------------------- invoices

def invoices_from_rows(rows: List[dict], headers: Dict[str, str], label: str, notes: Notes) -> List[Invoice]:
    c = _cols(headers, INVOICE_COLUMNS)
    if not (c["client"] and c["amount"]):
        notes.add(f"{label} was skipped: it needs client and amount (or total) columns. Columns: {', '.join(headers.values()) or 'none'}.")
        return []
    if not c["due"] and not c["issued"]:
        notes.add(f"{label} has no due date or invoice date column, so its invoices can't be placed in time and were skipped.")
        return []
    out, bad = [], 0
    for i, row in enumerate(rows):
        get = _getter(row, c)
        status = norm(get("status"))
        if status in SKIP_STATUS:
            continue
        amount = parse_money(get("amount"))
        if amount is None or not get("client"):
            if any((v or "").strip() for v in row.values() if isinstance(v, str)):
                bad += 1
            continue
        if amount <= 0:
            continue  # credit notes and refunds
        paid_on = parse_date(get("paid_on"))
        if c["outstanding"] and parse_money(get("outstanding")) is not None:
            outstanding = parse_money(get("outstanding"))
        elif c["paid_amount"] and parse_money(get("paid_amount")) is not None:
            outstanding = amount - parse_money(get("paid_amount"))
        elif status in PAID_STATUS or paid_on:
            outstanding = 0.0
        else:
            outstanding = amount
        outstanding = max(0.0, min(amount, outstanding))
        if outstanding > 0.005:
            paid_on = None
        reminders = parse_money(get("reminders"))
        out.append(Invoice(client=get("client"), number=get("number") or f"{label}-{i + 1}", issued=parse_date(get("issued")),
                           due=parse_date(get("due")), amount=amount, outstanding=outstanding, paid_on=paid_on,
                           currency=get("currency").upper()[:3], email=get("email"), contact=get("contact"), url=get("url"),
                           memo=get("memo")[:200], reminders_sent=int(reminders or 0), source=label))
    if bad:
        notes.add(f"{bad} row(s) in {label} had no readable client or amount and were skipped.")
    return out


def load_invoice_csvs(folder: Optional[Path], notes: Notes) -> List[Invoice]:
    if not folder:
        return []
    if folder.is_file():
        files = [folder]
    elif folder.is_dir():
        files = sorted(folder.glob("*.csv"))
    else:
        return []
    out: List[Invoice] = []
    for path in files:
        rows, headers = _read(path, notes)
        out += invoices_from_rows(rows, headers, path.name, notes)
    return out


# --------------------------------------------------------------------------- costs

def load_expenses(path: Optional[Path], notes: Notes) -> List[Expense]:
    if not path or not path.is_file():
        return []
    rows, headers = _read(path, notes)
    return load_expenses_rows(rows, headers, path.name, notes)


def load_expenses_rows(rows: List[dict], headers: Dict[str, str], label: str, notes: Notes) -> List[Expense]:
    c = _cols(headers, EXPENSE_COLUMNS)
    if not (c["name"] and c["amount"] and c["next"]):
        notes.add(f"{label} needs name, amount and next date columns, so it was ignored. Run python3 run.py --setup to rebuild your costs.")
        return []
    out = []
    for row in rows:
        get = _getter(row, c)
        amount, when = parse_money(get("amount")), parse_date(get("next"))
        if not get("name") or amount is None or not when:
            if get("name"):
                notes.add(f"Cost '{get('name')}' in {label} has no readable amount or next date, so it was left out.")
            continue
        freq = parse_frequency(get("frequency")) or ("once" if not get("frequency") else None)
        if not freq:
            notes.add(f"Cost '{get('name')}' has a frequency the tool doesn't recognise ('{get('frequency')}'); it was treated as monthly.")
            freq = "monthly"
        cat = norm(get("category"))
        cat = next((w for w in CATEGORY_WORDS if cat.startswith(w[:4])), "payroll" if "payroll" in norm(get("name")) else "other")
        out.append(Expense(name=get("name"), amount=abs(amount), frequency=freq, next_date=when, category=cat,
                           end_date=parse_date(get("end")), source=label))
    return out


EXPENSE_HEADER = ["name", "amount", "frequency", "next_date", "category", "end_date"]


def save_expenses(path: Path, expenses: List[Expense]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(EXPENSE_HEADER)
        for e in expenses:
            w.writerow([e.name, f"{e.amount:g}", e.frequency, e.next_date.isoformat(), e.category, e.end_date.isoformat() if e.end_date else ""])


def semimonthly_next(after: date) -> date:
    """The next 15th or last day of the month after this date."""
    d = after + timedelta(days=1)
    while True:
        last = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        if d.day == 15 or d == last:
            return d
        d += timedelta(days=1)


def payroll_from_runs(runs: Dict[date, float], label: str, as_of: date, notes: Notes) -> Optional[Expense]:
    """Works out the pay cycle and the cost per run from past payroll runs."""
    days = sorted(d for d in runs if d <= as_of + timedelta(days=45))
    if len(days) < 2:
        if days:
            notes.add(f"{label} has only one pay run, so the pay cycle can't be worked out. Add your payroll in the costs file instead (python3 run.py --setup).")
        return None
    recent = days[-6:]
    gaps = [(b - a).days for a, b in zip(recent, recent[1:])]
    gap = statistics.median(gaps)
    if gap <= 8:
        freq = "weekly"
    elif gap <= 14.4 and all(g == 14 for g in gaps[-3:]):
        freq = "biweekly"
    elif gap <= 17:
        freq = "semimonthly"
    elif gap <= 45:
        freq = "monthly"
    else:
        notes.add(f"{label}: pay runs are {gap:.0f} days apart, which doesn't look like a regular payroll; add it in the costs file instead.")
        return None
    n = {"weekly": 4, "biweekly": 2, "semimonthly": 2, "monthly": 1}[freq]
    amount = sum(runs[d] for d in days[-n:]) / n
    last = days[-1]
    step = {"weekly": 7, "biweekly": 14}.get(freq)
    nxt = last
    while nxt <= as_of:
        if step:
            nxt += timedelta(days=step)
        elif freq == "semimonthly":
            nxt = semimonthly_next(nxt)
        else:
            nxt = _add_months(nxt, 1)
    return Expense(name="Payroll", amount=round(amount, 2), frequency=freq, next_date=nxt, category="payroll", source=label)


def load_payroll(folder: Optional[Path], as_of: date, notes: Notes) -> List[Expense]:
    if not folder or not folder.is_dir():
        return []
    runs: Dict[date, float] = {}
    labels = []
    for path in sorted(folder.glob("*.csv")):
        rows, headers = _read(path, notes)
        c = _cols(headers, PAYROLL_COLUMNS)
        if not (c["date"] and c["amount"]):
            notes.add(f"{path.name} was skipped: a payroll export needs a pay date and a total cost column. Columns: {', '.join(headers.values()) or 'none'}.")
            continue
        if c["amount"] in [headers.get(a) for a in ("net pay", "gross pay", "gross earnings", "gross")]:
            notes.add(f"{path.name} has no total company cost column, so '{c['amount']}' was used. Employer taxes and benefits may be missing from the forecast.")
        for row in rows:
            d, amt = parse_date(row.get(c["date"], "")), parse_money(row.get(c["amount"], ""))
            if d and amt:
                runs[d] = runs.get(d, 0) + abs(amt)
        labels.append(path.name)
    if not runs:
        return []
    e = payroll_from_runs(runs, ", ".join(labels), as_of, notes)
    return [e] if e else []


# --------------------------------------------------------------------------- money coming in

def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = ((date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


add_months = _add_months


def load_schedule(path: Optional[Path], notes: Notes) -> List[Scheduled]:
    if not path or not path.is_file():
        return []
    rows, headers = _read(path, notes)
    c = _cols(headers, SCHEDULE_COLUMNS)
    if not (c["client"] and c["amount"] and c["date"]):
        notes.add(f"{path.name} needs client, amount and invoice date columns, so it was ignored. See templates/schedule_template.csv.")
        return []
    out = []
    for row in rows:
        get = _getter(row, c)
        amount, when = parse_money(get("amount")), parse_date(get("date"))
        if not get("client") or not amount or not when:
            if get("client"):
                notes.add(f"Scheduled income for '{get('client')}' has no readable amount or invoice date, so it was left out.")
            continue
        freq = parse_frequency(get("frequency")) or "once"
        if freq not in ("monthly", "quarterly", "once"):
            freq = "monthly" if freq in ("weekly", "biweekly", "semimonthly") else "once"
        terms = parse_money(get("terms").lower().replace("net", ""))
        out.append(Scheduled(client=get("client"), amount=amount, frequency=freq, invoice_date=when,
                             terms_days=int(terms) if terms is not None else None, end_date=parse_date(get("end")),
                             description=get("description"), currency=get("currency").upper()[:3]))
    return out


SCHEDULE_HEADER = ["client", "amount", "frequency", "next_invoice_date", "payment_terms_days", "end_date", "description"]


def save_schedule(path: Path, items: List[Scheduled]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(SCHEDULE_HEADER)
        for s in items:
            w.writerow([s.client, f"{s.amount:g}", s.frequency, s.invoice_date.isoformat(), "" if s.terms_days is None else s.terms_days,
                        s.end_date.isoformat() if s.end_date else "", s.description])


def deals_from_rows(rows: List[dict], headers: Dict[str, str], label: str, notes: Notes) -> List[Deal]:
    c = _cols(headers, DEAL_COLUMNS)
    if not (c["amount"] and (c["name"] or c["client"])):
        notes.add(f"{label} needs deal (or company) and amount columns, so it was ignored.")
        return []
    out = []
    for row in rows:
        get = _getter(row, c)
        amount = parse_money(get("amount"))
        stage = norm(get("stage"))
        if not amount or any(w in stage for w in ("lost", "won", "closed")):
            continue  # won deals belong in the schedule; lost ones don't count
        prob = parse_percent(get("probability"))
        if prob is None:
            notes.add(f"Deal '{get('name') or get('client')}' has no probability, so 25% was assumed.")
            prob = 0.25
        out.append(Deal(name=get("name") or get("client"), client=get("client") or get("name"), amount=amount, close_date=parse_date(get("close")),
                        probability=max(0.0, min(1.0, prob)), stage=get("stage"), currency=get("currency").upper()[:3], source=label))
    return out


def load_pipeline(path: Optional[Path], notes: Notes) -> List[Deal]:
    if not path or not path.is_file():
        return []
    rows, headers = _read(path, notes)
    return deals_from_rows(rows, headers, path.name, notes)


# --------------------------------------------------------------------------- people and history

def load_contacts(path: Optional[Path], notes: Notes) -> Dict[str, Contact]:
    if not path or not path.is_file():
        return {}
    rows, headers = _read(path, notes)
    c = _cols(headers, CONTACT_COLUMNS)
    if not c["client"]:
        notes.add(f"{path.name} has no client column, so it was ignored.")
        return {}
    out = {}
    for row in rows:
        get = _getter(row, c)
        if get("client"):
            terms = parse_money(get("terms").lower().replace("net", ""))
            out[client_key(get("client"))] = Contact(client=get("client"), name=get("name"), email=get("email"),
                                               terms_days=int(terms) if terms is not None else None)
    return out


def save_contacts(path: Path, contacts: Dict[str, Contact]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["client", "contact_name", "email", "payment_terms_days"])
        for c in contacts.values():
            w.writerow([c.client, c.name, c.email, "" if c.terms_days is None else c.terms_days])


def load_sentiment(path: Optional[Path], notes: Notes) -> Dict[str, Tuple[str, str]]:
    """Client health scores: {client: (status, score)}."""
    if not path or not path.is_file():
        return {}
    rows, headers = _read(path, notes)
    c = _cols(headers, SENTIMENT_COLUMNS)
    if not (c["client"] and c["status"]):
        return {}
    return {client_key(r.get(c["client"], "")): ((r.get(c["status"]) or "").strip(), (r.get(c["score"]) or "").strip() if c["score"] else "")
            for r in rows if (r.get(c["client"]) or "").strip()}


CHASE_HEADER = ["date", "invoice", "client", "tone"]


def load_chase_log(path: Path) -> Dict[str, List[Tuple[date, str]]]:
    """Reminders you told the tool you sent: {invoice number: [(date, tone)]}."""
    if not path.is_file():
        return {}
    out: Dict[str, List[Tuple[date, str]]] = {}
    for row in csv.DictReader(path.read_text(encoding="utf-8-sig", errors="replace").splitlines()):
        d = parse_date(row.get("date", ""))
        if d and row.get("invoice"):
            out.setdefault(row["invoice"].strip(), []).append((d, (row.get("tone") or "").strip()))
    return out


def append_chase_log(path: Path, entries: List[Tuple[date, str, str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.is_file()
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(CHASE_HEADER)
        for d, inv, client, tone in entries:
            w.writerow([d.isoformat(), inv, client, tone])
