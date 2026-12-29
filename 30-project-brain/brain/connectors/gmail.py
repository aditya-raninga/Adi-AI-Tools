"""Gmail, read-only (gmail.readonly): emails to and from your clients, and whether you replied.

Needs the optional Google add-ons (pip install -r requirements.txt). Project Brain cannot send, delete,
label or change anything in the mailbox. The saved sign-in is readable only by you (600).
The same email parser reads .mbox exports (Google Takeout) for the file drop and the demo.
"""
from __future__ import annotations

import base64
import hashlib
import html
import mailbox
import re
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..env import save_private
from ..models import Client, Message
from .common import client_by_domain, domain_matches, domain_of

ID = "gmail"
NAME = "Gmail"
FIELDS = [
    {"name": "credentials_file", "label": "Google credentials file", "secret": False,
     "help": "The OAuth client file you download from Google Cloud, saved in this tool's folder. You then approve read-only access in your browser once.",
     "where": "console.cloud.google.com > APIs & Services: enable the Gmail API, create an OAuth client ID of type Desktop app, "
              "download the JSON and save it as google_credentials.json in the 01-sentinel folder."},
]
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly (read mail only; cannot send, delete or change anything)"]
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MAX_PER_CLIENT = 300
MAX_CHARS = 4000
_QUOTE_STARTS = [re.compile(r"^\s*On .{5,200}wrote:\s*$", re.I), re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}", re.I),
                 re.compile(r"^\s*From:\s.+", re.I), re.compile(r"^\s*_{10,}\s*$")]


def needs() -> str:
    try:
        import google_auth_oauthlib  # noqa: F401
        import googleapiclient  # noqa: F401
    except ImportError:
        return "Gmail needs the Google add-ons: run  python3 -m pip install -r requirements.txt  then restart Project Brain."
    return ""


# ----------------------------------------------------------------------------- parsing (shared with .mbox files)


def clean_body(text: str) -> str:
    """Keeps only the newly written part of an email: drops quoted history and signatures."""
    kept = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if any(p.match(line) for p in _QUOTE_STARTS) or line.strip() == "--":
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line.rstrip())
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return body[:MAX_CHARS] + (" [...]" if len(body) > MAX_CHARS else "")


def _body_text(msg: EmailMessage) -> str:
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


def parse_email(raw: bytes, clients: List[Client], team_domains: List[str], me: str, thread_hint: str = "", url: str = "") -> Optional[Message]:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    senders = getaddresses([str(msg.get("From", ""))])
    sender_name, sender_addr = senders[0] if senders else ("", "")
    recipients = [a.lower() for _, a in getaddresses([str(msg.get(h, "")) for h in ("To", "Cc")]) if a]
    client = client_by_domain(clients, [sender_addr] + recipients)
    if client is None:
        return None
    try:
        when = parsedate_to_datetime(str(msg.get("Date")))
        when = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except Exception:
        return None
    side = "team" if domain_matches(domain_of(sender_addr), team_domains) else "client"
    refs = str(msg.get("References", "")).split()
    thread = thread_hint or (refs[0] if refs else "") or str(msg.get("In-Reply-To", "")) or str(msg.get("Message-ID", ""))
    mid = str(msg.get("Message-ID", "")).strip() or hashlib.sha1(raw[:2000]).hexdigest()
    to_me = side == "client" and bool(me) and me.lower() in recipients
    return Message(id=f"email:{mid}", source="email", client=client.name, when=when, sender=sender_name or sender_addr, side=side,
                   text=clean_body(_body_text(msg)), thread=f"email:{thread}", url=url, to_me=to_me,
                   subject=re.sub(r"^((re|fwd?|aw):\s*)+", "", str(msg.get("Subject", "")), flags=re.I).strip())


def read_mbox(path: Path, clients: List[Client], team_domains: List[str], me: str, since: datetime) -> List[Message]:
    box = mailbox.mbox(str(path), factory=None, create=False)
    out: Dict[str, Message] = {}
    try:
        for key in box.iterkeys():
            try:
                m = parse_email(box.get_bytes(key), clients, team_domains, me)
            except Exception:
                continue
            if m and m.when >= since:
                out.setdefault(m.id, m)
    finally:
        box.close()
    return list(out.values())


def from_fixture(path: Path, clients: List[Client], since: datetime, team_domains: List[str], me: str) -> List[Message]:
    return read_mbox(path, clients, team_domains, me, since)


# ----------------------------------------------------------------------------- live Gmail


def _paths(cfg: Dict[str, str]) -> Tuple[Path, Path]:
    tool = Path(cfg.get("_tool_dir", "."))
    name = (cfg.get("credentials_file") or "google_credentials.json").strip()
    secrets = Path(name).expanduser()
    return (secrets if secrets.is_absolute() else tool / secrets), tool / "google_token.json"


def _service(cfg: Dict[str, str], interactive: bool):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    secrets, token = _paths(cfg)
    creds = Credentials.from_authorized_user_file(str(token), GOOGLE_SCOPES) if token.is_file() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactive:
                raise RuntimeError("Gmail is not signed in yet. Use Test & connect on the Connect screen")
            if not secrets.is_file():
                raise FileNotFoundError(f"{secrets.name} was not found in the tool folder. See 'where to get this'")
            creds = InstalledAppFlow.from_client_secrets_file(str(secrets), GOOGLE_SCOPES).run_local_server(port=0)
        save_private(token, creds.to_json())  # only your user account can read the saved sign-in
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    missing = needs()
    if missing:
        return False, missing
    try:
        profile = _service(cfg, interactive=True).users().getProfile(userId="me").execute()
    except Exception as exc:
        return False, f"Gmail: {exc}."
    return True, f"Connected to {profile.get('emailAddress', 'Gmail')} (read-only)."


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[Message]:
    service = _service(cfg, interactive=False)
    me = (service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower()
    team = [d for d in (cfg.get("_email_domains") or "").split(",") if d] or ([domain_of(me)] if me else [])
    out: Dict[str, Message] = {}
    after = since.strftime("%Y/%m/%d")
    for client in clients:
        if not client.domains:
            continue
        who = " OR ".join(f"from:{d} OR to:{d} OR cc:{d}" for d in client.domains)
        ids: List[dict] = []
        page = None
        while len(ids) < MAX_PER_CLIENT:
            resp = service.users().messages().list(userId="me", q=f"({who}) after:{after}", pageToken=page, maxResults=100).execute()
            ids.extend(resp.get("messages", []))
            page = resp.get("nextPageToken")
            if not page:
                break
        for ref in ids[:MAX_PER_CLIENT]:
            full = service.users().messages().get(userId="me", id=ref["id"], format="raw").execute()
            raw = base64.urlsafe_b64decode(full["raw"].encode("ascii"))
            m = parse_email(raw, [client], team, me, thread_hint=full.get("threadId", ""),
                            url=f"https://mail.google.com/mail/u/0/#all/{full.get('threadId', '')}")
            if m and m.when >= since:
                out.setdefault(m.id, m)
    return list(out.values())


def disconnect(cfg: Dict[str, str]) -> None:
    _, token = _paths(cfg)
    if token.is_file():
        token.unlink()
