"""Claude writes the plain-English summary and drafts the payment reminders.

The forecast, the danger weeks and the chase order are calculated without AI.
Claude only explains them and drafts reminders, through the Claude engine
(claude_engine.py): one drafting request per client (all of that client's overdue
invoices), optionally as one Message Batch, with the sending rules in a cached
shared block. Every draft is checked: it must name the right invoice, any amount it
mentions must be a real one, and it may not mention late fees or pausing work unless
you switched that on. A draft that fails goes back to Claude once with the exact
problems; only a draft that still fails is replaced by a plain template. The summary
is checked the same way (no amount that is not in the forecast). Nothing is ever sent.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from datetime import date, timedelta
from typing import Dict, List, Optional

from .claude_engine import Engine, GuardLog, system_blocks, untrusted
from .config import MODEL_PRICES
from .forecast import TONES, ChaseItem, Result, money_in_text

S = {"type": "string"}
DRAFT = {"type": "object", "additionalProperties": False, "required": ["subject", "body"], "properties": {"subject": S, "body": S}}

SUMMARY_SYSTEM = """You are an experienced fractional CFO writing for the founder of a small services business.

You are given a 13-week cash forecast already calculated from their invoices, payment history and costs by a Monte Carlo simulation of when each client pays: three cases per week (conservative = P10, base = P50, best = P90 closing cash) and the chance each week ends below the buffer, the cash buffer, the weeks cash falls below it, the invoices still unpaid in the worst week, and a ranked list of overdue invoices with the evidence for each.

Write:
- summary: three or four plain sentences: where cash really stands, the week that matters and why, and what happens if nothing changes. Use the numbers given; never invent one.
- this_week: three short actions for this week, most important first. Name the clients and invoices.
- chase_notes: for each overdue invoice listed, one sentence on how to approach it, using the evidence (payment pattern, size of client, sentiment, reminders already sent). Use the invoice number exactly as given.

Direct, plain English, no filler, no jargon."""

SUMMARY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["summary", "this_week", "chase_notes"],
    "properties": {
        "summary": S,
        "this_week": {"type": "array", "items": S},
        "chase_notes": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["invoice", "note"],
                                                    "properties": {"invoice": S, "note": S}}},
    },
}

REMINDER_SYSTEM = """You draft payment reminder emails for the founder of a small services business. The founder reviews and sends them; you never send anything.

You are given one client's overdue invoices. For EACH invoice, write three versions (give the invoice number exactly as shown):
- friendly: warm and brief. Assume it's an oversight. Ask when it's scheduled for payment.
- firm: clear and polite. State how overdue it is and ask for a payment date by a specific day. Offer to fix anything holding it up (a missing PO, a question about the work).
- final: serious and short. State the amount and how overdue it is, and ask for payment or a firm date by a specific day. Suggest a call.

Rules:
- Use the invoice number and the amounts exactly as given. Do not mention any other amount.
- Address the contact by first name if given, otherwise "Hi there".
- Sign off with the sender's name and company as given.
- Late fees, interest or pausing work: mention them only if the instructions say so, and only in the final version.
- If the relationship is sensitive (a large or unhappy client), keep every version respectful and leave the door open to talk.
- Plain text, no placeholders like [Name], no markdown. Subject lines under 70 characters."""

REMINDER_SCHEMA = {"type": "object", "additionalProperties": False, "required": list(TONES), "properties": {t: DRAFT for t in TONES}}
CLIENT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["drafts"], "properties": {"drafts": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["invoice"] + list(TONES),
    "properties": {"invoice": S, **{t: DRAFT for t in TONES}}}}}}

FEE_WORDS = re.compile(r"late fee|late-payment fee|late payment fee|interest|penalt|surcharge", re.I)
PAUSE_WORDS = re.compile(r"\bpaus|suspend|stop work|stopping work|halt|on hold", re.I)


def _business_days(start: date, n: int) -> date:
    d = start
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _first(name: str) -> str:
    return (name or "").split()[0] if (name or "").strip() else ""


def _money(v: float, sym: str) -> str:
    return f"{sym}{v:,.2f}".replace(".00", "") if abs(v - round(v)) > 0.004 else f"{sym}{v:,.0f}"


# --------------------------------------------------------------------------- templates (no API key needed)

def template_drafts(c: ChaseItem, s, today: date) -> Dict[str, Dict[str, str]]:
    inv, sym = c.invoice, s.symbol
    hi = f"Hi {_first(c.contact_name)}," if _first(c.contact_name) else "Hi there,"
    foreign = inv.currency and inv.currency != s.currency
    amount = f"{inv.currency} {inv.outstanding:,.2f}" if foreign else _money(c.amount, sym)
    due = f"{inv.due:%B} {inv.due.day}" if inv.due else "its due date"
    link = f"\n\nYou can pay online here: {inv.url}" if inv.url else ""
    sign = "\n".join(["Thanks,"] + [x for x in (s.your_name, s.your_company) if x])
    by3, by5 = _business_days(today, 3), _business_days(today, 5)
    final_extra = []
    if s.final_mentions_late_fees:
        final_extra.append(f"As set out in our terms, {s.late_fee_text} applies from that date." if s.late_fee_text
                           else "As set out in our terms, late fees may apply from that date.")
    if s.final_mentions_pausing_work:
        final_extra.append("If we can't resolve it by then, we'll need to pause work on your account until it's settled.")
    return {
        "friendly": {"subject": f"Invoice {inv.number}: a quick reminder",
                     "body": f"{hi}\n\nHope all is well. A quick note that invoice {inv.number} for {amount} was due on {due}. "
                             f"Could you let me know when it's scheduled for payment?{link}\n\nIf it's already on its way, thank you, and please ignore this.\n\n{sign}"},
        "firm": {"subject": f"Invoice {inv.number} is {c.days_overdue} days overdue",
                 "body": f"{hi}\n\nInvoice {inv.number} for {amount}, due on {due}, is now {c.days_overdue} days overdue, and I don't have a payment date yet. "
                         f"Could you confirm by {by3:%A, %B} {by3.day} when it will be paid?\n\nIf something is holding it up, such as a missing PO or a question "
                         f"about the work, tell me and I'll sort it out straight away.{link}\n\n{sign}"},
        "final": {"subject": f"Final reminder: invoice {inv.number} ({amount})",
                  "body": f"{hi}\n\nThis is a final reminder that invoice {inv.number} for {amount} is {c.days_overdue} days overdue. "
                          f"I need payment, or a firm payment date, by {by5:%A, %B} {by5.day}." + (" " + " ".join(final_extra) if final_extra else "") +
                          f"{link}\n\nI'd much rather settle this with a quick call than more emails. Could we speak this week?\n\n{sign}"},
    }


def template_summary(r: Result, s) -> dict:
    sym = s.symbol
    low = min(r.weeks, key=lambda w: w.closing["base"])
    parts = [f"You have {sym}{r.cash:,.0f} in the bank today and {sym}{r.overdue_total:,.0f} overdue across {len(r.chase)} invoice{'s' if len(r.chase) != 1 else ''}."]
    if r.headline_week:
        parts.append(f"In the base case, cash is lowest in week {low.index} at {sym}{low.closing['base']:,.0f}, against a buffer of {sym}{r.buffer:,.0f}.")
    else:
        parts.append(f"Cash stays above your {sym}{r.buffer:,.0f} buffer in every case.")
    actions = [f"Chase {c.invoice.client} {c.invoice.number} ({sym}{c.amount:,.0f}, {c.days_overdue} days overdue)." for c in r.chase[:3]]
    return {"summary": " ".join(parts), "this_week": actions, "chase_notes": [], "template": True}


# --------------------------------------------------------------------------- prompts

def summary_prompt(r: Result, s) -> str:
    sym = s.symbol
    lines = [f"Today: {r.as_of:%A %Y-%m-%d}. Cash in the bank: {sym}{r.cash:,.0f}. Buffer: {sym}{r.buffer:,.0f} ({r.buffer_note}).",
             f"Fixed costs: about {sym}{r.fixed_monthly:,.0f} a month. Overdue now: {sym}{r.overdue_total:,.0f}.",
             f"Headline: {r.headline}", "", f"WEEKLY CLOSING CASH (conservative P10 / base P50 / best P90, from {r.simulations:,} simulated futures), "
             "chance below the buffer, money out"]
    for w in r.weeks:
        big = ", ".join(f"{f.label} {sym}{-f.amount:,.0f}" for f in w.outflows[:3])
        chance = f"{r.p_below_buffer[w.index - 1] * 100:.0f}% chance below buffer; " if r.p_below_buffer else ""
        lines.append(f"- {w.label}: {sym}{w.closing['conservative']:,.0f} / {sym}{w.closing['base']:,.0f} / {sym}{w.closing['best']:,.0f}; "
                     f"{chance}out {sym}{w.money_out:,.0f}" + (f" ({big})" if big else ""))
    for case in ("base", "conservative"):
        if r.danger[case]:
            lines.append(f"Weeks below the buffer, {case} case: " + ", ".join(str(w.index) for w in r.danger[case]))
    if r.unpaid_at_danger:
        lines.append("\nINVOICES STILL UNPAID IN THE HEADLINE WEEK")
        lines += [f"- {c} {n}: {sym}{a:,.0f}, due {d}" for c, n, a, d in r.unpaid_at_danger]
    if r.uncollected:
        lines.append("\nTREATED AS UNLIKELY TO BE COLLECTED (over the overdue limit and later than this client has ever paid)")
        lines += [f"- {i.client} {i.number}: {sym}{a:,.0f}, {d} days overdue" for i, a, d in r.uncollected]
    lines.append("\nOVERDUE INVOICES, IN CHASE ORDER")
    for c in r.chase:
        lines.append(f"- {c.invoice.number} {c.invoice.client}: {sym}{c.amount:,.0f}, {c.days_overdue} days overdue. Cash impact {c.impact}: {c.impact_text} "
                     f"Relationship risk {c.risk}. Suggested tone: {c.tone}. Evidence: " + " ".join(c.reasons + c.risk_reasons))
    return "\n".join(lines)


def policy_text(s) -> str:
    """The sending rules: identical for every client in a run, so they sit in the cached shared block."""
    return "\n".join([
        "SENDING RULES FOR THIS RUN",
        f"Sender: {s.your_name or 'the founder'}" + (f", {s.your_company}" if s.your_company else "") + ".",
        "Late fees: " + ((f"you may mention in the final version: {s.late_fee_text}" if s.late_fee_text else "you may say late fees may apply, in the final version only")
                         if s.final_mentions_late_fees else "do NOT mention late fees or interest."),
        "Pausing work: " + ("you may say work will be paused if unresolved, in the final version only" if s.final_mentions_pausing_work
                            else "do NOT mention pausing or stopping work.")])


def client_prompt(items: List[ChaseItem], s, today: date, guard: Optional[GuardLog] = None) -> str:
    """One client's overdue invoices. Names, contacts and memos come from your accounting system and the client,
    so they are fenced as untrusted data and scanned for instructions aimed at the model."""
    blocks = []
    for c in items:
        if guard is not None:
            guard.scan(f"{c.invoice.client}, invoice {c.invoice.number}", " ".join([c.invoice.client, c.contact_name, c.invoice.memo]))
        blocks.append(f"INVOICE {c.invoice.number}\n" + reminder_prompt(c, s, today, rules=False))
    return untrusted("\n\n".join(blocks), f"overdue invoices for {items[0].invoice.client}")


def reminder_prompt(c: ChaseItem, s, today: date, rules: bool = True) -> str:
    inv = c.invoice
    cur = inv.currency if inv.currency and inv.currency != s.currency else ""
    amount = f"{cur} {inv.outstanding:,.2f}" if cur else _money(c.amount, s.symbol)
    lines = [f"Today: {today:%A %Y-%m-%d}.",
             f"Invoice {inv.number} to {inv.client}. Amount outstanding: {amount}" + (f" (invoice total {_money(inv.amount, s.symbol)})" if inv.amount - inv.outstanding > 0.5 and not cur else "") + ".",
             f"Issued {inv.issued or 'unknown'}, due {inv.due or 'unknown'}, now {c.days_overdue} days overdue.",
             f"Contact: {c.contact_name or 'unknown'}. Sender: {s.your_name or 'the founder'}" + (f", {s.your_company}" if s.your_company else "") + ".",
             f"Payment link: {inv.url}" if inv.url else "No payment link.",
             "Reminders already sent: " + (", ".join(f"{t or 'a reminder'} on {d}" for d, t in c.previous) if c.previous else str(inv.reminders_sent or "none")) + ".",
             "Relationship context: " + (" ".join(c.risk_reasons) or "nothing unusual") + f" Relationship risk: {c.risk}."]
    if not rules:
        return "\n".join(lines)
    lines += ["Late fees: " + ((f"you may mention in the final version: {s.late_fee_text}" if s.late_fee_text else "you may say late fees may apply, in the final version only")
                              if s.final_mentions_late_fees else "do NOT mention late fees or interest."),
             "Pausing work: " + ("you may say work will be paused if unresolved, in the final version only" if s.final_mentions_pausing_work
                                 else "do NOT mention pausing or stopping work.")]
    return "\n".join(lines)


# --------------------------------------------------------------------------- checks

def draft_problems(text: str, tone: str, c: ChaseItem, s) -> List[str]:
    """Why a draft fails the checks, in words Claude can act on. Empty when it passes."""
    inv = c.invoice
    where = f"invoice {inv.number}, {tone} version"
    out = []
    if inv.number not in text:
        out.append(f"{where}: the invoice number {inv.number} is missing.")
    allowed = {round(c.amount), round(inv.outstanding), round(inv.amount)}
    allowed |= {round(x) for x in money_in_text(s.late_fee_text, s.symbol)}
    bad = [x for x in money_in_text(text, s.symbol) if round(x) not in allowed]
    if bad:
        out.append(f"{where}: mentions {', '.join(f'{s.symbol}{x:,.0f}' for x in bad)}, which is not the invoice amount "
                   f"({s.symbol}{c.amount:,.0f}).")
    if re.search(r"\[[A-Za-z ]+\]", text):  # an unfilled [Name]
        out.append(f"{where}: contains an unfilled placeholder in square brackets.")
    if FEE_WORDS.search(text) and not (s.final_mentions_late_fees and tone == "final"):
        out.append(f"{where}: mentions late fees or interest, which is not allowed here.")
    if PAUSE_WORDS.search(text) and not (s.final_mentions_pausing_work and tone == "final"):
        out.append(f"{where}: mentions pausing or stopping work, which is not allowed here.")
    return out


def check_draft(text: str, tone: str, c: ChaseItem, s) -> bool:
    return not draft_problems(text, tone, c, s)


def client_problems(raw: dict, items: List[ChaseItem], s) -> List[str]:
    """Checks a per-client answer: every invoice drafted, every version passing draft_problems."""
    out: List[str] = []
    got = {d.get("invoice", ""): d for d in (raw or {}).get("drafts", []) or []}
    for c in items:
        d = got.get(c.invoice.number)
        if d is None:
            out.append(f"invoice {c.invoice.number}: no drafts were written.")
            continue
        for tone in TONES:
            t = d.get(tone) or {}
            if not (t.get("subject") and t.get("body")):
                out.append(f"invoice {c.invoice.number}, {tone} version: subject or body is empty.")
                continue
            out += draft_problems(f"{t['subject']}\n{t['body']}", tone, c, s)
    known = {c.invoice.number for c in items}
    out += [f'"{k}" is not one of this client\'s overdue invoices.' for k in got if k not in known]
    return out


def check_drafts(raw: dict, c: ChaseItem, s, today: date) -> Dict[str, Dict[str, str]]:
    fallback = template_drafts(c, s, today)
    out: Dict[str, Dict[str, str]] = {}
    for tone in TONES:
        d = (raw or {}).get(tone) or {}
        text = f"{d.get('subject', '')}\n{d.get('body', '')}"
        if d.get("subject") and d.get("body") and check_draft(text, tone, c, s):
            out[tone] = {"subject": d["subject"].strip(), "body": d["body"].strip()}
            c.drafts_template[tone] = False
        else:
            out[tone] = fallback[tone]
            c.drafts_template[tone] = True
    return out


def summary_problems(raw: dict, r: Result, s, prompt: str) -> List[str]:
    known = {round(float(x.replace(",", ""))) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", prompt)}
    text = raw.get("summary", "") + " " + " ".join(raw.get("this_week", []))
    out = [f"{s.symbol}{x:,.0f} is not an amount from the forecast." for x in money_in_text(text, s.symbol) if round(x) not in known]
    numbers = {c.invoice.number for c in r.chase}
    out += [f'chase note for "{n.get("invoice")}": not one of the overdue invoices listed.' for n in raw.get("chase_notes", []) or []
            if n.get("invoice") not in numbers]
    return out


def check_summary(raw: dict, r: Result, s, prompt: str) -> dict:
    known = {round(float(x.replace(",", ""))) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", prompt)}
    text = raw.get("summary", "") + " " + " ".join(raw.get("this_week", []))
    if any(round(x) not in known for x in money_in_text(text, s.symbol)):
        fallback = template_summary(r, s)
        raw["summary"], raw["this_week"], raw["checked_out"] = fallback["summary"], fallback["this_week"], True
    numbers = {c.invoice.number for c in r.chase}
    raw["chase_notes"] = [n for n in raw.get("chase_notes", []) if n.get("invoice") in numbers and n.get("note")]
    return raw


# --------------------------------------------------------------------------- calling Claude

class Writer:
    """Writes through the Claude engine: the summary at high effort (a judgement call), the reminders at medium."""

    def __init__(self, api_key: str, model: str, cache_dir=None, client=None):
        self.engine = Engine(api_key, model, MODEL_PRICES, cache_dir=cache_dir, client=client, max_tokens=8000)
        self.model = model
        self.poll_seconds = 20.0

    @property
    def cost(self) -> float:
        return self.engine.cost

    def summary(self, r: Result, s, prompt: str) -> dict:
        return self.engine.ask("summary-v2", system_blocks(SUMMARY_SYSTEM), untrusted(prompt, "cash forecast and client records"), SUMMARY_SCHEMA, effort="high",
                               validate=lambda raw: summary_problems(raw, r, s, prompt))

    def reminders(self, by_client: "OrderedDict[str, List[ChaseItem]]", s, today: date, batch: bool = False,
                  guard: Optional[GuardLog] = None) -> Dict[str, object]:
        """One request per client. The sending rules are identical for every client: the cached shared block."""
        system = system_blocks(REMINDER_SYSTEM, shared=policy_text(s))
        jobs = [(client, system, client_prompt(items, s, today, guard)) for client, items in by_client.items()]
        return self.engine.ask_many("reminders", jobs, CLIENT_SCHEMA, effort="medium", batch=batch, poll_seconds=self.poll_seconds,
                                    validate=lambda client, raw: client_problems(raw, by_client[client], s))


def estimate_cost(r: Result, s, today: date, n_reminders: int) -> float:
    p_in, p_out = MODEL_PRICES.get(s.model, MODEL_PRICES["claude-opus-5-5"])
    chars = len(SUMMARY_SYSTEM) + len(summary_prompt(r, s)) + sum(len(REMINDER_SYSTEM) + len(reminder_prompt(c, s, today)) for c in r.chase[:n_reminders])
    return (chars / 3.5 * p_in + (900 + 1100 * n_reminders) * p_out) / 1e6


def _by_client(items: List[ChaseItem]) -> "OrderedDict[str, List[ChaseItem]]":
    out: "OrderedDict[str, List[ChaseItem]]" = OrderedDict()
    for c in items:
        out.setdefault(c.invoice.client, []).append(c)
    return out


def write_all(r: Result, s, writer: Optional[Writer], saved: Optional[dict], today: date, max_reminders: int, errors: List[str],
              batch: bool = False, guard: Optional[GuardLog] = None) -> None:
    """Fills in the summary and the reminder drafts: live from Claude, from the saved demo example, or from templates."""
    targets = r.chase[:max_reminders]
    if writer:
        prompt = summary_prompt(r, s)
        try:
            r.summary = check_summary(writer.summary(r, s, prompt), r, s, prompt)
        except Exception as exc:
            errors.append(f"Could not write the summary: {type(exc).__name__}: {exc}. A plain summary is shown instead.")
            r.summary = template_summary(r, s)
        groups = _by_client(targets)
        answers = writer.reminders(groups, s, today, batch=batch, guard=guard) if groups else {}
        for client, items in groups.items():
            raw = answers.get(client)
            if not isinstance(raw, dict):
                errors.append(f"Could not draft reminders for {client}: {type(raw).__name__}: {raw}. Templates are shown instead.")
                raw = {}
            got = {d.get("invoice", ""): d for d in raw.get("drafts", []) or []}
            for c in items:
                c.drafts = check_drafts(got.get(c.invoice.number, {}), c, s, today)
    elif saved:
        prompt = summary_prompt(r, s)
        r.summary = check_summary(dict(saved.get("summary", {})), r, s, prompt) if saved.get("summary") else template_summary(r, s)
        for c in targets:
            c.drafts = check_drafts(saved.get("reminders", {}).get(c.invoice.number, {}), c, s, today)
    else:
        r.summary = template_summary(r, s)
        for c in targets:
            c.drafts = template_drafts(c, s, today)
            c.drafts_template = {t: True for t in TONES}
    for c in r.chase[max_reminders:]:
        c.drafts = template_drafts(c, s, today)
        c.drafts_template = {t: True for t in TONES}
    notes = {n["invoice"]: n["note"] for n in r.summary.get("chase_notes", [])}
    for c in r.chase:
        c.note = notes.get(c.invoice.number, "")
    failed = sum(1 for c in targets for t in TONES if c.drafts_template.get(t)) if (writer or saved) else 0
    if failed:
        errors.append(f"{failed} reminder draft(s) still didn't pass the checks after one repair attempt (wrong invoice number or amount, "
                      "or a topic you switched off) and were replaced with a plain template.")
    if r.summary.get("checked_out"):
        errors.append("The summary mentioned an amount that is not in the forecast, so a plain summary is shown instead.")
