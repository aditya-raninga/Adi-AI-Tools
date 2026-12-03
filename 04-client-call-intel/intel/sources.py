"""Reading calls: transcripts (.vtt, .srt, .txt, .md, .docx, or a call JSON) and calls captured by Call Compass (tool 2)
when it sits next to this folder. Nothing here writes to, or changes, anything outside this tool's own folders."""
from __future__ import annotations

import io
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

TS = re.compile(r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?(\s*-->\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?.*)?\s*$")
STAMP = re.compile(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})")


def docx_text(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if z.getinfo("word/document.xml").file_size > 4_000_000:
                raise ValueError("Word document is too large.")
            root = ET.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p"))
    except (KeyError, zipfile.BadZipFile, ET.ParseError):
        raise ValueError("Choose a valid Word .docx document.") from None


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
        out.append({"id": "live-" + hashlib.sha256(p.name.encode("utf-8")).hexdigest()[:24], "title": d.get("title", "Call"), "date": d.get("date", ""),
                    "account": d.get("account", ""), "type": "client call",
                    "lines": [{"n": l["n"], "speaker": l["speaker"], "text": l["text"], "t": l.get("t", 0)} for l in d.get("lines", [])],
                    "source": "Call Compass"})
    return out


def today_str(d: Optional[date]) -> str:
    return d.isoformat() if d else ""


def as_dict_list(x) -> List[Dict]:
    return [i for i in (x or []) if isinstance(i, dict)]
