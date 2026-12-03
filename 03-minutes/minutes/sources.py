"""Reading your inputs: transcripts (.vtt, .srt, .txt, .md, .docx), calendars (.ics file or a secret iCal address,
read-only), the RAID log (CSV), and calls captured by Call Compass (tool 2) when it sits next to this folder.
Nothing here writes to, or changes, anything outside this tool's own folders."""
from __future__ import annotations

import csv
import io
import html
import json
import re
import urllib.request
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

TS = re.compile(r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?(\s*-->\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?.*)?\s*$")
STAMP = re.compile(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})")
RAID_TYPES = ["Risk", "Assumption", "Issue", "Dependency"]
RAID_COLUMNS = ["ID", "Type", "Title", "Description", "Owner", "Status", "Rating", "Raised", "Due", "Last updated", "Notes"]


def docx_text(raw: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.getinfo("word/document.xml").file_size > 5_000_000:
            raise ValueError("Word transcript is too large.")
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>|<w:br\s*/>", "\n", xml)))


def parse_transcript(text: str) -> List[dict]:
    """Any common transcript export -> [{n, speaker, text, t}]. Speaker lines look like 'Name: text', '<v Name>text' (VTT)
    or a 'Name  00:01:23' header line followed by text."""
    lines: List[dict] = []
    t = 0.0
    pending_speaker = ""
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if not s or s == "WEBVTT" or s.isdigit() or s.startswith(("NOTE", "Kind:", "Language:")):
            continue
        if TS.match(s):
            m = STAMP.search(s)
            if m:
                t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            continue
        s = re.sub(r"<v\s+([^>]+)>", r"\1: ", s)
        s = re.sub(r"</?[a-z][^>]*>", "", s)
        header = re.match(r"^([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,3})\s+\(?(\d{1,2}:\d{2}(?::\d{2})?)\)?$", s)
        if header:
            pending_speaker = header.group(1)
            m = STAMP.search(header.group(2))
            if m:
                t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            continue
        m = re.match(r"^([^:]{1,40}):\s+(.+)$", s)
        if m and not re.search(r"https?$", m.group(1)):
            speaker, body = m.group(1).strip(), m.group(2).strip()
        elif pending_speaker:
            speaker, body = pending_speaker, s
        elif lines:
            lines[-1]["text"] += " " + s
            continue
        else:
            speaker, body = "Speaker", s
        pending_speaker = ""
        lines.append({"n": len(lines), "speaker": speaker, "text": body[:2000], "t": float(t)})
        t += 2 + len(body.split()) / 2.8
    return lines[:2000]


# ----------------------------------------------------------------------------- calendar (ICS)


def _ics_dt(value: str) -> Optional[datetime]:
    v = value.strip().rstrip("Z")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def parse_ics(text: str) -> List[dict]:
    """VEVENTs -> [{title, when, attendees}]. Unfolds continuation lines; reads SUMMARY, DTSTART and ATTENDEE CN names."""
    unfolded = re.sub(r"\r?\n[ \t]", "", text or "")
    events, cur = [], None
    for line in unfolded.splitlines():
        if line.startswith("BEGIN:VEVENT"):
            cur = {"title": "", "when": "", "attendees": []}
        elif line.startswith("END:VEVENT") and cur is not None:
            if cur["title"] and cur["when"]:
                events.append(cur)
            cur = None
        elif cur is not None:
            key, _, value = line.partition(":")
            name = key.split(";")[0].upper()
            if name == "SUMMARY":
                cur["title"] = value.replace("\\,", ",").strip()[:200]
            elif name == "DTSTART":
                d = _ics_dt(value)
                if d:
                    cur["when"] = d.strftime("%Y-%m-%dT%H:%M")
            elif name == "ATTENDEE":
                m = re.search(r"CN=\"?([^;:\"]+)", key)
                if m:
                    cur["attendees"].append(m.group(1).strip())
    return sorted(events, key=lambda e: e["when"])


def fetch_ics(url: str) -> str:
    """Read-only GET of a calendar's secret iCal address (Google Calendar: Settings > Integrate calendar)."""
    if not re.match(r"^https://", url or ""):
        raise ValueError("The calendar address must start with https://")
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Minutes (read-only)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read(5_000_000).decode("utf-8", errors="replace")


# ----------------------------------------------------------------------------- RAID log


def load_raid(path: Path) -> List[dict]:
    if not path.is_file():
        return []
    rows = []
    for r in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))):
        row = {c: (r.get(c) or "").strip() for c in RAID_COLUMNS}
        if row["ID"] and row["Title"]:
            rows.append(row)
    return rows


def raid_csv(rows: List[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=RAID_COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in RAID_COLUMNS})
    return buf.getvalue()


def next_raid_id(rows: List[dict], kind: str) -> str:
    prefix = kind[0].upper()
    nums = [int(m.group(1)) for r in rows for m in [re.match(prefix + r"-(\d+)$", r["ID"])] if m]
    return f"{prefix}-{(max(nums) + 1) if nums else 1:02d}"


# ----------------------------------------------------------------------------- Call Compass calls


def live_sessions(folder: Path) -> List[dict]:
    """Calls wrapped up in Call Compass (tool 2) become meetings here. The tool works without them."""
    out = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.json"))[-30:]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("tool") != "call-compass":
            continue
        out.append({"id": "live-" + re.sub(r"[^a-z0-9-]", "", p.stem.lower())[:60], "title": d.get("title", "Call"), "date": d.get("date", ""),
                    "time": "", "account": d.get("account", ""), "attendees": d.get("attendees", []), "template": "client",
                    "notes": "", "transcript": [{"n": l["n"], "speaker": l["speaker"], "text": l["text"], "t": l.get("t", 0)} for l in d.get("lines", [])],
                    "source": "Call Compass"})
    return out


def today_str(d: Optional[date]) -> str:
    return d.isoformat() if d else ""


def as_dict_list(x) -> List[Dict]:
    return [i for i in (x or []) if isinstance(i, dict)]
