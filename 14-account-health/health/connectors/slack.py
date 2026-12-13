"""Read-only Slack connection: reads each account's shared channel (Slack Connect) into the timeline.

Only read and history methods are called (auth.test, conversations.list, conversations.history,
conversations.replies, users.info). This tool cannot post, react, edit or delete anything in Slack.
The same normaliser reads the demo's saved channel files, so the demo exercises the real code path.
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
from typing import Dict, List, Optional

from ..models import Account, Event

API = "https://slack.com/api/"
READ_METHODS = ("auth.test", "conversations.list", "conversations.history", "conversations.replies", "users.info")
SKIP_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "bot_message", "pinned_item"}


class SlackError(Exception):
    pass


def call(token: str, method: str, **params) -> dict:
    if method not in READ_METHODS:  # belt and braces: nothing that writes can ever be called
        raise SlackError(f"{method} is not a read-only method")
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
            raise SlackError(f"Slack returned HTTP {exc.code}")
        except urllib.error.URLError as exc:
            raise SlackError(f"could not reach Slack ({exc.reason})")
        if not data.get("ok"):
            if data.get("error") == "ratelimited":
                time.sleep(5)
                continue
            raise SlackError(data.get("error", "unknown error"))
        return data
    raise SlackError("Slack kept rate-limiting the request; try again in a few minutes")


def clean_text(text: str, names: Dict[str, str]) -> str:
    text = re.sub(r"<@([A-Z0-9]+)>", lambda m: "@" + names.get(m.group(1), "someone"), text or "")
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    text = re.sub(r"<!(here|channel|everyone)>", r"@\1", text)
    return text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()


def normalize(channel: str, raw: List[dict], users: Dict[str, dict], your_team: str, account: Account) -> List[Event]:
    names = {uid: (u.get("name") or uid) for uid, u in users.items()}
    out: List[Event] = []
    for m in raw:
        if m.get("subtype") in SKIP_SUBTYPES or not (m.get("text") or "").strip():
            continue
        uid = m.get("user", "")
        u = users.get(uid, {})
        team = m.get("user_team") or m.get("team") or u.get("team", "")
        try:
            when = datetime.fromtimestamp(float(m["ts"]), tz=timezone.utc)
        except (KeyError, ValueError):
            continue
        out.append(Event(id=f"S-{channel}-{m['ts'].replace('.', '')}", account=account.id, kind="slack", when=when,
                         who=u.get("name") or uid or "unknown", side="team" if team and team == your_team else "client",
                         text=clean_text(m.get("text", ""), names)[:3000], subject=f"#{channel}"))
    return out


def load_saved(folder: Path, accounts: List[Account]) -> List[Event]:
    out: List[Event] = []
    by_channel = {a.slack_channel.lower(): a for a in accounts if a.slack_channel}
    for path in sorted(Path(folder).glob("*.json")):
        acc = by_channel.get(path.stem.lower())
        if acc:
            data = json.loads(path.read_text(encoding="utf-8"))
            out.extend(normalize(path.stem, data.get("messages", []), data.get("users", {}), data.get("your_team_id", ""), acc))
    return out


def test(token: str) -> str:
    data = call(token, "auth.test")
    return f"Connected to the {data.get('team', 'Slack')} workspace."


def load_live(token: str, accounts: List[Account], since: datetime, notes: List[str]) -> List[Event]:
    wanted = {a.slack_channel.lower(): a for a in accounts if a.slack_channel}
    if not wanted:
        notes.append("Slack is connected but no account has a slack_channel in accounts.csv.")
        return []
    try:
        your_team = call(token, "auth.test").get("team_id", "")
        channels: Dict[str, str] = {}
        cursor: Optional[str] = None
        while True:
            resp = call(token, "conversations.list", types="public_channel,private_channel", limit=200, cursor=cursor, exclude_archived="true")
            for ch in resp.get("channels", []):
                channels[ch["name"].lower()] = ch["id"]
            cursor = (resp.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
    except SlackError as exc:
        notes.append(f"Could not read Slack ({exc}). Check the token and the app's permissions.")
        return []
    users: Dict[str, dict] = {}
    out: List[Event] = []
    for name, acc in wanted.items():
        cid = channels.get(name)
        if not cid:
            notes.append(f"Slack channel #{name} ({acc.name}) was not found, or the app is not a member of it.")
            continue
        raw: List[dict] = []
        try:
            cursor = None
            while True:
                resp = call(token, "conversations.history", channel=cid, oldest=f"{since.timestamp():.6f}", limit=200, cursor=cursor)
                raw.extend(resp.get("messages", []))
                cursor = (resp.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
            for uid in {m.get("user", "") for m in raw if m.get("user")}:
                if uid not in users:
                    try:
                        u = call(token, "users.info", user=uid)["user"]
                        users[uid] = {"name": u.get("real_name") or u.get("name") or uid, "team": u.get("team_id", "")}
                    except SlackError:
                        users[uid] = {"name": uid, "team": ""}
        except SlackError as exc:
            notes.append(f"Slack stopped part-way through #{name}: {exc}")
        out.extend(normalize(name, raw, users, your_team, acc))
    return out
