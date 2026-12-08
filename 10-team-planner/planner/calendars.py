"""Calendar inputs, read-only: .ics files and Google Calendar.

ICS: a small standard-library parser (line unfolding, time zones, all-day events, DAILY/WEEKLY recurrences with
INTERVAL, COUNT, UNTIL, BYDAY and EXDATE). Free ("transparent") and cancelled events are skipped.

Google Calendar: your own OAuth client (Desktop app), signed in once in your browser with PKCE (S256) and the
calendar.readonly scope. Team Planner only lists events; it cannot create, change or delete anything. The saved
sign-in (google_token.json) is readable only by you (600).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .env import save_private

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def local_tz(name: str = ""):
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo


def _to_local(dt: datetime, tz) -> datetime:
    return dt.astimezone(tz).replace(tzinfo=None) if dt.tzinfo else dt


def _parse_value(params: Dict[str, str], value: str, tz) -> Tuple[Optional[datetime], bool]:
    """Returns (naive local datetime, all_day)."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        try:
            return datetime.strptime(value[:8], "%Y%m%d"), True
        except ValueError:
            return None, False
    try:
        dt = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None, False
    if value.endswith("Z"):
        return _to_local(dt.replace(tzinfo=timezone.utc), tz), False
    if params.get("TZID") and ZoneInfo is not None:
        try:
            return _to_local(dt.replace(tzinfo=ZoneInfo(params["TZID"].strip('"'))), tz), False
        except Exception:
            pass
    return dt, False


def _duration(v: str) -> timedelta:
    m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return timedelta(hours=1)
    w, d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def parse_ics(text: str, window_start: datetime, window_end: datetime, tz_name: str = "") -> List[dict]:
    """Busy events overlapping the window, with recurrences expanded. Times are naive, in the workspace time zone."""
    tz = local_tz(tz_name)
    lines: List[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    events, cur = [], None
    for ln in lines:
        if ln == "BEGIN:VEVENT":
            cur = {"exdates": []}
            continue
        if ln == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in ln:
            continue
        head, value = ln.split(":", 1)
        name, *ps = head.split(";")
        params = dict(p.split("=", 1) for p in ps if "=" in p)
        name = name.upper()
        if name in ("DTSTART", "DTEND"):
            cur[name], cur[name + "_allday"] = _parse_value(params, value, tz)
        elif name == "EXDATE":
            for v in value.split(","):
                d, _ = _parse_value(params, v, tz)
                if d:
                    cur["exdates"].append(d)
        elif name == "DURATION":
            cur["DURATION"] = _duration(value)
        elif name in ("SUMMARY", "TRANSP", "STATUS", "RRULE", "UID", "DESCRIPTION"):
            cur[name] = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", "\n")
    out = []
    for ev in events:
        if not ev.get("DTSTART") or ev.get("STATUS", "").upper() == "CANCELLED" or ev.get("TRANSP", "").upper() == "TRANSPARENT":
            continue
        start = ev["DTSTART"]
        allday = ev.get("DTSTART_allday")
        end = ev.get("DTEND") or (start + ev["DURATION"] if ev.get("DURATION") else start + (timedelta(days=1) if allday else timedelta(hours=1)))
        length = end - start
        for s in _occurrences(start, ev.get("RRULE", ""), window_end):
            if s in ev["exdates"]:
                continue
            e = s + length
            if e <= window_start or s >= window_end:
                continue
            out.append({"title": ev.get("SUMMARY", "Busy"), "start": s, "end": e, "all_day": bool(allday),
                        "uid": f"{ev.get('UID', '')}/{s.isoformat()}", "description": ev.get("DESCRIPTION", "")})
    return sorted(out, key=lambda x: x["start"])


def _occurrences(start: datetime, rrule: str, until_window: datetime, cap: int = 400) -> List[datetime]:
    if not rrule:
        return [start]
    r = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    freq = r.get("FREQ", "").upper()
    if freq not in ("DAILY", "WEEKLY"):
        return [start]
    interval = max(1, int(r.get("INTERVAL", "1") or 1))
    count = int(r["COUNT"]) if r.get("COUNT", "").isdigit() else None
    until = None
    if r.get("UNTIL"):
        try:
            until = datetime.strptime(r["UNTIL"][:8], "%Y%m%d") + timedelta(days=1)
        except ValueError:
            until = None
    days = sorted(DAYS[d[-2:]] for d in r.get("BYDAY", "").split(",") if d[-2:] in DAYS) or [start.weekday()]
    out: List[datetime] = []
    if freq == "DAILY":
        cur = start
        while len(out) < cap and cur < until_window and (until is None or cur < until) and (count is None or len(out) < count):
            out.append(cur)
            cur += timedelta(days=interval)
        return out
    week0 = start - timedelta(days=start.weekday())
    k = 0
    while len(out) < cap:
        base = week0 + timedelta(weeks=k * interval)
        if base > until_window:
            break
        for wd in days:
            occ = base + timedelta(days=wd)
            if occ < start:
                continue
            if (until is not None and occ >= until) or (count is not None and len(out) >= count) or occ >= until_window:
                return out
            out.append(occ)
        k += 1
    return out


# ----------------------------------------------------------------------------- Google Calendar (read-only)


def pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return verifier, challenge


def load_client(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    c = data.get("installed") or data.get("web") or {}
    if not c.get("client_id"):
        raise ValueError("That file is not a Google OAuth client file (no client_id). Create a Desktop app client.")
    return c


class GoogleSignIn:
    """One sign-in attempt: a loopback listener on 127.0.0.1 that receives the code once, then exchanges it."""

    def __init__(self, client: dict, token_path: Path):
        self.client, self.token_path = client, token_path
        self.verifier, challenge = pkce_pair()
        self.state = secrets.token_urlsafe(24)
        self.result: Optional[str] = None
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                ok = q.get("state", [""])[0] == owner.state and q.get("code")
                msg = "Signed in. You can close this tab and go back to Team Planner." if ok else "Sign-in failed or was cancelled."
                if ok:
                    try:
                        owner._exchange(q["code"][0])
                    except Exception as exc:
                        owner.result, msg = f"error: {exc}", "Sign-in failed: Google did not accept the code."
                else:
                    owner.result = "error: cancelled"
                body = msg.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.redirect = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        self.url = (self.client.get("auth_uri") or "https://accounts.google.com/o/oauth2/auth") + "?" + urllib.parse.urlencode({
            "client_id": self.client["client_id"], "redirect_uri": self.redirect, "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent", "state": self.state, "code_challenge": challenge, "code_challenge_method": "S256"})
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        self.httpd.timeout = 300
        self.httpd.handle_request()  # exactly one callback, then the listener closes
        self.httpd.server_close()

    def _exchange(self, code: str) -> None:
        body = urllib.parse.urlencode({"code": code, "client_id": self.client["client_id"], "client_secret": self.client.get("client_secret", ""),
                                       "redirect_uri": self.redirect, "grant_type": "authorization_code", "code_verifier": self.verifier}).encode()
        tok = _post(self.client.get("token_uri") or "https://oauth2.googleapis.com/token", body)
        tok["obtained_at"] = int(time.time())
        save_private(self.token_path, json.dumps(tok))
        self.result = "ok"


def _post(url: str, body: bytes) -> dict:
    """POST is used only for the OAuth token endpoint (sign-in and refresh), never to change calendar data."""
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _access_token(client: dict, token_path: Path) -> str:
    tok = json.loads(token_path.read_text(encoding="utf-8"))
    if time.time() > tok.get("obtained_at", 0) + int(tok.get("expires_in", 3600)) - 120 and tok.get("refresh_token"):
        body = urllib.parse.urlencode({"client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
                                       "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}).encode()
        new = _post(client.get("token_uri") or "https://oauth2.googleapis.com/token", body)
        tok.update(new)
        tok["obtained_at"] = int(time.time())
        save_private(token_path, json.dumps(tok))
    return tok["access_token"]


def fetch_google(client: dict, token_path: Path, start: datetime, end: datetime, tz_name: str = "") -> List[dict]:
    tz = local_tz(tz_name)
    params = {"timeMin": start.replace(tzinfo=tz).isoformat(), "timeMax": end.replace(tzinfo=tz).isoformat(), "singleEvents": "true",
              "orderBy": "startTime", "maxResults": "500"}
    req = urllib.request.Request("https://www.googleapis.com/calendar/v3/calendars/primary/events?" + urllib.parse.urlencode(params), method="GET",
                                 headers={"Authorization": f"Bearer {_access_token(client, token_path)}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    return normalise_google(data.get("items", []), tz_name)


def normalise_google(items: List[dict], tz_name: str = "") -> List[dict]:
    tz = local_tz(tz_name)
    out = []
    for it in items:
        if it.get("status") == "cancelled" or it.get("transparency") == "transparent":
            continue
        if any(a.get("self") and a.get("responseStatus") == "declined" for a in it.get("attendees") or []):
            continue
        s, e = it.get("start") or {}, it.get("end") or {}
        if s.get("dateTime"):
            st = _to_local(datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")), tz)
            en = _to_local(datetime.fromisoformat(e["dateTime"].replace("Z", "+00:00")), tz)
            allday = False
        elif s.get("date"):
            st, en, allday = datetime.fromisoformat(s["date"]), datetime.fromisoformat(e.get("date") or s["date"]) , True
        else:
            continue
        out.append({"title": it.get("summary") or "Busy", "start": st, "end": en, "all_day": allday, "uid": it.get("id", ""),
                    "description": it.get("description", "")})
    return out


def friendly(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"Google returned HTTP {exc.code}. " + ("Sign in again." if exc.code in (401, 403) else "")
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Google: {getattr(exc, 'reason', exc)}."
    return str(exc)
