"""Shared pieces for the connectors: read-only HTTP, client matching, reply detection and dict records.

Every connector only reads. The HTTP helper sends GET requests, plus POST only where an API
uses POST for reading (OAuth token exchange, HubSpot batch read). Nothing here can create,
change or delete a record anywhere.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Iterable, List, Optional, Union

from ..models import Client, Deal, Message, Task, money, parse_day, parse_dt

UA = "Project Brain (read-only)"
Record = Union[Message, Task, Deal]


class ConnectorError(Exception):
    pass


def http_json(url: str, headers: Optional[Dict[str, str]] = None, body: Optional[bytes] = None, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET",
                                 headers={"Accept": "application/json", "User-Agent": UA, **(headers or {})})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(min(30, int(exc.headers.get("Retry-After", "5") or 5) + 1))
                continue
            raise
    return {}


def friendly_http(exc: Exception, system: str) -> str:
    """One plain sentence for the Connect screen. Never includes the secret."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"{system} refused the credentials (HTTP {exc.code}). Check them and the read permissions."
        if exc.code == 404:
            return f"{system} could not find that address (HTTP 404). Check the site or URL."
        return f"{system} returned HTTP {exc.code}."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach {system}: {getattr(exc, 'reason', exc)}."
    return f"{system}: {exc}"


# ----------------------------------------------------------------------------- matching records to clients


def domain_of(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower().strip(" >") if "@" in (address or "") else ""


def domain_matches(domain: str, domains: Iterable[str]) -> bool:
    return bool(domain) and any(domain == d or domain.endswith("." + d) for d in domains)


def client_by_domain(clients: List[Client], addresses: Iterable[str]) -> Optional[Client]:
    for c in clients:
        if c.domains and any(domain_matches(domain_of(a), c.domains) for a in addresses):
            return c
    return None


def client_by_channel(clients: List[Client], channel: str) -> Optional[Client]:
    key = (channel or "").lstrip("#").lower()
    return next((c for c in clients if key in (x.lower() for x in c.slack_channels)), None)


def client_by_project(clients: List[Client], project: str) -> Optional[Client]:
    key = (project or "").upper()
    return next((c for c in clients if key in (p.upper() for p in c.jira_projects)), None)


def client_by_crm(clients: List[Client], crm_id: str = "", name: str = "") -> Optional[Client]:
    if crm_id:
        hit = next((c for c in clients if crm_id in c.crm_ids), None)
        if hit:
            return hit
    key = (name or "").strip().lower()
    if not key:
        return None
    return (next((c for c in clients if c.name.lower() == key), None)
            or next((c for c in clients if c.name.lower() in key or key in c.name.lower()), None))


def client_by_name(clients: List[Client], name: str) -> Optional[Client]:
    return client_by_crm(clients, "", name)


# ----------------------------------------------------------------------------- replies


def mark_replies(messages: List[Message]) -> None:
    """A client message counts as replied when someone on your team wrote later in the same thread."""
    by_thread: Dict[str, List[Message]] = {}
    for m in messages:
        by_thread.setdefault(m.thread or m.id, []).append(m)
    for msgs in by_thread.values():
        team_times = sorted(m.when for m in msgs if m.side == "team")
        for m in msgs:
            if m.side == "client":
                m.replied = m.replied or any(t > m.when for t in team_times)


# ----------------------------------------------------------------------------- dict records (file drop and plugins)


def _b(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y", "done", "blocked")


def record_from_dict(d: dict, source: str, clients: List[Client], default_id: str) -> Optional[Record]:
    """Turns one dict from a CSV row, a JSON file or a plugin into a Message, Task or Deal.
    Returns None when the record has no client we know or misses its essentials."""
    kind = str(d.get("kind") or d.get("type_of_record") or "").strip().lower()
    client = client_by_name(clients, str(d.get("client") or ""))
    if client is None:
        return None
    rid = f"{source}:{d.get('id') or default_id}"
    if kind == "message":
        when = parse_dt(d.get("when") or d.get("date"))
        text = str(d.get("text") or "").strip()
        if not when or not text:
            return None
        side = str(d.get("side") or "client").strip().lower()
        return Message(id=rid, source=source, client=client.name, when=when, sender=str(d.get("sender") or "").strip() or "unknown",
                       side="team" if side == "team" else "client", text=text[:4000], thread=f"{source}:{d.get('thread') or rid}",
                       url=str(d.get("url") or ""), to_me=_b(d.get("to_me", "yes")), replied=_b(d.get("replied", "no")),
                       subject=str(d.get("subject") or ""))
    if kind == "task":
        title = str(d.get("title") or "").strip()
        if not title:
            return None
        status = str(d.get("status") or "").strip()
        return Task(id=rid, source=source, client=client.name, key=str(d.get("key") or d.get("id") or ""), title=title,
                    status=status, assignee=str(d.get("assignee") or ""), due=parse_day(d.get("due")),
                    updated=parse_dt(d.get("updated")), created=parse_dt(d.get("created")), type=str(d.get("type") or "task").strip().lower(),
                    estimate=money(d.get("estimate")), sprint=str(d.get("sprint") or ""), sprint_end=parse_day(d.get("sprint_end")),
                    blocked=_b(d.get("blocked", "no")), url=str(d.get("url") or ""),
                    done=_b(d.get("done", "no")) or status.lower() in ("done", "closed", "resolved", "paid", "complete", "completed"),
                    text=str(d.get("text") or d.get("description") or "")[:2000])
    if kind == "deal":
        name = str(d.get("name") or "").strip()
        if not name:
            return None
        history = [x for x in (parse_day(v) for v in str(d.get("close_date_history") or "").replace(";", ",").split(",")) if x]
        return Deal(id=rid, source=source, client=client.name, name=name, stage=str(d.get("stage") or ""), amount=money(d.get("amount")),
                    close_date=parse_day(d.get("close_date")), close_date_history=history, last_activity=parse_day(d.get("last_activity")),
                    owner=str(d.get("owner") or ""), url=str(d.get("url") or ""), stage_since=parse_day(d.get("stage_since")),
                    status=str(d.get("status") or "open").lower(), kind=str(d.get("deal_kind") or "new").lower(),
                    notes=str(d.get("notes") or "")[:2000])
    return None


def query(params: Dict[str, object]) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
