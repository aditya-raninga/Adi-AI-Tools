"""Where incident events come from, all read-only:

- Slack: the messages of each incident channel (conversations.history and users.info only). Incident Command cannot post,
  react, edit or delete anything in Slack. Needs SLACK_TOKEN in .env with channels:history / groups:history and users:read.
- Alerts: a CSV or JSON export from your monitoring tool (columns: id, source, service, title, severity, at, value).
The demo reads recorded fixtures in the same shapes through the same normalisers."""
from __future__ import annotations

import csv
from . import core
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

API = "https://slack.com/api/"
SKIP = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "pinned_item"}


class SourceError(Exception):
    pass


def iso_from_ts(ts: str) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clean(text: str, names: Dict[str, str]) -> str:
    text = re.sub(r"<@([A-Z0-9]+)>", lambda m: "@" + names.get(m.group(1), "someone"), text or "")
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    return text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()


def normalise_slack(messages: List[dict], users: Dict[str, dict], team_id: str) -> List[dict]:
    """Slack API message objects -> events {at, kind: 'slack', who, text, internal}."""
    names = {k: v.get("name", k) for k, v in users.items()}
    out = []
    for m in messages:
        if m.get("subtype") in SKIP or not (m.get("text") or "").strip() or "ts" not in m:
            continue
        u = users.get(m.get("user", ""), {})
        out.append({"at": iso_from_ts(m["ts"]), "source": "slack", "who": u.get("name") or m.get("user", "unknown"),
                    "internal": bool(team_id and u.get("team") == team_id and m.get("team", team_id) == team_id), "text": clean(m["text"], names)[:2000]})
    return sorted(out, key=lambda e: e["at"])


def slack_fixture(path: Path) -> Dict[str, List[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {c["id"]: normalise_slack(c.get("messages", []), data.get("users", {}), data.get("team_id", "")) for c in data.get("channels", [])}


def _call(token: str, method: str, **params) -> dict:
    url = API + method + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    for _ in range(5):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "Incident Command (read-only)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                time.sleep(int(exc.headers.get("Retry-After", "5")) + 1)
                continue
            raise SourceError(f"Slack returned HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise SourceError(f"could not reach Slack ({exc.reason})") from None
        if not data.get("ok"):
            raise SourceError(data.get("error", "unknown error"))
        return data
    raise SourceError("Slack kept rate-limiting the request")


def slack_channel(token: str, channel: str, oldest: float = 0.0) -> List[dict]:
    if not token:
        raise SourceError("no SLACK_TOKEN in .env")
    team = _call(token, "auth.test").get("team_id", "")
    msgs: List[dict] = []
    cursor = None
    while True:
        r = _call(token, "conversations.history", channel=channel, limit=200, cursor=cursor, oldest=f"{oldest:.6f}" if oldest else None)
        msgs += r.get("messages", [])
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor or len(msgs) > 2000:
            break
    users: Dict[str, dict] = {}
    for uid in sorted({m.get("user") for m in msgs if m.get("user")}):
        try:
            u = _call(token, "users.info", user=uid).get("user", {})
            users[uid] = {"name": u.get("real_name") or u.get("name") or uid, "team": u.get("team_id", "")}
        except SourceError:
            users[uid] = {"name": uid, "team": ""}
    return normalise_slack(msgs, users, team)


def parse_map(text: str) -> Dict[str, str]:
    out = {}
    for part in (text or "").split(","):
        if "=" in part:
            a, b = part.split("=", 1)
            if a.strip() and b.strip():
                out[a.strip()] = b.strip()
    return out


FIELDS = ("id", "source", "service", "title", "severity", "at", "value")


def load_alerts(path: Path) -> List[dict]:
    """Alerts from a JSON ({"alerts": [...]}) or CSV export. Rows without a time or title are skipped."""
    if not path or not path.is_file():
        return []
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("alerts"), list):
            raise ValueError("Expected an object containing an alerts list.")
        rows = data["alerts"]
    else:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError(f"Invalid alert row {i+1}.")
        a = {k: str(r.get(k, "") or "").strip() for k in FIELDS}
        if not a["at"] or not a["title"]:
            continue
        a["id"] = a["id"] or f"AL-{i + 1}"
        a["severity"] = a["severity"].lower() or "warning"
        try:
            a["at"] = core.iso(core.parse(a["at"]))
        except (ValueError, OverflowError):
            raise ValueError(f"Invalid date or time on alert row {i+1}.") from None
        out.append(a)
    return sorted(out, key=lambda a: a["at"])
