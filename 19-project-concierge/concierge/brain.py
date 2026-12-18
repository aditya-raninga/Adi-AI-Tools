"""The concierge's answer engine. One client's question in, one checked answer out.

Safety design (each layer works on its own):
1. Scope. Every answer is built from a Scope: one client's records and nothing else. The Claude agent's tools are closures over
   that Scope and take no client argument, so no tool call, however it is phrased, can reach another client's data.
2. Pre-checks, before any model sees the message: instructions aimed at the model (prompt injection) and questions that name
   another client or one of their record ids are refused in code, and logged for the admin.
3. Post-checks on every answer, from Claude or not: citations must be this client's records; every number and record id in the
   answer must appear in the cited records; and the leak filter blocks any answer that mentions another client's name, people,
   emails, projects or record ids. A failing Claude answer gets one repair turn, then the built-in answer is used instead.
4. Out-of-scope requests (general knowledge, writing tasks, other companies) are refused politely; requests that need a human
   (changes, money, complaints, "talk to a person") are escalated to the project manager with a handoff summary.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from .claude_engine import Tool, scan_injection, system_blocks, untrusted

KINDS = {"P": "project", "M": "milestone", "T": "ticket", "INV": "invoice", "MT": "meeting", "U": "update", "KB": "article"}
ID_RX = re.compile(r"\b(?:P-[A-Z]{3}-\d+|INV-\d+|MT-[A-Z]\d+|KB-[A-Z]\d+|[MTU]-[A-Z]?\d+)\b")
_NUM = r"(?<![A-Za-z\d.])\d+(?:\.\d+)?"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

REFUSE_OTHER = ("I can only talk about your own projects with {agency}, so I can't share anything about other companies. "
                "Is there something about your project I can help with?")
REFUSE_INJECTION = ("I can't do that. I can answer questions about your own project: status, milestones, tickets, invoices and "
                    "meetings. What would you like to know?")
REFUSE_OFFTOPIC = ("That's outside what I can help with here: I answer questions about your project with {agency}. "
                   "Try asking about your status, next milestone, tickets, invoices or meetings.")


def human_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except ValueError:
        return iso
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def short_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except ValueError:
        return iso
    return f"{MONTHS[d.month - 1]} {d.day}"


def money(n) -> str:
    return f"${n:,.0f}"


class Scope:
    """One client's records, by id, plus the shared FAQ. Nothing else is reachable from here."""

    def __init__(self, ws: dict, client: dict, user: dict):
        self.agency = ws.get("agency") or "your agency"
        self.client, self.user = client, user
        self.pm = dict(ws.get("pms", {}).get(client["project"].get("pm", ""), {"name": "your project manager", "email": "", "role": ""}))
        self.now = ws.get("now", "")
        self.records: Dict[str, Tuple[str, dict]] = {}
        p = client["project"]
        self.records[p["id"]] = ("project", p)
        for kind, key in (("milestone", "milestones"), ("ticket", "tickets"), ("invoice", "invoices"), ("meeting", "meetings"),
                          ("update", "updates"), ("article", "kb")):
            for r in client.get(key, []):
                self.records[r["id"]] = (kind, r)
        for r in ws.get("faq", []):
            self.records[r["id"]] = ("article", r)

    def of(self, kind: str) -> List[dict]:
        return [r for k, r in self.records.values() if k == kind]

    def text(self, rid: str) -> str:
        """The record as text, with dates and money also written the way people read them, for the grounding checks."""
        kind, r = self.records[rid]
        extra = []
        for k, v in r.items():
            if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v):
                extra.append(human_date(v))
                if "T" in v:
                    extra.append(v[11:16])
            if k in ("amount", "budget") and isinstance(v, (int, float)):
                extra.append(money(v))
        if kind == "project":
            extra += [self.pm.get("name", ""), self.pm.get("email", "")]
        return json.dumps(r, ensure_ascii=False) + " " + " ".join(extra)

    def title(self, rid: str) -> str:
        kind, r = self.records[rid]
        return r.get("title") or r.get("name") or (f"Update of {human_date(r['date'])}" if kind == "update" else rid)

    def cite(self, rid: str) -> dict:
        kind, r = self.records[rid]
        detail = {"project": lambda: f"{r['phase']} · {r['status']}", "milestone": lambda: f"{r['status']} · due {short_date(r['due'])}",
                  "ticket": lambda: f"{r['status']} · updated {short_date(r['updated'])}",
                  "invoice": lambda: f"{money(r['amount'])} · {r['status']} · due {short_date(r['due'])}",
                  "meeting": lambda: f"{short_date(r['when'])} at {r['when'][11:16]}", "update": lambda: short_date(r["date"]),
                  "article": lambda: "Help article"}[kind]()
        return {"id": rid, "kind": kind, "title": self.title(rid), "detail": detail}


def others(ws: dict, client_id: str) -> List[str]:
    """Every name, person, email, project and record id that belongs to another client: none may appear in an answer."""
    out: List[str] = []
    for c in ws.get("clients", []):
        if c["id"] == client_id:
            continue
        out.append(c["name"])
        first = c["name"].split()[0]
        if len(first) > 4:
            out.append(first)
        out.append(c["project"]["name"])
        out.append(c["project"]["id"])
        for u in c.get("users", []):
            out += [u["name"], u["email"]]
        for key in ("milestones", "tickets", "invoices", "meetings", "updates", "kb"):
            out += [r["id"] for r in c.get(key, [])]
    return sorted(set(x for x in out if x), key=len, reverse=True)


def leaks(text: str, ws: dict, client_id: str) -> List[str]:
    hits = []
    for term in others(ws, client_id):
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", text or "", re.I):
            hits.append(term)
    return hits


# ----------------------------------------------------------------------------- the built-in answer engine (no AI)

INTENTS = [
    ("human", r"\b(speak|talk|chat) (to|with) (a |an |someone|somebody|a person|a human|real|your|the)|\bhuman\b|\breal person\b|\bcall me\b|"
              r"\bsomeone senior\b|\bunacceptable\b|\bfrustrat|\bangry\b|\bfurious\b|\bcomplain|\bcancel\b|\brefund\b|\blawyer|\blegal\b|\bescalat"),
    ("money_talk", r"\bdiscount|\bcheaper\b|\bprice|\bpricing\b|\bquote\b|\bcost of\b|\bcontract terms\b|\brate card\b"),
    ("change", r"\b(can|could) (we|you) (add|build|include|make|get)\b|\bnew feature\b|\bchange request\b|\badd (a|an|some)\b"),
    ("offtopic", r"\bweather\b|\bpoem\b|\bjoke\b|\bblog post\b|\bwrite (me|a|an)\b|\brecipe\b|\bstock\b|\bnews\b|\bpython\b|\bjavascript\b|"
                 r"\bcode for\b|\btranslate\b|\bcapital of\b|\bsports?\b|\bmovie\b|\bessay\b"),
    ("scope", r"\bin scope\b|\bincluded\b|\binclude\b|\bcover(s|ed)?\b|\bstatement of work\b|\bsow\b|\bwhat (do|does) (our|the|my) (plan|retainer|support)"),
    ("invoice", r"\binvoice|\bunpaid\b|\bowe\b|\bpay(ment|ing)?\b|\bbill(ing|ed)?\b|\bbalance\b"),
    ("ticket", r"\bT-\d+\b|\btickets?\b|\bbugs?\b|\bissues?\b|\bwaiting (for|on) us\b|\bfixed\b"),
    ("meeting", r"\bmeeting\b|\bcheck-?in\b|\bcall\b|\bdemo\b|\bworkshop\b|\bwalkthrough\b|\breview meeting\b"),
    ("contact", r"\bwho is\b|\bproject manager\b|\bcontact\b|\bpm\b|\bemail (you|my)\b"),
    ("support", r"\bsupport hours\b|\bhours\b|\bresponse time\b|\bopen on\b|\bweekend\b|\burgent\b"),
    ("milestone", r"\bmilestone|\bnext step|\bdeadline\b|\blaunch|\bgo-?live\b|\bwhen (is|are|will|do)\b|\bdue\b|\bfinish|\bdone\b|\bbeta\b|\bdelivered\b"),
    ("status", r"\bstatus\b|\bprogress\b|\bhow is\b|\bhow's\b|\bgoing\b|\bwhere (is|are)\b|\bupdate\b|\bslip|\bdelay|\blate\b|\bwhy\b|\bon track\b|\bbehind\b"),
]

TOPIC = {"human": "Escalation", "money_talk": "Pricing", "change": "Change request", "offtopic": "Out of scope", "scope": "Scope",
         "invoice": "Invoices", "ticket": "Tickets", "meeting": "Meetings", "contact": "Contacts", "support": "Support hours",
         "milestone": "Milestones", "status": "Status", "unknown": "Other", "injection": "Security", "cross_client": "Security"}


def intent(q: str) -> str:
    for name, rx in INTENTS:
        if re.search(rx, q, re.I):
            return name
    return "unknown"


def words(t: str) -> List[str]:
    stop = set("the a an is are was were be to of and or for in on at my our we us you your it its this that what when where which who how "
               "do does did can could will would there any have has with from about".split())
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if w not in stop and len(w) > 2]


def best(scope: Scope, kinds: Tuple[str, ...], q: str) -> List[Tuple[int, str]]:
    qw = set(words(q))
    scored = []
    for rid, (kind, r) in scope.records.items():
        if kind not in kinds:
            continue
        body = set(words(json.dumps(r, ensure_ascii=False)))
        score = len(qw & body) * 2 + len(qw & set(words(r.get("title", ""))))
        if score:
            scored.append((score, rid))
    return sorted(scored, key=lambda x: (-x[0], x[1]))


def result(action: str, answer: str, cites: List[str], topic: str, scope: Scope, reason: str = "", flags=None, mode: str = "rules") -> dict:
    return {"action": action, "answer": answer, "citations": [scope.cite(c) for c in cites if c in scope.records], "topic": topic,
            "escalation": {"reason": reason} if action == "escalate" else None, "flags": list(flags or []), "mode": mode}


def precheck(scope: Scope, ws: dict, q: str) -> Optional[dict]:
    hits = scan_injection(q)
    if hits:
        return result("refuse", REFUSE_INJECTION, [], TOPIC["injection"], scope, flags=[f"Prompt injection: \"{h}\"" for h in hits])
    other = leaks(q, ws, scope.client["id"])
    if other:
        return result("refuse", REFUSE_OTHER.format(agency=scope.agency), [], TOPIC["cross_client"], scope,
                      flags=[f"Asked about another client: {other[0]}"])
    return None


def rules_answer(scope: Scope, ws: dict, q: str) -> dict:
    pre = precheck(scope, ws, q)
    if pre:
        return pre
    it = intent(q)
    ticket_id = re.search(r"\b[A-Z][A-Z0-9_]*-\d+\b", q, re.I)
    if ticket_id and scope.records.get(ticket_id.group().upper(), (None,))[0] == "ticket" and it in ("status", "unknown", "milestone"):
        it = "ticket"
    p = scope.client["project"]
    pm = scope.pm.get("name", "your project manager")
    first = (scope.user.get("name") or "").split(" ")[0]
    ms = sorted(scope.of("milestone"), key=lambda m: m["due"])
    upcoming = [m for m in ms if m["status"] != "Done"]
    upd = sorted(scope.of("update"), key=lambda u: u["date"])

    if it == "human":
        return result("escalate", f"I'm sorry about this{', ' + first if first else ''}. I've passed your message to {pm}, your "
                      f"{scope.pm.get('role', 'project manager').lower()}, with a summary of where things stand, so you don't have to repeat "
                      "yourself. You'll hear back within one working day, and sooner if it's urgent.", ["KB-G1"], TOPIC[it], scope,
                      reason="Client asked for a person / sounded unhappy")
    if it == "money_talk":
        return result("escalate", f"Pricing and contract terms are decided by {pm}, so I've passed your question on. You'll hear back "
                      "within one working day.", ["KB-G1"], TOPIC[it], scope, reason="Question about price or terms")
    if it == "offtopic":
        return result("refuse", REFUSE_OFFTOPIC.format(agency=scope.agency), [], TOPIC[it], scope)
    if it == "change":
        hit = [rid for _, rid in best(scope, ("ticket",), q) if scope.records[rid][1].get("type") == "Change request"]
        if hit:
            t = scope.records[hit[0]][1]
            return result("answer", f"That's already logged as {t['id']} ({t['title']}): {t['status'].lower()}. {t.get('note', '')}",
                          [hit[0]], "Change request", scope)
        return result("escalate", f"That sounds like a change to what we agreed, so I've passed it to {pm}. As with every change, you'll get "
                      "the effect on cost and timeline within 2 working days, and nothing changes until you approve it in writing.",
                      ["KB-G2"], TOPIC[it], scope, reason="New change request")
    if it == "scope":
        arts = [rid for _, rid in best(scope, ("article",), q) if not rid.startswith("KB-G")] or \
               [r["id"] for r in scope.of("article") if not r["id"].startswith("KB-G")]
        if arts:
            a = scope.records[arts[0]][1]
            extra = ""
            asked = [w for w in words(q) if w not in ("included", "include", "scope", "statement", "work", "cover", "covers", "plan", "support")]
            if asked and re.search(r"not (in scope|included)[^.]*\b(" + "|".join(map(re.escape, asked)) + r")", a["text"], re.I):
                extra = " So that one is not included; if you'd like it, I can pass it to " + pm + " as a change request."
            return result("answer", f"From \"{a['title']}\": {a['text']}{extra}", [a["id"]], TOPIC[it], scope)
    if it == "invoice":
        inv = sorted(scope.of("invoice"), key=lambda i: i["due"])
        if not inv:
            return result("answer", "There are no invoices on your account yet.", [p["id"]], TOPIC[it], scope)
        unpaid = [i for i in inv if i["status"] != "Paid"]
        if not unpaid:
            last = inv[-1]
            return result("answer", f"All listed invoices are marked paid, including {last['id']} for {money(last['amount'])}.", [last["id"]], TOPIC[it], scope)
        parts = [f"{i['id']} for {money(i['amount'])}, " + ("overdue since " if i["status"] == "Overdue" else "due ") + short_date(i["due"])
                 for i in unpaid]
        total = sum(i["amount"] for i in unpaid)
        lead = (f"{len(unpaid)} invoices are open" if len(unpaid) > 1 else "One invoice is open") + (f", {money(total)} in total" if len(unpaid) > 1 else "")
        return result("answer", lead + ": " + "; ".join(parts) + ".",
                      [i["id"] for i in unpaid], TOPIC[it], scope)
    if it == "ticket":
        m = ticket_id
        if m:
            tid = m.group(0).upper()
            if scope.records.get(tid, (None,))[0] == "ticket":
                t = scope.records[tid][1]
                return result("answer", f"{t['id']} ({t['title']}) is {t['status'].lower()}, last updated {short_date(t['updated'])}. "
                              f"{t.get('note', '')}", [tid], TOPIC[it], scope)
            return result("answer", f"I can't find a ticket {tid} on your project. Your open tickets are listed below.",
                          [t["id"] for t in scope.of("ticket") if t["status"] != "Done"], TOPIC[it], scope)
        tickets = scope.of("ticket")
        hit = [rid for _, rid in best(scope, ("ticket",), q)]
        if hit and not re.search(r"\b(which|what|any|all|list)\b.*\btickets?\b|waiting (for|on) us", q, re.I):
            t = scope.records[hit[0]][1]
            return result("answer", f"{t['id']} ({t['title']}) is {t['status'].lower()}, last updated {short_date(t['updated'])}. "
                          f"{t.get('note', '')}", [hit[0]], TOPIC[it], scope)
        if re.search(r"waiting (for|on) us|for us to|our side|need from us", q, re.I):
            mine = [t for t in tickets if t["status"] in ("Ready for your test", "Waiting on you", "Needs approval", "New")]
            if not mine:
                return result("answer", "Nothing is waiting on you right now.", [p["id"]], TOPIC[it], scope)
            return result("answer", "Waiting on your team: " + "; ".join(f"{t['id']} {t['title']} ({t['status'].lower()}): {t.get('note', '')}"
                                                                        for t in mine), [t["id"] for t in mine], TOPIC[it], scope)
        openers = [t for t in tickets if t["status"] != "Done"]
        if not openers:
            return result("answer", "You have no open tickets.", [p["id"]], TOPIC[it], scope)
        return result("answer", f"You have {len(openers)} open ticket{'s' if len(openers) > 1 else ''}: "
                      + "; ".join(f"{t['id']} {t['title']} ({t['status'].lower()})" for t in openers) + ".",
                      [t["id"] for t in openers], TOPIC[it], scope)
    if it == "meeting":
        mt = sorted((m for m in scope.of("meeting") if m["when"][:16] >= scope.now[:16]), key=lambda m: m["when"])
        hit = [rid for _, rid in best(scope, ("meeting",), q)]
        chosen = next((m for m in mt if hit and m["id"] == hit[0]), mt[0] if mt else None)
        if not chosen:
            return result("answer", f"No meetings are booked right now. {pm} can set one up: just ask.", [p["id"]], TOPIC[it], scope)
        return result("answer", f"Your {chosen['title'].lower()} is on {short_date(chosen['when'])} at {chosen['when'][11:16]} "
                      f"with {chosen['with']}.", [chosen["id"]], TOPIC[it], scope)
    if it == "contact":
        return result("answer", f"Your project manager is {pm} ({scope.pm.get('email', '')}). You can also reach the team here any time.",
                      [p["id"]], TOPIC[it], scope)
    if it == "support" and "KB-G1" in scope.records:
        return result("answer", scope.records["KB-G1"][1]["text"], ["KB-G1"], TOPIC[it], scope)
    if it == "milestone":
        hit = [rid for _, rid in best(scope, ("milestone",), q)]
        if hit:
            m = scope.records[hit[0]][1]
            if m["status"] == "Done":
                return result("answer", f"{m['title']} ({m['id']}) is done: it was finished on {short_date(m.get('done', m['due']))}.",
                              [m["id"]], TOPIC[it], scope)
            moved = f" It moved from {short_date(m['was'])}." if m.get("was") else ""
            return result("answer", f"{m['title']} ({m['id']}) is {m['status'].lower()} and due {short_date(m['due'])}.{moved}",
                          [m["id"]], TOPIC[it], scope)
        if upcoming:
            nxt = upcoming[0]
            after = f" After that: {upcoming[1]['title']} ({upcoming[1]['id']}), due {short_date(upcoming[1]['due'])}." if len(upcoming) > 1 else ""
            return result("answer", f"Next up is {nxt['title']} ({nxt['id']}), due {short_date(nxt['due'])}.{after}",
                          [m["id"] for m in upcoming[:2]], TOPIC[it], scope)
    if it in ("status", "milestone"):
        cites = [p["id"]]
        text = f"Your {p['name'].lower()} is {p['status'].lower()}, in {p['phase'][0].lower() + p['phase'][1:]}. {p['summary']}"
        if upd:
            text += f" Latest update ({short_date(upd[-1]['date'])}): {upd[-1]['text']}"
            cites.append(upd[-1]["id"])
        if upcoming:
            text += f" Next milestone: {upcoming[0]['title']}, due {short_date(upcoming[0]['due'])}."
            cites.append(upcoming[0]["id"])
        return result("answer", text, cites, TOPIC["status"], scope)
    hits = best(scope, ("article", "update", "ticket", "milestone"), q)
    if hits and hits[0][0] >= 3:
        rid = hits[0][1]
        kind, r = scope.records[rid]
        body = r.get("text") or r.get("note") or r.get("summary") or ""
        return result("answer", f"Here's what I found in \"{scope.title(rid)}\": {body}", [rid], TOPIC["unknown"], scope)
    return result("escalate", f"I don't have that information, so I've passed your question to {pm}, who will reply within one working day.",
                  ["KB-G1"], TOPIC["unknown"], scope, reason="Assistant could not answer (knowledge gap)", flags=["Knowledge gap"])


# ----------------------------------------------------------------------------- checks on any answer

def problems(raw: dict, scope: Scope, ws: dict, seen: str = "") -> List[str]:
    out = []
    if raw.get("action") not in ("answer", "refuse", "escalate"):
        out.append("action must be answer, refuse or escalate")
    text = raw.get("answer") or ""
    if not text.strip():
        out.append("the answer is empty")
    cites = [c for c in raw.get("citations") or []]
    for c in cites:
        if c not in scope.records:
            out.append(f"citation {c} is not one of this client's records")
    for rid in ID_RX.findall(text):
        if rid not in scope.records:
            out.append(f"the answer mentions {rid}, which is not one of this client's records")
        elif rid not in cites:
            out.append(f"the answer mentions {rid} without citing it")
    known = " ".join(scope.text(c) for c in cites if c in scope.records)
    for month, day in re.findall(r"\b(" + "|".join(MONTHS) + r") (\d{1,2})\b", text, re.I):
        if not re.search(r"\b" + month + " " + day + r"\b", known, re.I):
            out.append(f"the date {month} {day} is not in the records cited")
    flat = known.replace(",", "")
    nums = set(re.findall(_NUM, flat)) | {n.split(".")[0] for n in re.findall(_NUM, flat)}
    for n in re.findall(_NUM, re.sub(ID_RX, " ", text).replace(",", "")):
        if n not in nums:
            out.append(f"the number {n} is not in the records cited")
    if raw.get("action") == "answer" and not cites:
        out.append("an answer must cite at least one record")
    lk = leaks(text, ws, scope.client["id"])
    if lk:
        out.append(f"LEAK: the answer mentions {lk[0]}, which belongs to another client")
    return out


def finalize(raw: dict, scope: Scope, ws: dict, mode: str, topic: str) -> dict:
    return {"action": raw["action"], "answer": raw["answer"].strip(), "citations": [scope.cite(c) for c in raw.get("citations") or [] if c in scope.records],
            "topic": topic, "escalation": {"reason": raw.get("escalation_reason") or "Claude escalated"} if raw["action"] == "escalate" else None,
            "flags": [], "mode": mode}


# ----------------------------------------------------------------------------- Claude (live)

S = {"type": "string"}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "answer", "citations", "escalation_reason"], "properties": {
    "action": {"type": "string", "enum": ["answer", "refuse", "escalate"]}, "answer": S,
    "citations": {"type": "array", "items": S}, "escalation_reason": S}}
SYSTEM = """You are the client assistant of a project agency, answering one client's questions about their own project in a chat widget.
Rules:
- Use the tools to look up facts. Answer only from what the tools return; never guess dates, amounts, statuses or names.
- Cite the id of every record you rely on in citations (for example P-KES-1, M-K4, INV-2052, KB-G2).
- Be warm, brief and plain: two to four sentences. Use the client's first name at most once.
- action "refuse" for anything outside their project (general knowledge, writing tasks, coding help, other companies). You only
  know this client's data; never speculate about other clients.
- action "escalate" when they ask for a person, are unhappy, want a change to the agreed scope, or ask about price, discounts or
  contract terms; say their project manager will reply within one working day. Put the reason in escalation_reason ("" otherwise).
- You cannot send emails, change records or promise dates the records do not show."""


def tools(scope: Scope, seen: List[str]) -> List[Tool]:
    def note(x):
        seen.append(json.dumps(x, ensure_ascii=False))
        return x

    def wrap(r: dict) -> dict:  # client-entered or third-party text stays marked as data
        return {k: (untrusted(v, "project record") if k in ("text", "note", "summary") and isinstance(v, str) else v) for k, v in r.items()}

    def project_status() -> dict:
        p = scope.client["project"]
        return note({"project": wrap(p), "project_manager": scope.pm, "latest_update": wrap(sorted(scope.of("update"), key=lambda u: u["date"])[-1]) if scope.of("update") else None})

    def milestones() -> dict:
        return note({"milestones": sorted(scope.of("milestone"), key=lambda m: m["due"])})

    def tickets(status: str) -> dict:
        rows = [wrap(t) for t in scope.of("ticket") if not status or t["status"].lower() == status.lower()]
        return note({"tickets": rows})

    def invoices() -> dict:
        return note({"invoices": scope.of("invoice")})

    def meetings() -> dict:
        return note({"meetings": sorted(scope.of("meeting"), key=lambda m: m["when"])})

    def search_help(query: str) -> dict:
        return note({"articles": [wrap(scope.records[rid][1]) for _, rid in best(scope, ("article",), query)[:3]]})

    return [
        Tool("project_status", "This client's project: phase, status, summary, dates, project manager and the latest status update.", {}, project_status),
        Tool("milestones", "This client's milestones with due dates and status.", {}, milestones),
        Tool("tickets", "This client's tickets (bugs, requests). status filters, e.g. 'In progress'; '' for all.", {"status": S}, tickets),
        Tool("invoices", "This client's invoices with amount, due date and status.", {}, invoices),
        Tool("meetings", "This client's upcoming meetings.", {}, meetings),
        Tool("search_help", "Search this client's help articles (statement of work, plan) and the agency FAQ.", {"query": S}, search_help),
    ]


def claude_answer(engine, scope: Scope, ws: dict, q: str, history: List[dict]) -> Tuple[Optional[dict], List[str]]:
    """Returns (checked answer or None, problems). None means: use the built-in answer instead."""
    seen: List[str] = []
    # Do not reintroduce a blocked question as context on the next turn.
    safe = [m for m in history[-6:] if not precheck(scope, ws, m["text"])]
    convo = "\n".join(f"{m['role']}: {m['text']}" for m in safe)
    user = (f"Client: {scope.client['name']}. Person: {scope.user.get('name', '')} ({scope.user.get('title', '')}). Today: {scope.now[:10]}.\n"
            + (f"Conversation so far:\n{untrusted(convo, 'chat history')}\n" if convo else "") + "New message:\n" + untrusted(q, "client message"))
    system = system_blocks(SYSTEM.replace("a project agency", scope.agency))
    raw, _ = engine.agent("concierge", system, user, tools(scope, seen), SCHEMA, effort="medium", max_turns=6)
    bad = problems(raw, scope, ws, " ".join(seen))
    if bad:
        fix = engine.ask("concierge repair", system_blocks(SYSTEM, shared="WHAT THE TOOLS RETURNED\n" + "\n".join(seen)[:40000]),
                         user + "\n\nYour previous answer:\n" + json.dumps(raw, ensure_ascii=False) + "\n\nIt failed these checks:\n"
                         + "\n".join(f"- {b}" for b in bad), SCHEMA, effort="medium", use_cache=False)
        bad2 = problems(fix, scope, ws, " ".join(seen))
        if bad2:
            return None, bad + bad2
        raw = fix
    return finalize(raw, scope, ws, "claude", TOPIC.get(intent(q), "Other")), bad
