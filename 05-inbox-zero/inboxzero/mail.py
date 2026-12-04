"""Reading mail: .mbox exports (Google Takeout, Apple Mail, Thunderbird), a CSV of messages, and Gmail (read-only).

Nothing here can send, delete, label or change anything in a mailbox. The Gmail sign-in uses the gmail.readonly scope
and the saved token is written readable only by you (600).
"""
from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import mailbox
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .env import save_private

MAX_CHARS = 6000
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
_QUOTE_STARTS = [re.compile(r"^\s*On .{5,200}wrote:\s*$", re.I), re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}", re.I),
                 re.compile(r"^\s*_{10,}\s*$")]


@dataclass
class Mail:
    id: str
    thread: str
    sender: str
    addr: str
    to: List[str]
    when: datetime
    subject: str
    body: str
    url: str = ""
    account: str = ""
    side: str = "other"  # client, team or other
    extra: Dict[str, str] = field(default_factory=dict)


def clean_body(text: str) -> str:
    """Keeps only the newly written part: drops quoted history."""
    kept = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        if any(p.match(line) for p in _QUOTE_STARTS):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line.rstrip())
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return body[:MAX_CHARS] + (" [...]" if len(body) > MAX_CHARS else "")


def _body_text(msg) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
    except Exception:
        part = None
    if part is None:
        return ""
    try:
        content = part.get_content()
    except Exception:
        content = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        content = re.sub(r"(?is)<(script|style).*?</\1>", " ", content)
        content = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", content)))
    return content


def strip_subject(s: str) -> str:
    return re.sub(r"^((re|fwd?|aw)\s*:\s*)+", "", s or "", flags=re.I).strip()


def parse_email(raw: bytes, thread_hint: str = "", url: str = "") -> Optional[Mail]:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    senders = getaddresses([str(msg.get("From", ""))])
    name, addr = senders[0] if senders else ("", "")
    to = [a.lower() for _, a in getaddresses([str(msg.get(h, "")) for h in ("To", "Cc")]) if a]
    try:
        when = parsedate_to_datetime(str(msg.get("Date")))
        when = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except Exception:
        return None
    refs = str(msg.get("References", "")).split()
    mid = str(msg.get("Message-ID", "")).strip() or "<" + hashlib.sha1(raw[:4000]).hexdigest() + ">"
    thread = thread_hint or (refs[0] if refs else "") or str(msg.get("In-Reply-To", "")).strip() or mid
    return Mail(id=f"email:{mid}", thread=f"email:{thread}", sender=name or addr, addr=addr.lower(), to=to, when=when,
                subject=strip_subject(str(msg.get("Subject", ""))), body=clean_body(_body_text(msg)), url=url)


def read_mbox(path: Path) -> List[Mail]:
    box = mailbox.mbox(str(path), factory=None, create=False)
    out: Dict[str, Mail] = {}
    try:
        for key in box.iterkeys():
            try:
                m = parse_email(box.get_bytes(key))
            except Exception:
                continue
            if m:
                out.setdefault(m.id, m)
    finally:
        box.close()
    return list(out.values())


CSV_FIELDS = ["thread_id", "date", "from_name", "from_email", "to", "subject", "body"]


def read_csv_text(text: str, source: str = "csv") -> Tuple[List[Mail], List[str]]:
    """Messages from a CSV with the template's columns. Returns (messages, problems)."""
    out, problems = [], []
    reader = csv.DictReader(io.StringIO(text))
    missing = [f for f in ("date", "from_email", "subject", "body") if f not in (reader.fieldnames or [])]
    if missing:
        return [], [f"{source}: missing column(s) {', '.join(missing)}. Use templates/messages_template.csv."]
    for n, row in enumerate(reader, 2):
        if None in row or not (row.get("from_email") or "").strip() or not (row.get("subject") or "").strip():
            problems.append(f"{source} row {n}: provide a sender and subject and check the CSV columns.")
            continue
        try:
            when = datetime.fromisoformat((row.get("date") or "").strip().replace("Z", "+00:00"))
        except ValueError:
            problems.append(f"{source} row {n}: date must look like 2026-11-09 16:40")
            continue
        when = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        subject = strip_subject(row.get("subject") or "")
        tid = (row.get("thread_id") or "").strip() or subject.lower()
        mid = hashlib.sha1(json_message(row).encode("utf-8")).hexdigest()[:16]
        out.append(Mail(id=f"csv:{mid}", thread=f"csv:{tid}", sender=(row.get("from_name") or row.get("from_email") or "").strip(),
                        addr=(row.get("from_email") or "").strip().lower(), to=[a.strip().lower() for a in (row.get("to") or "").split(";") if a.strip()],
                        when=when, subject=subject, body=clean_body(row.get("body") or "")))
    return out, problems


def json_message(row: dict) -> str:
    """Stable identity across repeated imports, without losing same-time messages."""
    import json
    return json.dumps({k: row.get(k) or "" for k in CSV_FIELDS}, sort_keys=True)


# ----------------------------------------------------------------------------- Gmail (read-only)


def gmail_needs() -> str:
    try:
        import google_auth_oauthlib  # noqa: F401
        import googleapiclient  # noqa: F401
    except ImportError:
        return "Gmail needs the Google add-ons: run  python3 -m pip install -r requirements.txt"
    return ""


def _gmail_service(tool_dir: Path, credentials_file: str, interactive: bool):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    secrets = Path(credentials_file).expanduser()
    secrets = secrets if secrets.is_absolute() else tool_dir / secrets
    token = tool_dir / "google_token.json"
    creds = Credentials.from_authorized_user_file(str(token), GOOGLE_SCOPES) if token.is_file() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactive:
                raise RuntimeError("Gmail is not signed in yet. Run  python3 run.py --connect-gmail  once")
            if not secrets.is_file():
                raise FileNotFoundError(f"{secrets.name} was not found in the tool folder. See HOW_TO_USE.md, 'Connect Gmail'")
            creds = InstalledAppFlow.from_client_secrets_file(str(secrets), GOOGLE_SCOPES, autogenerate_code_verifier=True).run_local_server(port=0)
        save_private(token, creds.to_json())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def gmail_connect(tool_dir: Path, credentials_file: str) -> str:
    """One-time sign-in in the browser (read-only scope). Returns the mailbox address."""
    svc = _gmail_service(tool_dir, credentials_file, interactive=True)
    return svc.users().getProfile(userId="me").execute().get("emailAddress", "")


def gmail_fetch(tool_dir: Path, credentials_file: str, days: int, limit: int = 400) -> List[Mail]:
    """Recent inbox and sent mail, read-only."""
    svc = _gmail_service(tool_dir, credentials_file, interactive=False)
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y/%m/%d")
    ids: List[dict] = []
    page = None
    while len(ids) < limit:
        resp = svc.users().messages().list(userId="me", q=f"(in:inbox OR in:sent) after:{after}", pageToken=page, maxResults=100).execute()
        ids.extend(resp.get("messages", []))
        page = resp.get("nextPageToken")
        if not page:
            break
    out: Dict[str, Mail] = {}
    for ref in ids[:limit]:
        full = svc.users().messages().get(userId="me", id=ref["id"], format="raw").execute()
        raw = base64.urlsafe_b64decode(full["raw"].encode("ascii"))
        tid = full.get("threadId", "")
        m = parse_email(raw, thread_hint=tid, url=f"https://mail.google.com/mail/u/0/#all/{tid}")
        if m:
            out.setdefault(m.id, m)
    return list(out.values())
