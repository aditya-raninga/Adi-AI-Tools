"""Slack, read-only: messages in your client channels and direct messages, and mentions of you.

Only read permissions are used. Project Brain cannot post, react, edit or delete anything in Slack.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Client, Message
from .common import ConnectorError, client_by_channel, client_by_domain

ID = "slack"
NAME = "Slack"
FIELDS = [
    {"name": "SLACK_TOKEN", "label": "Slack token", "secret": True,
     "help": "A user token (starts xoxp-) sees your DMs and private channels; a bot token (xoxb-) sees channels the bot is in.",
     "where": "api.slack.com/apps > Create New App > OAuth & Permissions: add the read scopes listed here, install it to your "
              "workspace, then copy the User OAuth Token."},
]
SCOPES = [
    "channels:history and channels:read: read public channels you are in",
    "groups:history and groups:read: read private channels you are in",
    "im:history and im:read: read your direct messages",
    "users:read (and optionally users:read.email): see people's names, and match DMs to clients by email domain",
]
API = "https://slack.com/api/"
SKIP_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "bot_message", "pinned_item"}


def needs() -> str:
    return ""


def _call(token: str, method: str, **params) -> dict:
    url = API + method + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    for _ in range(5):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                time.sleep(int(exc.headers.get("Retry-After", "5")) + 1)
                continue
            raise ConnectorError(f"Slack returned HTTP {exc.code}")
        except urllib.error.URLError as exc:
            raise ConnectorError(f"could not reach Slack ({exc.reason})")
        if not data.get("ok"):
            if data.get("error") == "ratelimited":
                time.sleep(5)
                continue
            raise ConnectorError(data.get("error", "unknown error"))
        return data
    raise ConnectorError("Slack kept rate-limiting the request; try again in a few minutes")


def clean_text(text: str, names: Dict[str, str]) -> str:
    text = re.sub(r"<@([A-Z0-9]+)>", lambda m: "@" + names.get(m.group(1), "someone"), text or "")
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    text = re.sub(r"<!(here|channel|everyone)>", r"@\1", text)
    return text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()


def normalise(channel: dict, raw_messages: List[dict], users: Dict[str, dict], team_id: str, me: str, client: Client,
              workspace: str = "") -> List[Message]:
    """Slack API message objects from one conversation -> Messages.
    channel: {"id", "name", "is_im"}; users: {user id: {"name", "team"}}."""
    names = {uid: (u.get("name") or uid) for uid, u in users.items()}
    cid, cname, is_im = channel.get("id", ""), channel.get("name", ""), bool(channel.get("is_im"))
    out: List[Message] = []
    for m in raw_messages:
        if m.get("subtype") in SKIP_SUBTYPES or not (m.get("text") or "").strip():
            continue
        try:
            when = datetime.fromtimestamp(float(m["ts"]), tz=timezone.utc)
        except (KeyError, ValueError):
            continue
        uid = m.get("user", "")
        user = users.get(uid, {})
        team = m.get("user_team") or m.get("team") or user.get("team", "")
        side = "team" if (uid == me or (team and team == team_id)) else "client"
        raw_text = m.get("text", "")
        to_me = side == "client" and (is_im or (bool(me) and f"<@{me}>" in raw_text))
        thread_ts = m.get("thread_ts") or ""
        url = f"https://{workspace}.slack.com/archives/{cid}/p{m['ts'].replace('.', '')}" if workspace and cid else ""
        out.append(Message(
            id=f"slack:{cid or cname}:{m['ts']}", source="slack", client=client.name, when=when,
            sender=user.get("name") or (m.get("user_profile") or {}).get("real_name") or uid or "unknown", side=side,
            text=clean_text(raw_text, names)[:3000], thread=f"slack:{cid or cname}:{thread_ts or 'main'}", url=url, to_me=to_me,
            subject=("DM" if is_im else f"#{cname}"), channel=("DM" if is_im else f"#{cname}")))
    return out


def from_fixture(path: Path, clients: List[Client], since: datetime) -> List[Message]:
    """Reads a recorded Slack export (same shapes as the API) through the same normaliser."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out: List[Message] = []
    users = data.get("users", {})
    for ch in data.get("channels", []):
        client = _client_for(ch, users, clients)
        if client is None:
            continue
        msgs = normalise(ch, ch.get("messages", []), users, data.get("team_id", ""), data.get("me", ""), client, data.get("workspace", ""))
        out.extend(m for m in msgs if m.when >= since)
    return out


def _client_for(ch: dict, users: Dict[str, dict], clients: List[Client]) -> Optional[Client]:
    if ch.get("is_im"):
        partner = users.get(ch.get("user", ""), {})
        return client_by_domain(clients, [partner.get("email", "")]) if partner.get("email") else None
    return client_by_channel(clients, ch.get("name", ""))


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    token = cfg.get("SLACK_TOKEN", "").strip()
    if not token.startswith(("xoxp-", "xoxb-")):
        return False, "That does not look like a Slack token. User tokens start with xoxp-, bot tokens with xoxb-."
    try:
        info = _call(token, "auth.test")
    except ConnectorError as exc:
        return False, f"Slack said: {exc}. Check the token and that the app is installed to your workspace."
    return True, f"Connected to the {info.get('team', 'Slack')} workspace as {info.get('user', 'you')} (read-only)."


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[Message]:
    token = cfg.get("SLACK_TOKEN", "")
    if not token:
        raise ConnectorError("no Slack token saved")
    auth = _call(token, "auth.test")
    team_id, me = auth.get("team_id", ""), auth.get("user_id", "")
    workspace = urllib.parse.urlparse(auth.get("url", "")).hostname or ""
    workspace = workspace.split(".")[0] if workspace else ""
    convs: List[dict] = []
    cursor = None
    while True:
        resp = _call(token, "conversations.list", types="public_channel,private_channel,im", limit=200, cursor=cursor,
                     exclude_archived="true")
        convs.extend(resp.get("channels", []))
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    users: Dict[str, dict] = {}

    def user_info(uid: str) -> None:
        if not uid or uid in users:
            return
        try:
            u = _call(token, "users.info", user=uid)["user"]
            users[uid] = {"name": u.get("real_name") or u.get("name") or uid, "team": u.get("team_id", ""),
                          "email": (u.get("profile") or {}).get("email", "")}
        except ConnectorError:
            users[uid] = {"name": uid, "team": "", "email": ""}

    for ch in convs:
        if ch.get("is_im"):
            user_info(ch.get("user", ""))
    oldest = f"{since.timestamp():.6f}"
    out: List[Message] = []
    for ch in convs:
        client = _client_for(ch, users, clients)
        if client is None:
            continue
        raw: List[dict] = []
        cursor = None
        while True:
            resp = _call(token, "conversations.history", channel=ch["id"], oldest=oldest, limit=200, cursor=cursor)
            raw.extend(resp.get("messages", []))
            cursor = (resp.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        for parent in [m for m in raw if m.get("reply_count")]:
            resp = _call(token, "conversations.replies", channel=ch["id"], ts=parent["ts"], oldest=oldest, limit=200)
            raw.extend(r for r in resp.get("messages", []) if r.get("ts") != parent["ts"])
        for m in raw:
            user_info(m.get("user", ""))
        out.extend(normalise(ch, raw, users, team_id, me, client, workspace))
    return out

