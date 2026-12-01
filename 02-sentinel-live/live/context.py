"""Account context packs and the live matcher that turns what someone just said into context cards.

A context pack is one JSON file per client account (see templates/account_template.json): people, budget,
statement-of-work lines and items (tickets, promises, risks, decisions, invoices, notes). The matcher is
deterministic: it looks for ticket keys, the item's own keywords and its title words in each new line, plus a
handful of conversation signals (a question, an escalation, a scope request, a promise, a decision).
Claude, when it is on, only rewrites the suggested next line; it never decides which records exist.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KINDS = ["ticket", "promise", "risk", "decision", "invoice", "note"]
KIND_LABEL = {"captured": "Captured", "ticket": "Ticket", "promise": "Promise", "risk": "Risk", "decision": "Decision", "invoice": "Invoice",
              "note": "Note", "budget": "Budget", "scope": "Scope request", "question": "Question", "alert": "Escalation",
              "person": "Person"}
STOP = set("""a an and are as at be but by can could did do does for from get got had has have how i if in into is it its just
let lets me more my no not now of on or our out so that the their them then there these they this to too up us was we well
were what when where which while who why will with would you your yes ok okay also about still been any some going
""".split())

QUESTION = re.compile(r"\?|^(?:so,?\s+)?(?:what|where|when|why|how|who|which|can you|could you|will you|is there|are you|do you)\b", re.I)
ESCALATION = re.compile(r"unacceptable|not (?:going to be )?sign(?:ing)?|reconsider|on hope|candid|escalat|frustrat|disappoint|"
                        r"lost (?:confidence|trust)|second time|walk away|terminate|cancel the contract|not happy|concerned", re.I)
SCOPE = re.compile(r"could you also|can you also|can we also|could we also|while we're at it|while we are at it|one more thing|"
                   r"add (?:a|an|some|the) \w+|is it possible to add|throw in|extra (?:feature|page|screen|report)", re.I)
MONEY = re.compile(r"\binvoice|\bbudget|\bcost|\bprice|\bspend|\bbilled|\bbilling|\brenewal|\bfinance", re.I)
PROMISE = re.compile(r"\b(?:i'll|i will|we'll|we will|i'm going to|we're going to|let me)\s+(?:\w+\s+){0,3}?"
                     r"(send|have|get|chase|check|confirm|share|book|schedule|draft|deliver|ship|fix|scope|update|follow up|call|"
                     r"review|sort|raise|put together|write up|prepare)\b", re.I)
DECISION = re.compile(r"\b(?:let's (?:meet|go|agree|move|keep|park|book|reconvene)|agreed (?:that|to|on)\b|we've decided|we have decided|"
                      r"we'll go with|decision is|we're going with)", re.I)
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WHEN = re.compile(r"\b(?:end of (?:the )?day(?: tomorrow| today)?|today|tomorrow|tonight|next week|this week|end of (?:the )?week|"
                  r"(?:monday|tuesday|wednesday|thursday|friday)(?:\s+\d{1,2}\s+(?:%s)[a-z]*)?|"
                  r"\d{1,2}(?:st|nd|rd|th)?\s+(?:%s)[a-z]*|(?:%s)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?)\b"
                  % ("|".join(MONTHS), "|".join(MONTHS), "|".join(MONTHS)), re.I)
COOLDOWN_LINES = 6


def parse_day(value) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def fmt_day(d: Optional[date]) -> str:
    return f"{d:%a} {d.day} {d:%b}" if d else ""


def money(v, cur: str = "$") -> str:
    if v is None:
        return ""
    return f"{cur}{v:,.0f}"


def words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", (text or "").lower()) if w not in STOP and len(w) > 2]


def due_from(text: str, on: date) -> Tuple[Optional[date], str]:
    """The first deadline phrase in a line and the calendar date it means, counted from the call date."""
    hits = list(WHEN.finditer(text or ""))
    if not hits:
        return None, ""
    m = hits[-1]  # "I'll chase IT today and get you the keys by Monday": the deadline is the last phrase
    phrase = m.group(0)
    p = phrase.lower()
    if p.startswith("end of") and "tomorrow" in p:
        return on + timedelta(days=1), phrase
    if p in ("today", "tonight") or p.startswith("end of the day") or p.startswith("end of day"):
        return on, phrase
    if p == "tomorrow":
        return on + timedelta(days=1), phrase
    if "week" in p:
        return on + timedelta(days=(4 - on.weekday()) % 7 + (7 if "next" in p else 0)), phrase
    mm = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})", p) or re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})", p)
    if mm:
        a, b = mm.group(1), mm.group(2)
        day_s, mon_s = (a, b) if a.isdigit() else (b, a)
        if mon_s[:3] in MONTHS:
            mon = MONTHS.index(mon_s[:3]) + 1
            year = on.year + (1 if mon < on.month else 0)
            try:
                return date(year, mon, int(day_s)), phrase
            except ValueError:
                return None, phrase
    first = p.split()[0]
    if first in DAYS:
        ahead = (DAYS.index(first) - on.weekday()) % 7 or 7
        return on + timedelta(days=ahead), phrase
    return None, phrase


# ----------------------------------------------------------------------------- the account pack


@dataclass
class Item:
    id: str
    kind: str
    title: str
    status: str = ""
    owner: str = ""
    due: Optional[date] = None
    detail: str = ""
    quote: str = ""
    source: str = ""
    keywords: List[str] = field(default_factory=list)
    amount: Optional[float] = None
    url: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status, "owner": self.owner,
                "due": self.due.isoformat() if self.due else "", "due_label": fmt_day(self.due), "detail": self.detail,
                "quote": self.quote, "source": self.source, "amount": self.amount, "url": self.url}


@dataclass
class Account:
    id: str
    name: str
    lead: str = ""
    summary: str = ""
    people: List[dict] = field(default_factory=list)
    budget: dict = field(default_factory=dict)
    sow_in: List[str] = field(default_factory=list)
    sow_out: List[str] = field(default_factory=list)
    items: List[Item] = field(default_factory=list)
    calls: List[dict] = field(default_factory=list)
    source: str = ""

    def item(self, item_id: str) -> Optional[Item]:
        key = (item_id or "").strip().upper()
        return next((i for i in self.items if i.id.upper() == key), None)

    def person_names(self) -> List[str]:
        return [p.get("name", "") for p in self.people if p.get("name")]

    def metrics(self, on: date) -> dict:
        b = self.budget or {}
        hb, hu = b.get("hours_budget"), b.get("hours_used")
        cv, billed = b.get("contract_value"), b.get("billed_to_date")
        renewal = parse_day(b.get("renewal_date"))
        out = {"currency": b.get("currency", "$"), "contract_value": cv, "billed_to_date": billed,
               "hours_budget": hb, "hours_used": hu,
               "hours_left": (hb - hu) if isinstance(hb, (int, float)) and isinstance(hu, (int, float)) else None,
               "burn_pct": round(100.0 * hu / hb) if isinstance(hb, (int, float)) and hb and isinstance(hu, (int, float)) else None,
               "billed_pct": round(100.0 * billed / cv) if isinstance(cv, (int, float)) and cv and isinstance(billed, (int, float)) else None,
               "renewal_date": renewal.isoformat() if renewal else "", "renewal_label": fmt_day(renewal),
               "renewal_days": (renewal - on).days if renewal else None, "renewal_value": b.get("renewal_value"),
               "monthly_fee": b.get("monthly_fee")}
        open_items = [i for i in self.items if i.status.lower() not in ("done", "closed", "kept", "paid")]
        out["open_tickets"] = sum(1 for i in open_items if i.kind == "ticket")
        out["blocked_tickets"] = sum(1 for i in open_items if i.kind == "ticket" and "block" in i.status.lower())
        out["open_promises"] = sum(1 for i in open_items if i.kind == "promise")
        out["missed_promises"] = sum(1 for i in self.items if i.kind == "promise" and i.status.lower() == "missed")
        out["open_risks"] = sum(1 for i in open_items if i.kind == "risk")
        return out

    def text_corpus(self) -> str:
        """Everything in the pack as plain text: the source that numbers and dates are checked against."""
        parts = [self.name, self.summary, json.dumps(self.budget, ensure_ascii=False)]
        parts += [f"{p.get('name','')} {p.get('role','')} {p.get('notes','')}" for p in self.people]
        parts += self.sow_in + self.sow_out
        for i in self.items:
            parts.append(" ".join(str(x) for x in (i.id, i.title, i.status, i.owner, i.due.isoformat() if i.due else "",
                                                  fmt_day(i.due), i.detail, i.quote, i.source, i.amount if i.amount is not None else "")))
        b = self.budget or {}
        d = parse_day(b.get("renewal_date"))
        if d:
            parts.append(fmt_day(d))
        hb, hu = b.get("hours_budget"), b.get("hours_used")
        if isinstance(hb, (int, float)) and isinstance(hu, (int, float)):
            parts.append(f"hours left {hb - hu:.0f}, {round(100.0 * hu / hb) if hb else 0}% used")
        return "\n".join(parts)

    def to_dict(self, on: date) -> dict:
        return {"id": self.id, "name": self.name, "lead": self.lead, "summary": self.summary, "people": self.people,
                "budget": self.budget, "metrics": self.metrics(on), "sow_in": self.sow_in, "sow_out": self.sow_out,
                "items": [i.to_dict() for i in self.items], "calls": self.calls, "source": self.source}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "account"


def account_from_dict(d: dict, source: str = "") -> Account:
    if not isinstance(d, dict) or not isinstance(d.get("name"), str) or not d["name"].strip():
        raise ValueError("an account needs at least a name")
    for key in ("items", "people", "calls"):
        if d.get(key) is not None and not isinstance(d[key], list):
            raise ValueError(f"{key} must be a list")
    if d.get("sow") is not None and not isinstance(d["sow"], dict):
        raise ValueError("sow must be an object")
    if d.get("budget") is not None and not isinstance(d["budget"], dict):
        raise ValueError("budget must be an object")
    for key, value in (d.get("budget") or {}).items():
        if key in ("hours_budget", "hours_used", "contract_value", "billed_to_date", "renewal_value", "monthly_fee"):
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
                raise ValueError(f"budget.{key} must be a non-negative finite number")
    for key in ("in_scope", "out_of_scope"):
        if (d.get("sow") or {}).get(key) is not None and not isinstance(d["sow"][key], list):
            raise ValueError(f"sow.{key} must be a list")
    for person in d.get("people") or []:
        if not isinstance(person, dict) or not isinstance(person.get("name"), str) or not person["name"].strip():
            raise ValueError("each person needs a text name")
    for call in d.get("calls") or []:
        if not isinstance(call, dict) or any(not isinstance(call.get(k, ""), str) for k in ("when", "title")):
            raise ValueError("calls must be objects with text titles and dates")
        if call.get("attendees") is not None and (not isinstance(call["attendees"], list) or any(not isinstance(x, str) for x in call["attendees"])):
            raise ValueError("call attendees must be a list of names")
    items = []
    for n, raw in enumerate(d.get("items") or [], 1):
        if not isinstance(raw, dict) or not raw.get("title"):
            continue
        if raw.get("keywords") is not None and not isinstance(raw["keywords"], list):
            raise ValueError("record keywords must be a list")
        kind = str(raw.get("kind", "note")).lower()
        kind = kind if kind in KINDS else "note"
        amount = raw.get("amount")
        items.append(Item(id=str(raw.get("id") or f"{kind[0].upper()}-{n}"), kind=kind, title=str(raw["title"]),
                          status=str(raw.get("status", "")), owner=str(raw.get("owner", "")), due=parse_day(raw.get("due")),
                          detail=str(raw.get("detail", "")), quote=str(raw.get("quote", "")), source=str(raw.get("source", "")),
                          keywords=[str(k).lower() for k in (raw.get("keywords") or []) if str(k).strip()],
                          amount=float(amount) if isinstance(amount, (int, float)) else None, url=str(raw.get("url", ""))))
    sow = d.get("sow") or {}
    return Account(id=str(d.get("id") or slug(d["name"])), name=str(d["name"]).strip(), lead=str(d.get("lead", "")),
                   summary=str(d.get("summary", "")), people=[p for p in (d.get("people") or []) if isinstance(p, dict)],
                   budget=d.get("budget") if isinstance(d.get("budget"), dict) else {},
                   sow_in=[str(x) for x in sow.get("in_scope") or []], sow_out=[str(x) for x in sow.get("out_of_scope") or []],
                   items=items, calls=[c for c in (d.get("calls") or []) if isinstance(c, dict)], source=source)


def load_accounts(folder: Path, notes: List[str]) -> List[Account]:
    out: List[Account] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            out.append(account_from_dict(json.loads(path.read_text(encoding="utf-8")), source=path.name))
        except (ValueError, OSError) as exc:
            notes.append(f"Skipped {path.name}: {exc}")
    return out


def tickets_from_csv(text: str) -> List[dict]:
    """A ticket export (Jira, Linear, Asana CSV) -> item dicts. Needs a key/id and a summary/title column."""
    import csv
    import io

    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows:
        low = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        key = low.get("issue key") or low.get("key") or low.get("id")
        title = low.get("summary") or low.get("title") or low.get("name")
        if not key or not title:
            continue
        out.append({"id": key, "kind": "ticket", "title": title, "status": low.get("status", ""),
                    "owner": low.get("assignee", "") or low.get("owner", ""), "due": (low.get("due date") or low.get("due") or "")[:10],
                    "detail": low.get("description", "")[:600]})
    return out


# ----------------------------------------------------------------------------- live matching


@dataclass
class Card:
    id: str
    kind: str
    title: str
    line: int
    ref: str = ""
    fields: List[List[str]] = field(default_factory=list)
    detail: str = ""
    quote: str = ""
    source: str = ""
    say: str = ""
    tone: str = "info"  # info | warn | bad | good
    url: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "kind_label": KIND_LABEL.get(self.kind, self.kind.title()), "title": self.title,
                "line": self.line, "ref": self.ref, "fields": self.fields, "detail": self.detail, "quote": self.quote,
                "source": self.source, "say": self.say, "tone": self.tone, "url": self.url}


def _item_card(item: Item, line: int, on: date) -> Card:
    f: List[List[str]] = []
    if item.status:
        f.append(["Status", item.status])
    if item.owner:
        f.append(["Owner", item.owner])
    if item.due:
        late = item.due < on and item.status.lower() not in ("done", "kept", "paid", "closed")
        f.append(["Due", fmt_day(item.due) + (" (overdue)" if late else "")])
    if item.amount is not None:
        f.append(["Amount", money(item.amount)])
    st = item.status.lower()
    tone = "bad" if ("block" in st or st == "missed" or (item.kind == "risk" and st in ("high", "open-high"))) else \
        "warn" if item.kind in ("risk", "promise") or (item.due and item.due < on and st not in ("done", "kept", "paid")) else \
        "good" if st in ("done", "kept", "paid") else "info"
    if item.kind == "ticket":
        say = f"{item.id} ({item.title}) is {item.status or 'open'}" + (f" with {item.owner}" if item.owner else "") + \
              (f", due {fmt_day(item.due)}" if item.due else "") + "." + (f" {item.detail}" if "block" in st and item.detail else "")
    elif item.kind == "promise":
        say = (f"Own it: we promised \"{item.title}\" for {fmt_day(item.due)} and missed it. Give a new date you can keep."
               if st == "missed" else f"Confirm where \"{item.title}\" stands" + (f" (due {fmt_day(item.due)})." if item.due else "."))
    elif item.kind == "risk":
        say = "Acknowledge the concern first. " + (item.detail or "")
    elif item.kind == "decision":
        say = f"Remind them what was agreed: {item.title}" + (f" ({item.source})." if item.source else ".")
    elif item.kind == "invoice":
        say = f"{item.title}: {item.status or 'open'}" + (f", {money(item.amount)}" if item.amount is not None else "") + \
              (f", due {fmt_day(item.due)}." if item.due else ".")
    else:
        say = item.detail or item.title
    return Card(id=f"c{line}-{item.id}", kind=item.kind, title=f"{item.id} · {item.title}" if item.kind == "ticket" else item.title,
                line=line, ref=item.id, fields=f, detail=item.detail, quote=item.quote, source=item.source, say=say.strip(), tone=tone,
                url=item.url)


def _budget_card(acc: Account, line: int, on: date, kind: str = "budget", text: str = "") -> Card:
    m = acc.metrics(on)
    cur = m["currency"]
    f: List[List[str]] = []
    if m["contract_value"] is not None:
        f.append(["Contract", money(m["contract_value"], cur)])
    if m["billed_to_date"] is not None:
        f.append(["Billed", f"{money(m['billed_to_date'], cur)}" + (f" ({m['billed_pct']}%)" if m["billed_pct"] is not None else "")])
    if m["hours_left"] is not None:
        f.append(["Hours left", f"{m['hours_left']:,.0f} of {m['hours_budget']:,.0f} ({m['burn_pct']}% used)"])
    if m["renewal_date"]:
        f.append(["Renewal", f"{m['renewal_label']}" + (f", in {m['renewal_days']} days" if m["renewal_days"] is not None else "") +
                  (f", {money(m['renewal_value'], cur)}" if m["renewal_value"] else "")])
    if kind == "scope":
        out_hit = next((x for x in acc.sow_out if set(words(x)) & set(words(text))), "")
        f.insert(0, ["SOW", "Not in scope: " + out_hit if out_hit else "Not listed in the statement of work"])
        hours = f"{m['hours_left']:,.0f} hours left" if m["hours_left"] is not None else "the remaining budget"
        say = f"Happy to scope it. It's outside the current statement of work and we have {hours}, so I'll send a short change request."
        return Card(id=f"c{line}-scope", kind="scope", title="Scope request: new work asked for", line=line, fields=f,
                    detail="Log it as a change request. Do not agree to it on the call.", say=say, tone="warn")
    bits = []
    if m["renewal_value"] and m["renewal_date"]:
        bits.append(f"The {money(m['renewal_value'], cur)} renewal is due {m['renewal_label']}")
    if m["hours_left"] is not None:
        bits.append(f"{m['hours_left']:,.0f} of {m['hours_budget']:,.0f} hours are left")
    return Card(id=f"c{line}-budget", kind="budget", title=f"{acc.name}: budget and renewal", line=line, fields=f,
                say=("; ".join(bits) + ".") if bits else "Check the budget before committing to anything new.",
                tone="warn" if (m["renewal_days"] is not None and m["renewal_days"] <= 30) else "info")


class Matcher:
    """Keeps track of what was already shown, so a card does not pop up again on every mention."""

    def __init__(self, acc: Account, on: date, team: List[str]):
        self.acc = acc
        self.on = on
        self.team = [t.lower() for t in team]
        self.last_shown: Dict[str, int] = {}

    def side_of(self, speaker: str) -> str:
        s = (speaker or "").strip().lower()
        if not s:
            return "them"
        if s in ("me", "you", "us") or s in self.team or any(t.split()[0] == s.split()[0] for t in self.team if t):
            return "us"
        p = next((p for p in self.acc.people if p.get("name", "").lower() == s), None)
        if p is not None:
            return "us" if p.get("side") == "team" else "them"
        return "them"

    def _fresh(self, key: str, line: int) -> bool:
        last = self.last_shown.get(key)
        if last is not None and line - last < COOLDOWN_LINES:
            return False
        self.last_shown[key] = line
        return True

    def score(self, item: Item, text: str, toks: set) -> int:
        low = text.lower()
        s = 0
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(item.id.lower()) + r"(?![A-Za-z0-9])", low):
            s += 4
        for k in item.keywords:
            if k and k in low:
                s += 2
        title_words = set(words(item.title))
        s += len(title_words & toks) if not item.keywords else 0
        return s

    def match(self, line: int, speaker: str, text: str) -> Tuple[List[Card], List[dict]]:
        """Cards for this line, plus 'signals' (question, promise, decision, scope, escalation) for the wrap-up."""
        side = self.side_of(speaker)
        toks = set(words(text))
        cards: List[Card] = []
        signals: List[dict] = []
        scored = sorted(((self.score(i, text, toks), n, i) for n, i in enumerate(self.acc.items)), key=lambda x: (-x[0], x[1]))
        for s, _, item in scored:
            if s < 2 or len(cards) >= 3:
                continue
            if self._fresh(item.id, line):
                cards.append(_item_card(item, line, self.on))
        if side == "them" and SCOPE.search(text):
            cards.insert(0, _budget_card(self.acc, line, self.on, "scope", text))
            signals.append({"type": "scope", "line": line, "speaker": speaker, "text": text})
        elif MONEY.search(text) and self._fresh("budget", line):
            cards.append(_budget_card(self.acc, line, self.on))
        if side == "them" and ESCALATION.search(text):
            signals.append({"type": "escalation", "line": line, "speaker": speaker, "text": text})
            if self._fresh("alert", line):
                cards.insert(0, Card(id=f"c{line}-alert", kind="alert", title="Escalation: the client is losing confidence", line=line,
                                     quote=text, say="Don't defend. Acknowledge it, name the cause, and commit to a dated plan.", tone="bad"))
        if side == "them" and QUESTION.search(text):
            signals.append({"type": "question", "line": line, "speaker": speaker, "text": text})
            if not cards:
                cards.append(Card(id=f"c{line}-q", kind="question", title="They asked a question", line=line, quote=text,
                                  say="Answer directly. If you don't know, say when you will confirm.", tone="info"))
        m = PROMISE.search(text)
        if m:
            due, phrase = due_from(text[m.start():], self.on)
            signals.append({"type": "promise", "line": line, "speaker": speaker, "side": side, "text": text,
                            "due": due.isoformat() if due else "", "due_text": phrase})
            cards.append(Card(id=f"c{line}-promise", kind="captured", title=f"Promise captured: {speaker or 'speaker'}", line=line,
                              quote=text, fields=[["Due", fmt_day(due) if due else "no date said"]],
                              say="" if due or side == "them" else "Put a date on it before the call ends.", tone="good" if due else "warn"))
        elif DECISION.search(text):
            due, phrase = due_from(text, self.on)
            signals.append({"type": "decision", "line": line, "speaker": speaker, "text": text, "due": due.isoformat() if due else ""})
            cards.append(Card(id=f"c{line}-decision", kind="captured", title="Decision captured", line=line, quote=text,
                              fields=[["When", fmt_day(due)]] if due else [], tone="good"))
        return cards, signals
