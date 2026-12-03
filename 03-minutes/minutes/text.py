"""Small text helpers: words, quotes, deadlines, and the grounding checks for numbers and dates."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import List, Optional, Tuple

STOP = set("""a an and are as at be but by can could did do does for from get got had has have how i if in into is it its just
let lets me more my no not now of on or our out so that the their them then there these they this to too up us was we well
were what when where which while who why will with would you your yes ok okay also about still been any some going need
""".split())
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WHEN = re.compile(r"\b(?:end of (?:the )?day(?: tomorrow| today)?|today|tomorrow|tonight|next week|this week|end of (?:the )?week|"
                  r"end of (?:the )?month|"
                  r"(?:monday|tuesday|wednesday|thursday|friday)(?:\s+\d{1,2}\s+(?:%s)[a-z]*)?|"
                  r"\d{1,2}(?:st|nd|rd|th)?\s+(?:%s)[a-z]*|(?:%s)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?)\b"
                  % ("|".join(MONTHS), "|".join(MONTHS), "|".join(MONTHS)), re.I)
REF_RE = re.compile(r"\b[A-Z]{1,6}-\d+(?:-\d+)*\b")
_NUM = re.compile(r"(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?%?")
_MON = "|".join(MONTHS)
_MD = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(%s)[a-z]*\b|\b(%s)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b" % (_MON, _MON), re.I)
_ISO = re.compile(r"\b20\d\d-(\d\d)-(\d\d)\b")


def words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", (text or "").lower()) if w not in STOP and len(w) > 2]


def norm(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower().strip(" .\"'")


def quote_in(quote: str, text: str) -> bool:
    q = norm(quote)
    return len(q) >= 4 and q in norm(text)


def parse_day(value) -> Optional[date]:
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def fmt_day(d: Optional[date]) -> str:
    return f"{d:%a} {d.day} {d:%b}" if d else ""


def due_from(text: str, on: date) -> Tuple[Optional[date], str]:
    """The last deadline phrase in a sentence and the date it means, counted from the meeting date."""
    hits = list(WHEN.finditer(text or ""))
    if not hits:
        return None, ""
    phrase = hits[-1].group(0)
    p = phrase.lower()
    if p.startswith("end of") and "tomorrow" in p:
        return on + timedelta(days=1), phrase
    if p in ("today", "tonight") or p.startswith("end of the day") or p.startswith("end of day"):
        return on, phrase
    if p == "tomorrow":
        return on + timedelta(days=1), phrase
    if "month" in p:
        nxt = date(on.year + (on.month == 12), on.month % 12 + 1, 1)
        return nxt - timedelta(days=1), phrase
    if "week" in p:
        return on + timedelta(days=(4 - on.weekday()) % 7 + (7 if "next" in p else 0)), phrase
    mm = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})", p) or re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})", p)
    if mm:
        a, b = mm.group(1), mm.group(2)
        day_s, mon_s = (a, b) if a.isdigit() else (b, a)
        if mon_s[:3] in MONTHS:
            mon = MONTHS.index(mon_s[:3]) + 1
            try:
                return date(on.year + (1 if mon < on.month else 0), mon, int(day_s)), phrase
            except ValueError:
                return None, phrase
    first = p.split()[0]
    if first in DAYS:
        return on + timedelta(days=(DAYS.index(first) - on.weekday()) % 7 or 7), phrase
    return None, phrase


def numbers(text: str) -> set:
    out = set()
    for m in _NUM.finditer(text or ""):
        try:
            out.add(float(m.group(0).lstrip("$").rstrip("%").replace(",", "")))
        except ValueError:
            pass
    return out


def month_days(text: str) -> set:
    out = set()
    for m in _MD.finditer(text or ""):
        out.add((m.group(2)[:3].lower(), int(m.group(1))) if m.group(1) else (m.group(3)[:3].lower(), int(m.group(4))))
    for m in _ISO.finditer(text or ""):
        mon, day = int(m.group(1)), int(m.group(2))
        if 1 <= mon <= 12:
            out.add((MONTHS[mon - 1], day))
    return out


def ungrounded(text: str, source: str, where: str) -> List[str]:
    """Numbers (13 and up, or any money amount or percentage) and month-day dates in `text` that are not in `source`."""
    problems = []
    src = numbers(source)
    for m in _NUM.finditer(text or ""):
        raw = m.group(0)
        try:
            v = float(raw.lstrip("$").rstrip("%").replace(",", ""))
        except ValueError:
            continue
        if (v >= 13 or raw.startswith("$") or raw.endswith("%")) and v not in src and not (1990 <= v <= 2100):
            problems.append(f'{where}: the number "{raw.lstrip("$").replace(",", "")}" is not in the notes or the transcript')
    sd = month_days(source)
    for md in month_days(text):
        if md not in sd:
            problems.append(f"{where}: the date {md[0].title()} {md[1]} is not in the notes or the transcript")
    return problems


def overlap(a: str, b: str) -> float:
    wa = set(words(a))
    return len(wa & set(words(b))) / len(wa) if wa else 0.0
