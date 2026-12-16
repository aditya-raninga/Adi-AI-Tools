"""Splits a contract into clauses, finds which clauses cover which subject, works out which party you are, and reads the contract value
and payment terms. Plain pattern matching: no AI here."""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from .models import Clause, Parties

AREAS = {  # key: (label, heading pattern, body pattern)
    "liability": ("Liability", r"liabilit|limitation", r"\bliabilit"),
    "ip": ("Intellectual property", r"intellectual property|\bIP\b|ownership|proprietary", r"intellectual property|\bvest(s|ed)? in\b|\bassigns?\b.*\brights\b"),
    "termination": ("Termination", r"terminat|cancell", r"\bterminat"),
    "payment": ("Payment terms", r"\bfees?\b|payment|invoic|charges|price", r"\binvoice|\bpay(?:ment|able)?\b.*\bdays\b"),
    "renewal": ("Auto-renewal", r"\bterm\b|renew|duration", r"\brenew"),
    "indemnity": ("Indemnity", r"indemn", r"\bindemn"),
    "acceptance": ("Acceptance", r"acceptance|testing|sign-?off", r"\baccept(?:ed|ance)?\b.*\bdeliverable|\bdeliverable.*\baccept"),
    "warranty": ("Warranties", r"warrant", r"\bwarrants?\b"),
    "non_solicit": ("Non-solicitation", r"solicit|non-?hire|employ", r"\bsolicit|\bemploy\b"),
    "confidentiality": ("Confidentiality", r"confidential", r"\bconfidential"),
    "governing_law": ("Governing law", r"governing law|jurisdiction|disputes?", r"\bgoverned by\b|\bjurisdiction\b"),
}
CORE = ["liability", "ip", "termination", "payment", "renewal", "indemnity"]
SUPPLIER_WORDS = ["supplier", "agency", "consultant", "contractor", "service provider", "provider", "vendor", "developer", "studio", "freelancer", "seller"]
CUSTOMER_WORDS = ["client", "customer", "buyer", "purchaser", "company", "organisation", "organization"]
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
             "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30, "forty-five": 45, "sixty": 60, "ninety": 90}


def label(area: str) -> str:
    return AREAS.get(area, ((area or "other").replace("_", " ").capitalize(),))[0]


def _heading(line: str) -> Optional[Tuple[str, str]]:
    """(number, title) if the line looks like a clause heading."""
    t = line.strip()
    if t.startswith("#"):
        t = t.lstrip("#").strip()
        m = re.match(r"^(?:(?:clause|section|article)\s+)?(\d+)[.):]?\s+(.*)$", t, re.I)
        return (m.group(1), m.group(2).strip()) if m else ("", t)
    m = re.match(r"^(?:clause|section|article)\s+(\d+)[.):]?\s*(.*)$", t, re.I)
    if m and len(m.group(2)) < 70:
        return m.group(1), m.group(2).strip(" .:-")
    m = re.match(r"^(\d{1,2})[.)]?\s+([A-Z][A-Za-z,&/' -]{2,60})$", t)  # "9. Limitation of liability" (no full stop at the end)
    if m:
        return m.group(1), m.group(2).strip()
    if 3 < len(t) < 60 and t.isupper() and re.search(r"[A-Z]{3}", t):
        return "", t.title()
    return None


def split(text: str) -> List[Clause]:
    clauses: List[Clause] = []
    cur = Clause("", "Opening", "")
    for line in text.splitlines():
        if not line.strip():
            continue
        h = _heading(line)
        if h:
            if cur.text.strip() or cur.heading != "Opening":
                clauses.append(cur)
            cur = Clause(h[0], h[1], "")
        else:
            cur.text += line.strip() + "\n"
    clauses.append(cur)
    clauses = [c for c in clauses if c.text.strip()]
    for c in clauses:
        c.areas = [k for k, (_, hx, _) in AREAS.items() if re.search(hx, c.heading, re.I)]
        if not c.areas:
            c.areas = [k for k in CORE if re.search(AREAS[k][2], c.text, re.I)]
    return clauses


def sentences(text: str) -> List[str]:
    """The contract's sentences, as they appear (used for quotes). Sub-clause numbers like 9.1 stay attached."""
    out = []
    for line in text.splitlines():
        line = line.strip().lstrip("#- ").strip()
        if not line:
            continue
        for s in re.split(r"(?<=[.;:])\s+(?=(?:\(?[a-z0-9]{1,3}\)|\d+(?:\.\d+)*\s|[A-Z\"“]))", line):
            if len(s.strip()) > 3:
                out.append(s.strip())
    return out


def area_text(clauses: List[Clause], area: str) -> str:
    return "\n".join(c.text for c in clauses if area in c.areas)


def clause_of(clauses: List[Clause], quote: str) -> str:
    """The clause number a quote comes from: the sub-clause (9.2) if the line has one, otherwise the clause (9)."""
    sq = lambda t: re.sub(r"\s+", " ", t or "").strip().lower()
    q = sq(quote)[:60]
    if not q:
        return ""
    for c in clauses:
        if q in sq(c.text):
            line = next((ln for ln in c.text.splitlines() if q[:30] in sq(ln)), "")
            m = re.match(r"\s*(\d+\.\d+(?:\.\d+)?)\b", line)
            return m.group(1) if m else c.num
    return ""


def _role(term: str) -> str:
    t = term.lower()
    if any(w == t or t.endswith(" " + w) for w in SUPPLIER_WORDS):
        return "supplier"
    if any(w == t or t.endswith(" " + w) for w in CUSTOMER_WORDS):
        return "customer"
    return ""


def defined_parties(text: str) -> List[Tuple[str, str, str]]:
    """(full name, defined term, role) for each party defined like: Harbor & Pine Health Inc. (the "Client")."""
    out = []
    for m in re.finditer(r"([A-Z][\w&.,'’ -]{1,90}?)\s*\((?:the\s+|each\s+a\s+|hereinafter\s+)?[\"“']([A-Z][A-Za-z ]{1,30})[\"”']\)", text):
        term = m.group(2).strip()
        role = _role(term)
        if not role:
            continue
        name = re.split(r"\b(?:between|and|by|with)\s+", m.group(1))[-1].strip(" ,")
        if term not in [t for _, t, _ in out]:
            out.append((name, term, role))
    return out


def find_parties(text: str, company: str, side: str, answer: Dict[str, str]) -> Tuple[Parties, bool]:
    """Works out which defined term is you. Returns the parties and whether that's certain (from your company name or your answer)."""
    found = defined_parties(text)
    sup = next(((n, t) for n, t, r in found if r == "supplier"), None)
    cus = next(((n, t) for n, t, r in found if r == "customer"), None)
    if answer.get("side") in ("supplier", "customer"):
        side, sure = answer["side"], True
    else:
        sure = False
        first = (company or "").lower().split()
        for n, t, r in found:
            if first and first[0] in n.lower():
                side, sure = r, True
                break
    if not (sup and cus):  # not defined in the usual way: use the role words the contract itself uses most, e.g. "the Contractor"
        def common(words: List[str]) -> str:
            counts = {w: len(re.findall(rf"\b(?:the|The)\s+{w.title()}\b", text)) for w in words}
            best = max(counts, key=counts.get)
            return best.title() if counts[best] else ""
        sup = sup or ((("", common(SUPPLIER_WORDS))) if common(SUPPLIER_WORDS) else None)
        cus = cus or ((("", common(CUSTOMER_WORDS))) if common(CUSTOMER_WORDS) else None)
        if sup and cus:
            mine, theirs = (sup, cus) if side == "supplier" else (cus, sup)
            return Parties(mine[1], theirs[1], mine[0], theirs[0], side), sure
        us, them = ("Supplier", "Client") if side == "supplier" else ("Client", "Supplier")
        if sup or cus:  # only one side is defined: use what is there
            n, t = sup or cus
            r = "supplier" if sup else "customer"
            us, them = (t, them) if r == side else (us, t)
        return Parties(us, them, "", "", side), sure
    mine, theirs = (sup, cus) if side == "supplier" else (cus, sup)
    return Parties(mine[1], theirs[1], mine[0], theirs[0], side), sure


def _amount(num: str, unit: str) -> float:
    v = float(num.replace(",", ""))
    u = (unit or "").lower()
    return v * (1000 if u in ("k", "thousand") else 1_000_000 if u in ("m", "million") else 1)


def find_value(text: str) -> Tuple[Optional[float], str]:
    """The contract's value for a year, from the fees clause: (value, the sentence it came from)."""
    best: Tuple[Optional[float], str] = (None, "")
    for s in sentences(text):
        if not re.search(r"\b(fees?|price|total|value|charges?|retainer|sum of)\b", s, re.I):
            continue
        for m in re.finditer(r"[$£€]\s?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|million|m)?\b(\s*(?:per|a|each|every)\s+(month|quarter|year|annum))?", s, re.I):
            v = _amount(m.group(1), m.group(2) or "")
            per = (m.group(4) or "").lower()
            if not per and re.search(r"\bmonthly (fee|retainer)\b", s, re.I):
                per = "month"
            v *= {"month": 12, "quarter": 4}.get(per, 1)
            if re.search(r"\b(cap|exceed|liabilit|insurance|penalt|interest)\b", s, re.I):
                continue
            if best[0] is None or v > best[0]:
                best = (v, s)
    return best


def days_in(text: str) -> Optional[int]:
    if re.search(r"\bimmediate(ly| effect)\b|\bwithout notice\b", text or "", re.I):
        return 0
    m = re.search(r"\b(\d{1,3})\s*(?:\(\w+\)\s*)?(?:calendar |business |working )?days?\b", text, re.I) or re.search(r"\bnet\s*(\d{1,3})\b", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(" + "|".join(NUM_WORDS) + r")\s+(?:calendar |business |working )?days?\b", text, re.I)
    return NUM_WORDS[m.group(1).lower()] if m else None


def months_in(text: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3})\s*(?:\(\w+\)\s*)?months?\b", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(" + "|".join(NUM_WORDS) + r")\s+months?\b", text, re.I)
    if m:
        return NUM_WORDS[m.group(1).lower()]
    m = re.search(r"\b(\d{1,2}|one|two|three)\s+years?\b", text, re.I)
    if m:
        return 12 * (int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS[m.group(1).lower()])
    return None


def payment_days(sents: List[str]) -> Tuple[Optional[int], str]:
    for s in sents:
        if re.search(r"\b(pay|paid|payment|invoice)", s, re.I) and re.search(r"\bwithin\b|\bnet\s*\d|\bdays? (?:of|from|after) (?:receipt|the date|invoice)", s, re.I):
            d = days_in(s)
            if d:
                return d, s
    return None, ""


# --------------------------------------------------------------------------- chunks for the clause-by-clause review

CHARS_PER_TOKEN = 3.5  # a rough estimate for English contract text; only used to size chunks and estimate cost
CHUNK_TOKENS = 3000  # the most contract text sent in one clause-review request
CHUNK_CLAUSES = 4  # and at most this many clauses, so each request keeps its attention on a few clauses


def tokens(text: str) -> int:
    return int(len(text or "") / CHARS_PER_TOKEN) + 1


def clause_text(c: Clause) -> str:
    head = " ".join(x for x in (c.num + "." if c.num else "", c.heading) if x)
    return f"{head}\n{c.text.strip()}"


def _pieces(c: Clause, budget: int) -> List[str]:
    """A clause small enough for one request, or split at line breaks (then sentences) into pieces that are."""
    full = clause_text(c)
    if tokens(full) <= budget:
        return [full]
    budget -= 15  # room for the "(clause 9, continued)" line on later pieces
    units: List[str] = []
    for line in full.splitlines():
        units += [line] if tokens(line) <= budget else sentences(line)
    out, cur = [], ""
    for u in units:
        if cur and tokens(cur + "\n" + u) > budget:
            out.append(cur)
            cur = ""
        cur = (cur + "\n" + u) if cur else u
    if cur:
        out.append(cur)
    return [p if i == 0 else f"(clause {c.num or c.heading}, continued)\n{p}" for i, p in enumerate(out)]


def chunks(clauses: List[Clause], budget: int = CHUNK_TOKENS, per: int = CHUNK_CLAUSES) -> List[Tuple[str, str]]:
    """(label, text) groups of whole clauses for the clause-by-clause review: each at most `budget` tokens and `per` clauses.
    A clause longer than the budget gets chunks of its own."""
    out: List[Tuple[str, str]] = []
    group: List[Clause] = []
    texts: List[str] = []

    def name(cs: List[Clause]) -> str:
        nums = [c.num or f"'{c.heading}'" for c in cs]
        return f"clause {nums[0]}" if len(nums) == 1 else f"clauses {nums[0]} to {nums[-1]}"

    def flush() -> None:
        if group:
            out.append((name(group), "\n\n".join(texts)))
            group.clear()
            texts.clear()

    for c in clauses:
        pieces = _pieces(c, budget)
        if len(pieces) > 1:
            flush()
            out += [(f"{name([c])}, part {i}", p) for i, p in enumerate(pieces, 1)]
            continue
        if group and (len(group) >= per or tokens("\n\n".join(texts + pieces)) > budget):
            flush()
        group.append(c)
        texts.append(pieces[0])
    flush()
    return out


def outline(clauses: List[Clause]) -> str:
    """The contract's structure in a few lines: clause numbers, headings and subjects. Shared by every clause-review request."""
    return "\n".join(f"- {c.num or '-'} {c.heading}" + (f" [{', '.join(label(a) for a in c.areas)}]" if c.areas else "") for c in clauses)
