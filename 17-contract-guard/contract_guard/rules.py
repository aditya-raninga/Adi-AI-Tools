"""The plain review: pattern checks on the clauses that usually hurt (liability, IP, termination, payment, auto-renewal, indemnity,
plus acceptance, warranties, non-solicitation and confidentiality), rated from your side of the contract and against your standards.
Each finding quotes the contract and suggests a redline. No AI here; Claude's review (ai.py) goes deeper and this is its safety net."""
from __future__ import annotations

import re
from typing import Callable, List, Optional

from . import clauses as C
from .models import RATINGS, Clause, Finding, Parties, Redline, Result


class Ctx:
    def __init__(self, text: str, cl: List[Clause], p: Parties, s, value: Optional[float]):
        self.text, self.cl, self.p, self.s, self.value = text, cl, p, s, value
        self.sents = C.sentences(text)
        self.us = re.escape(p.us) + r"(?:'s|’s)?"
        self.them = re.escape(p.them) + r"(?:'s|’s)?"
        self.sym = s.symbol

    def find(self, rx: str, area: str = "", where: Optional[Callable[[str], bool]] = None) -> str:
        """The first sentence matching rx: in the area's clauses first, then anywhere."""
        scope = C.sentences(C.area_text(self.cl, area)) if area else []
        for pool in (scope, self.sents):
            for x in pool:
                if re.search(rx, x, re.I) and (where is None or where(x)):
                    return x
        return ""

    def finding(self, area: str, rating: str, title: str, quote: str, why: str, redlines=(), ask: str = "", fallback: str = "") -> Finding:
        return Finding(area, rating, title, quote, why, list(redlines), ask, fallback, "rules", C.clause_of(self.cl, quote))

    def money(self, v: float) -> str:
        return f"{self.sym}{v:,.0f}"


def _sub_number(sentence: str, old: int, new: int, unit: str) -> str:
    out = re.sub(rf"\b{old}(\s*(?:\(\w+\)\s*)?(?:calendar |business |working )?{unit})", rf"{new}\1", sentence, count=1)
    if out == sentence:  # written as a word: "sixty days"
        for word, n in C.NUM_WORDS.items():
            if n == old:
                out = re.sub(rf"\b{word}(\s+(?:calendar |business |working )?{unit})", rf"{new}\1", sentence, count=1, flags=re.I)
                if out != sentence:
                    break
    return out


def liability(c: Ctx) -> List[Finding]:
    out = []
    cap_rx = r"shall not exceed|will not exceed|limited to|\bcapped\b|aggregate liability|maximum liability|total liability"
    unl = c.find(rf"nothing\b.*\blimits?\b.*{c.us}.*liabilit|{c.us}.*liabilit\w*.*\b(unlimited|without limit)", "liability")
    caps = [x for x in C.sentences(C.area_text(c.cl, "liability")) or c.sents if re.search(cap_rx, x, re.I) and re.search(r"liabilit", x, re.I)]
    mutual = [x for x in caps if re.search(r"\b(each|either|neither|both) part", x, re.I) or not re.search(rf"{c.us}|{c.them}", x, re.I)]
    ours = [x for x in caps if re.search(c.us, x, re.I)] + mutual
    theirs = [x for x in caps if re.search(c.them, x, re.I) and not re.search(c.us, x, re.I)]
    months = c.s.liability_cap_months
    fix = f"Each party's total liability under this Agreement shall not exceed the fees paid or payable in the {months} months before the claim."
    if unl or not ours:
        sev = "high" if c.p.side == "supplier" else "medium"
        anchor = unl or (theirs[0] if theirs else "")
        title = "Your liability has no cap" + (f", while the {c.p.them}'s is capped" if theirs else "")
        why = ("If something goes wrong, they can claim any amount from you" + (f", however small the {c.money(c.value)} contract" if c.value else "") + ". "
               + (f"Their own liability is capped ({theirs[0][:120].rstrip('.')}). " if theirs else "")
               + f"Service contracts normally cap each side's liability, typically at {months} months of fees.")
        out.append(c.finding("liability", sev, title, anchor, why, [Redline(anchor, fix, "Makes the cap mutual.")] if anchor else
                             [Redline("", fix, "Adds a mutual cap.")], f"A mutual cap on liability at {months} months of fees.",
                             "A cap at the total contract value, with fraud and deliberate wrongdoing outside the cap."))
    else:
        m = C.months_in(ours[0])
        if c.p.side == "supplier" and m and m > months:
            out.append(c.finding("liability", "medium", f"Your liability cap is {m} months of fees", ours[0],
                                 f"Higher than the {months} months you normally accept.", [Redline(ours[0], fix)], f"Bring the cap down to {months} months of fees."))
        elif c.p.side == "customer" and m and m < 12:
            out.append(c.finding("liability", "medium", f"The {c.p.them}'s liability is capped at only {m} months of fees", ours[0],
                                 "If their work causes you a serious loss, you can recover very little.", [Redline(ours[0], fix.replace(str(months), "12"))],
                                 "A cap of at least 12 months of fees."))
        else:
            out.append(c.finding("liability", "ok", "Liability is capped for both sides", ours[0], "In line with your standards."))
    if c.p.side == "customer" and theirs and (unl or not ours):
        m = C.months_in(theirs[0])
        if m and m < 12:
            out.append(c.finding("liability", "medium", f"The {c.p.them}'s liability is capped at only {m} month{'s' if m != 1 else ''} of fees", theirs[0],
                                 "If their product or work causes you a serious loss, you can recover very little.",
                                 [Redline(theirs[0], fix.replace(f"{months} months", "12 months"))], "A cap of at least 12 months of fees."))
    if not c.find(r"indirect|consequential|loss of profit|lost profit", "liability"):
        add = "Neither party is liable for any indirect or consequential loss, or for loss of profit, revenue or data."
        out.append(c.finding("liability", "medium" if c.p.side == "supplier" else "low", "Nothing excludes indirect losses, such as their lost profits", "",
                             "Without this, a delay could make you liable for the business they say they lost, which can dwarf the fees.",
                             [Redline("", add, "Adds the usual exclusion.")], "Exclude indirect and consequential loss, both ways."))
    return out


def ip(c: Ctx) -> List[Finding]:
    out = []
    seller, buyer = (c.p.us, c.p.them) if c.p.side == "supplier" else (c.p.them, c.p.us)
    if not C.area_text(c.cl, "ip") and not c.find(r"intellectual property"):
        return [c.finding("ip", "medium", "The contract doesn't say who owns the work", "",
                          "Without an IP clause, ownership falls back on the law, which may not match what either side expects.",
                          [Redline("", f"Intellectual property in the Deliverables passes to the {buyer} on payment in full of the fees for them; the {seller} "
                                       "keeps its pre-existing tools and know-how.")], "Add an IP clause.")]
    if c.p.side == "supplier":
        own = r"(vest|assign|owned by|belong\w* to|property of)"
        early = c.find(rf"{own}\w*.*{c.them}.*(upon|on|at the time of) creation|{own}\w*.*{c.them}.*as (it is|they are) created|"
                       rf"{own}\w*.*{c.them}.*whether or not", "ip")
        if not early:
            early = c.find(rf"(vest|assign)\w*\b.*\b{c.them}", "ip", where=lambda x: not re.search(r"payment|paid", x, re.I))
        if early:
            fixed = re.sub(r"\b((upon|on|at the time of) creation|as (it is|they are) created)\b", "on payment in full of the fees for it", early, flags=re.I)
            if fixed == early:
                fixed = early.rstrip(". ") + ", subject to payment in full of the fees for the relevant Deliverable."
            out.append(c.finding("ip", "high", "The work becomes theirs before you're paid", early,
                                 "Once the IP is theirs, you have no leverage if an invoice goes unpaid, and can't stop them using the work.",
                                 [Redline(early, fixed, "Ownership moves on payment.")], "Ownership passes on payment in full.",
                                 "Ownership passes on creation, but with a licence that ends if invoices go unpaid."))
        tools = c.find(r"\b(tools|libraries|know-how|pre-existing|background|frameworks|templates)\b", "ip",
                       where=lambda x: bool(re.search(r"assign|vest|transfer|own", x, re.I)) and not re.search(rf"{c.us} (keeps|retains|shall retain|will retain)", x, re.I))
        if tools:
            keep = (f"The {c.p.us} keeps ownership of its pre-existing tools, code libraries and know-how, and grants the {c.p.them} a perpetual, "
                    "non-exclusive licence to use them as part of the Deliverables.")
            out.append(c.finding("ip", "high", "You'd hand over your own tools and code library too", tools,
                                 "Everything you've built up and reuse across clients would belong to them, and using it on the next project could breach this contract.",
                                 [Redline(tools, keep, "Keeps what you owned before.")], "Pre-existing tools stay with their owner, with a licence to use them in the deliverables.",
                                 "Keep your tools, and list the few they may own outright."))
        elif not c.find(r"pre-existing|background (ip|intellectual)|existing materials|retain\w* ownership", "ip"):
            out.append(c.finding("ip", "medium", "Your own tools and know-how aren't protected", "",
                                 "Nothing says you keep what you owned before the project.",
                                 [Redline("", f"The {c.p.us} keeps ownership of its pre-existing tools, code libraries and know-how, and grants the {c.p.them} "
                                              "a non-exclusive licence to use them as part of the Deliverables.")], "Pre-existing tools stay with their owner, with a licence to use them in the deliverables."))
        if not out:
            out.append(c.finding("ip", "ok", "IP passes on payment, and your own tools stay yours", c.find(r"vest|assign|own", "ip"), "In line with your standards."))
    else:
        lic = c.find(rf"(vest|remain|retain)\w*.*{c.them}|licen[cs]e", "ip")
        mine = c.find(rf"(vest|assign)\w*.*\b{c.us}", "ip")
        custom = re.search(r"\bdeliverables?\b|\bbespoke\b|\bcustom(?:ised|ized)? (?:work|software|development)|statement of work", c.text, re.I)
        if lic and not mine and not custom:
            out.append(c.finding("ip", "ok", "You get a licence to use their product", lic, "Normal for a subscription or off-the-shelf product: you don't buy the software itself."))
        elif lic and not mine:
            out.append(c.finding("ip", "high", "You won't own what you're paying for", lic, "The supplier keeps the work and gives you only permission to use it.",
                                 [Redline(lic, f"Intellectual property in the Deliverables vests in the {c.p.us} on payment of the fees for them.")],
                                 "Ownership of the deliverables on payment."))
        else:
            out.append(c.finding("ip", "ok", "You own the deliverables", mine, "In line with your standards."))
    return out


def termination(c: Ctx) -> List[Finding]:
    out = []
    if not C.area_text(c.cl, "termination") and not c.find(r"terminat"):
        return [c.finding("termination", "medium", "The contract doesn't say how either side can end it", "",
                          "Without exit terms, ending it early can turn into a dispute.", [], "Add termination for breach and for convenience, with notice.")]
    conv = c.find(r"terminat\w*.*\b(for convenience|at any time|without cause|for any reason)", "termination")
    who = "both" if conv and re.search(r"\b(either|each) party\b", conv, re.I) else "them" if conv and re.search(rf"{c.them}\s+may", conv, re.I) else \
          "us" if conv and re.search(rf"{c.us}\s+may", conv, re.I) else ""
    need = c.s.termination_notice_days
    if c.p.side == "supplier" and who in ("them", "both"):
        d = C.days_in(conv)
        if d is not None and d < need:
            fixed = _sub_number(conv, d, need, "days?") if d else re.sub(r"\s*(with immediate effect|immediately|without notice)", f" on {need} days' written notice", conv, flags=re.I)
            if who == "them":
                fixed = re.sub(rf"^(\d+(?:\.\d+)*\s+)?The {re.escape(c.p.them)} may", r"\1Either party may", fixed)
            out.append(c.finding("termination", "high" if d <= 14 else "medium",
                                 f"The {c.p.them} can end the contract " + (f"on {d} days' notice" if d else "immediately, with no notice"), conv,
                                 f"They can walk away almost immediately, leaving your team booked with no work. You normally ask for at least {need} days.",
                                 [Redline(conv, fixed)], f"At least {need} days' notice to end the contract for convenience, for both sides.", "A shorter notice period, with a fee for ending early."))
    elif c.p.side == "customer" and who not in ("us", "both"):
        out.append(c.finding("termination", "medium", "You can't end the contract early unless they breach it", conv or c.find(r"terminat", "termination"),
                             "If priorities change, you're locked in for the full term.",
                             [Redline("", f"The {c.p.us} may terminate this Agreement for convenience on {need} days' written notice.")],
                             f"A right to end it for convenience on {need} days' notice."))
    paid = c.find(r"(on|upon|following|after) (any )?terminat\w*.*\bpay|\bpay\w*.*\b(on|upon) terminat", "termination")
    if c.p.side == "supplier":
        if paid and re.search(r"\bonly\b.*\b(accepted|delivered|completed)\b|\baccepted\b.*\bonly\b", paid, re.I):
            out.append(c.finding("termination", "high", "If they end it, you're only paid for accepted work", paid,
                                 "Work in progress, and anything not yet signed off, would go unpaid.",
                                 [Redline(paid, f"On termination, the {c.p.them} shall pay for all Services performed and costs committed up to the termination date.")],
                                 "Payment for all work done up to the end date."))
        elif who in ("them", "both") and not paid:
            out.append(c.finding("termination", "medium", "Nothing says you're paid for work done if they end it", conv,
                                 "If they walk away mid-month, the work since the last invoice may go unpaid.",
                                 [Redline("", f"On termination, the {c.p.them} shall pay for all Services performed up to the termination date.")],
                                 "Payment for all work done up to the end date."))
        if not c.find(r"non-?payment|fail\w* to pay|unpaid|overdue|suspend"):
            out.append(c.finding("termination", "low", "No right to pause work if you're not paid", "",
                                 "If invoices go unpaid, you'd have to keep working or risk breaching the contract.",
                                 [Redline("", f"If any undisputed invoice is more than 30 days overdue, the {c.p.us} may suspend the Services on written notice "
                                              "until it is paid.")], "A right to pause work when invoices are overdue."))
    if not out:
        out.append(c.finding("termination", "ok", "Fair exit terms", conv or c.find(r"terminat", "termination"), "In line with your standards."))
    return out


def payment(c: Ctx, r: Result) -> List[Finding]:
    out = []
    days, sent = C.payment_days(C.sentences(C.area_text(c.cl, "payment")) or c.sents)
    if not days:
        days, sent = C.payment_days(c.sents)
    r.payment_days = days
    if c.p.side == "supplier":
        if not days:
            out.append(c.finding("payment", "medium", "No payment deadline", "", "Without a deadline, chasing late payment is harder.",
                                 [Redline("", f"The {c.p.them} shall pay each invoice within {c.s.payment_days} days of receipt.")],
                                 f"Payment within {c.s.payment_days} days."))
        elif days > c.s.payment_days:
            tied = round(c.value * days / 365, -3) if c.value and c.value >= 10_000 else None
            why = (f"At {days} days you carry about {c.money(tied)} of unpaid work at any time on a {c.money(c.value)} contract. " if tied else
                   f"You'd wait {days} days for every invoice. ") + f"You normally accept {c.s.payment_days}."
            out.append(c.finding("payment", "high" if days >= 90 else "medium", f"Payment at {days} days", sent, why,
                                 [Redline(sent, _sub_number(sent, days, c.s.payment_days, "days?"))], f"Payment within {c.s.payment_days} days.",
                                 f"{min(days, max(c.s.payment_days, 45))} days, or a deposit up front."))
        hold = c.find(r"withh?old\w*.*\b(entire|whole|full|all)\b.*invoice|withh?old\w*.*\binvoice\b.*\b(entire|whole|in full)", "payment")
        if hold:
            out.append(c.finding("payment", "medium", "One query lets them hold back the whole invoice", hold,
                                 "A small dispute over one line could stop all payment for the month.",
                                 [Redline(hold, f"If the {c.p.them} disputes part of an invoice, it shall pay the undisputed part on time, and the parties will "
                                                "resolve the disputed part promptly.")], "Undisputed amounts are paid on time while a query is resolved."))
        pwp = c.find(r"pay(?:-| )when(?:-| )paid|(?:after|once|when) .{0,30}(?:has been|is|are) paid by", "payment")
        if pwp:
            out.append(c.finding("payment", "high", "You're only paid when they are", pwp, "Your cash depends on someone else paying them.",
                                 [Redline(pwp, "")], "Remove pay-when-paid."))
        if not c.find(r"\binterest\b|late payment|overdue"):
            out.append(c.finding("payment", "low", "No interest on late payment", "", "There's no cost to them for paying late.",
                                 [Redline("", "Overdue amounts carry interest at the statutory late-payment rate.")], "Interest on overdue invoices."))
        if not out:
            out.append(c.finding("payment", "ok", f"Payment within {days} days", sent, "In line with your standards."))
    else:
        out.append(c.finding("payment", "ok", f"Payment within {days} days" if days else "Payment terms", sent, "Fine for you as the buyer."))
    return out


def renewal(c: Ctx) -> List[Finding]:
    out = []
    auto = c.find(r"automatic\w*\s+renew|renew\w*\s+automatic|auto-?renew|(shall|will) (continue|renew) .* unless", "renewal")
    if not auto:
        return [c.finding("renewal", "ok", "No auto-renewal: the contract simply ends", c.find(r"\bterm\b.*\b(months?|years?)\b", "renewal"),
                          "Nothing renews without both sides agreeing.")]
    d = C.days_in(auto)
    if c.p.side == "customer":
        rise = c.find(r"\bincrease\w*\b.*\b(fees?|prices?|charges?)|\b(fees?|prices?|charges?)\b.*\bincrease", "renewal")
        if rise:
            pct = re.search(r"(\d+(?:\.\d+)?)\s*%", rise)
            out.append(c.finding("renewal", "low", "They can raise the price at renewal" + (f", by up to {pct.group(1)}%" if pct else ""), rise,
                                 "Budget for it, or ask for a cap.", [], "A cap on renewal increases, or a fixed price for the next term."))
        if d and d > c.s.renewal_notice_days:
            out.append(c.finding("renewal", "high" if d >= 90 else "medium", f"It renews automatically unless you give {d} days' notice", auto,
                                 "Miss the date and you're committed to another full term.",
                                 [Redline(auto, _sub_number(auto, d, min(30, c.s.renewal_notice_days), "days?"))],
                                 f"Notice of {min(30, c.s.renewal_notice_days)} days, and a reminder from them before it renews."))
        else:
            out.append(c.finding("renewal", "low", "It renews automatically", auto, "Put the notice date in your calendar."))
    else:
        frozen = c.find(r"(fees?|prices?|rates?)\b.*\bfixed\b.*renewal|renewal.*\b(fees?|prices?|rates?)\b.*\b(fixed|not (be )?increase)|no (price )?increase", "payment")
        if frozen:
            out.append(c.finding("renewal", "medium", "Your price is frozen if it renews", frozen,
                                 "If it rolls over year after year, your costs rise and your price can't.",
                                 [Redline(frozen, re.sub(r"\s*and any Renewal Term", "", frozen) if re.search(r"and any Renewal Term", frozen) else
                                          frozen.rstrip(". ") + f", and may be reviewed for each renewal on {c.s.renewal_notice_days} days' notice.")],
                                 "Fees can be reviewed at each renewal."))
        if d and d > c.s.renewal_notice_days:
            out.append(c.finding("renewal", "low", f"Ending it needs {d} days' notice", auto, "This binds you too: to stop it renewing you must also give notice early.",
                                 [Redline(auto, _sub_number(auto, d, c.s.renewal_notice_days, "days?"))], f"{c.s.renewal_notice_days} days' notice."))
        if not out:
            out.append(c.finding("renewal", "ok", "It renews automatically, on reasonable notice", auto, "Fine for you as the supplier."))
    return out


def indemnity(c: Ctx) -> List[Finding]:
    out = []
    ind = [x for x in C.sentences(C.area_text(c.cl, "indemnity")) or c.sents if re.search(r"indemnif", x, re.I)]
    if not ind:
        return [c.finding("indemnity", "ok", "No indemnities", "", "Neither side has promised to cover the other's losses beyond normal liability.")]
    ours = [x for x in ind if re.search(rf"{c.us}\s+(shall|will|agrees to)\s+(indemnif|defend)", x, re.I)]
    mutual = [x for x in ind if re.search(r"\b(each|either) party\s+(shall|will|agrees to)\s+indemnif", x, re.I)]
    theirs = [x for x in ind if re.search(rf"{c.them}\s+(shall|will|agrees to)\s+(indemnif|defend)", x, re.I)]
    fix = ("Each party shall indemnify the other against third-party claims caused by its breach of this Agreement or its negligence, "
           "subject to the limitation of liability.")
    if ours and not mutual and not theirs:
        broad = re.search(r"any and all|arising (out of|from)( or in connection with)?|in connection with", ours[0], re.I)
        out.append(c.finding("indemnity", "high", "Only you give an indemnity" + (", and it covers almost any loss" if broad else ""), ours[0],
                             "You'd cover their losses" + (" connected with the work in any way, even ones you didn't cause" if broad else "") + ", and they promise nothing back.",
                             [Redline(ours[0], fix)], "A mutual indemnity, limited to third-party claims caused by a breach.",
                             "Keep it one-way, but limited to third-party IP claims and inside the cap."))
    elif c.p.side == "customer" and not theirs and not mutual:
        out.append(c.finding("indemnity", "medium", "The supplier doesn't cover you if their work infringes someone's IP", ind[0],
                             "If their code or designs turn out to be copied, the claim lands on you.",
                             [Redline("", f"The {c.p.them} shall indemnify the {c.p.us} against third-party claims that the Deliverables infringe their rights.")],
                             "An IP infringement indemnity from the supplier."))
    unc = [x for x in ind + c.sents if re.search(r"indemn", x, re.I) and re.search(r"not (be )?subject to .*limit|unlimited|without limit|outside .*cap", x, re.I)]
    if unc and (ours or mutual):
        out.append(c.finding("indemnity", "high" if c.p.side == "supplier" else "low", "The indemnity has no cap", unc[0],
                             "Whatever the liability cap says, this promise is unlimited.", [Redline(unc[0], "", "Brings the indemnity inside the cap.")],
                             "Bring the indemnity inside the liability cap."))
    if not out:
        out.append(c.finding("indemnity", "ok", "Indemnities are mutual and limited", (mutual or ind)[0], "In line with your standards."))
    return out


def extras(c: Ctx) -> List[Finding]:
    out = []
    if c.p.side == "supplier":
        acc = c.find(r"sole discretion|absolute discretion", "acceptance", where=lambda x: bool(re.search(r"accept|reject|approv", x, re.I)))
        if acc:
            out.append(c.finding("acceptance", "medium", "They can reject work for any reason, with no deadline", acc,
                                 "Payment and termination may depend on acceptance, so open-ended sign-off can hold up your money.",
                                 [Redline(acc, f"The {c.p.them} will test each Deliverable within 10 working days and accept it unless it does not meet the agreed "
                                               "specification; a Deliverable not rejected in writing, with reasons, within that time is deemed accepted.")],
                                 "Acceptance against the agreed specification, with a deadline and deemed acceptance."))
        war = c.find(r"\bwarrant", "warranty")
        if war:
            m = C.months_in(war)
            d = C.days_in(war)
            length = m * 30 if m else d
            broad = re.search(r"fit for any purpose|fit for (all|every) purpose|any purpose", war, re.I)
            if (length and length > c.s.warranty_days) or broad:
                bits = ([f"lasts {m} months" if m else f"lasts {d} days"] if length and length > c.s.warranty_days else []) + (["covers any purpose they use it for"] if broad else [])
                out.append(c.finding("warranty", "medium", "The warranty " + " and ".join(bits), war,
                                     f"You'd fix defects free for longer than the {c.s.warranty_days} days you normally offer" if length and length > c.s.warranty_days else
                                     "A promise that it suits any use they choose is open-ended.",
                                     [Redline(war, f"The {c.p.us} warrants that the Deliverables will materially meet the agreed specification for "
                                                   f"{c.s.warranty_days} days after acceptance.")], f"A {c.s.warranty_days}-day warranty against the agreed specification."))
    ns = c.find(r"\bsolicit|\bemploy\b", "non_solicit", where=lambda x: bool(re.search(rf"{c.us}\s+(shall|will|must)\s+not", x, re.I)))
    if ns:
        m = C.months_in(ns) or 0
        mutual = re.search(r"\b(each|either|neither) party\b", ns, re.I)
        if m > c.s.non_solicit_months or not mutual:
            out.append(c.finding("non_solicit", "medium", ("A one-sided " if not mutual else "A ") + (f"{m}-month " if m else "") + "ban on hiring their staff", ns,
                                 "It restricts you, not them: they could hire your people." if not mutual else f"Longer than the {c.s.non_solicit_months} months you accept.",
                                 [Redline(ns, f"During the Term and for {c.s.non_solicit_months} months after it ends, neither party shall solicit for employment any "
                                              "employee of the other who worked on the Services.")],
                                 f"A mutual non-solicitation of {c.s.non_solicit_months} months."))
    conf = c.find(r"confidential", "confidentiality")
    if conf:
        mutual = re.search(r"\b(each|either|both) part", C.area_text(c.cl, "confidentiality") or conf, re.I)
        out.append(c.finding("confidentiality", "ok" if mutual else "low", "Confidentiality is mutual" if mutual else "Only you are bound by confidentiality", conf,
                             "Standard." if mutual else "Your own information isn't protected.", [] if mutual else
                             [Redline("", "Each party shall keep the other party's confidential information confidential.")]))
    law = c.find(r"governed by|jurisdiction", "governing_law")
    if law:
        out.append(c.finding("governing_law", "ok", "Governing law and courts are named", law, "Check you're comfortable with the place named; usually fine to accept."))
    return out


def review(r: Result, s) -> None:
    c = Ctx(r.doc.text, r.clauses, r.parties, s, r.value)
    r.findings = liability(c) + ip(c) + termination(c) + payment(c, r) + renewal(c) + indemnity(c) + extras(c)
    r.findings.sort(key=lambda f: (RATINGS.index(f.rating), list(C.AREAS).index(f.area) if f.area in C.AREAS else 99))


def to_change(r: Result) -> List[Finding]:
    return [f for f in r.findings if f.rating in ("high", "medium", "low")]


def give_aways(r: Result) -> List[Finding]:
    return [f for f in r.findings if f.rating == "ok"]


def _in(name: str) -> str:
    return f"the {name}" if re.search(r"\b(agreement|contract|terms|order|statement of work|letter|addendum|amendment)\b", name, re.I) else f"“{name}”"


def headline(r: Result, s) -> None:
    highs = [f for f in r.findings if f.rating == "high"]
    meds = [f for f in r.findings if f.rating == "medium"]
    lows = [f for f in r.findings if f.rating == "low"]
    r.verdict = "Don't sign it as it stands" if highs else "Sign after a few changes" if meds else "Reasonable to sign"
    parts = []
    if highs:
        titles = [f.title[0].lower() + f.title[1:] for f in highs[:3]]
        more = f", and {len(highs) - 3} more" if len(highs) > 3 else ""
        parts.append(f"{len(highs)} high risk{'s' if len(highs) != 1 else ''} in {_in(r.name)}: " + "; ".join(titles) + more + ".")
    elif meds:
        parts.append(f"No high risks in {_in(r.name)}, but {len(meds)} point{'s' if len(meds) != 1 else ''} worth changing.")
    else:
        parts.append(f"{_in(r.name)[0].upper() + _in(r.name)[1:]} looks reasonable against your standards.")
    if r.parties.side == "supplier" and r.payment_days and r.value and r.payment_days > s.payment_days and r.value >= 10_000:
        tied = round(r.value * r.payment_days / 365, -3)
        parts.append(f"Payment at {r.payment_days} days means about {s.symbol}{tied:,.0f} of unpaid work at any time.")
    if highs or meds:
        parts.append(f"Must change: {len(highs)}. Should change: {len(meds)}. Nice to have: {len(lows)}.")
    r.headline = " ".join(parts)


def plain_email(r: Result, s) -> None:
    asks = [f for f in to_change(r) if f.rating in ("high", "medium")]
    them = r.parties.them_name or f"the {r.parties.them}"
    must = [f for f in asks if f.rating == "high"]
    should = [f for f in asks if f.rating == "medium"]
    item = lambda f: (f"Clause {f.clause}: " if f.clause else "") + (f.ask or f.title)
    lines = ["Hi,", "", f"Thanks for sending {_in(r.name)}. We're keen to get started. Before we sign, there are a few changes we need:", ""]
    lines += [f"{i}. {item(f)}" for i, f in enumerate(must or should, 1)]
    if must and should:
        lines += ["", "We'd also like to discuss:", ""] + [f"- {item(f)}" for f in should]
    ok = give_aways(r)
    if ok:
        lines += ["", "We're happy with the rest as drafted, including " + " and ".join(C.label(f.area).lower() for f in ok[:2]) + "."]
    lines += ["", "We've marked up the wording in the attached document. Could we have a short call this week to go through it?", "", "Thanks,", s.your_name or ""]
    r.email = {"subject": f"{r.name}: a few changes before we sign", "body": "\n".join(lines).rstrip(), "to_name": them}
