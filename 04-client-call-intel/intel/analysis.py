"""The numbers behind every delivery call, worked out in code (no AI):

- Talk ratio: our side's share of talking time (from timestamps). Delivery calls go best when the client talks more.
- Longest monologue: the longest stretch our side talked without the client saying anything.
- Client sentiment: a word-list score of the client's lines, -100 to +100, for the whole call and its first and second half.
- Moments: lines that hit a tracker (risk, scope request, commitment, escalation, budget, competitor, praise, decision).
- Commitments: "I'll / we'll ..." with the deadline turned into a date; flagged when ours have no date.
- Risk score 0-100: escalations 18 each, risks 8, scope requests 8, budget pressure 6, undated promises of ours 5, competitor mentions 12,
  negative sentiment up to 30, minus praise. Capped at 0-100. Level: high at 60, medium at 30.
- Coaching score 0-100: talk ratio in range 25, concerns acknowledged 25, our promises dated 20, next step agreed 15,
  no monologue over 60 seconds 15.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Dict, List, Optional

from .text import due_from, parse_day

TRACKERS = {
    "escalation": {"label": "Escalation", "rx": r"unacceptable|not signing|reconsider(?:ing)? the renewal|escalat|frustrat|disappoint|lost (?:confidence|trust)|"
                                                 r"second time we've asked|not happy|on hope|cancel the contract|walk away"},
    "risk": {"label": "Risk", "rx": r"\brisk\b|worried|concern|slipp|might slip|\bdelay(?:s|ed)?\b(?! shipments)|missed|at risk|blocked|waiting on|behind"},
    "scope": {"label": "Scope request", "rx": r"could you also|can you also|can we also|while we're at it|one more thing|on top of that|extra pages?|"
                                             r"add (?:a|an|some|two|three|the) [\w-]+|change request|out of scope|not in the (?:sow|statement of work)"},
    "budget": {"label": "Budget", "rx": r"\bbudget|\bcost|\binvoice|\bprice|\bretainer|\$\d|per month|a month\b"},
    "competitor": {"label": "Competitor", "rx": r"another agency|other agenc|going in-house|quoted us|cheaper elsewhere|other vendor|talking to others"},
    "praise": {"label": "Praise", "rx": r"\bgreat\b|\blove\b|brilliant|really helpful|thank you|impressed|excellent|perfect|well done|looks great"},
    "decision": {"label": "Decision", "rx": r"let's (?:go|move|park|freeze|keep|hold|meet|add|drop)|we'll go with|we've decided|agreed (?:to|that)|going forward"},
}
COMPILED = {k: re.compile(v["rx"], re.I) for k, v in TRACKERS.items()}
PROMISE = re.compile(r"\b(?:i'll|i will|we'll|we will|i'm going to|let me)\s+(?:\w+\s+){0,3}?"
                     r"(send|have|get|chase|check|confirm|share|book|schedule|draft|deliver|ship|fix|scope|update|follow up|call|review|sort|"
                     r"put together|write up|prepare|run|move|refund|add)\b", re.I)
ACK = re.compile(r"you're right|i understand|understood|i'm sorry|apologi|fair point|that's fair|i hear you|completely agree|totally get", re.I)
NEXT = re.compile(r"next (?:week|call|step)|let's meet|same time|book (?:a|in)|follow-up call|review (?:it|progress) (?:on|together)|catch up", re.I)
QUESTION = re.compile(r"\?")
OPEN_Q = re.compile(r"^(?:so,?\s+|and\s+)?(?:what|how|why|which|walk me|tell me|help me understand)\b", re.I)
POS = {"great", "love", "thanks", "thank", "helpful", "happy", "brilliant", "perfect", "excellent", "good", "pleased", "impressed", "glad",
       "appreciate", "works", "nice", "smooth", "fantastic", "clear", "like", "better", "fine",
       "agreed", "yes", "fair", "workable", "helps"}
NEG = {"unacceptable", "concern", "concerned", "worried", "frustrated", "frustrating", "disappointed", "slipping", "slipped", "missed", "delay", "delayed",
       "problem", "problems", "issue", "wrong", "bad", "angry", "blocked", "twice", "cut", "hope", "late", "risk", "manually", "hand", "still",
       "again", "candid", "reconsidering", "quoted", "cheaper", "expensive", "broken", "complaints"}
MONOLOGUE_MAX = 60


def sentiment(text: str) -> Optional[float]:
    toks = re.findall(r"[a-z']+", (text or "").lower())
    p = sum(1 for t in toks if t in POS)
    n = sum(1 for t in toks if t in NEG)
    if p + n == 0:
        return None
    return (p - n) / (p + n)


def _avg(xs: List[float]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def analyse(call: dict, side_of: Callable[[str], str]) -> dict:
    lines = call.get("lines") or []
    on = parse_day(call.get("date")) or date.today()
    for i, l in enumerate(lines):
        nxt = lines[i + 1]["t"] if i + 1 < len(lines) else l["t"] + max(3.0, len(l["text"].split()) / 2.6)
        l["dur"] = max(1.0, nxt - l["t"])
        l["side"] = side_of(l["speaker"])
    total = sum(l["dur"] for l in lines) or 1.0
    ours = [l for l in lines if l["side"] == "us"]
    theirs = [l for l in lines if l["side"] == "them"]
    talk = sum(l["dur"] for l in ours) / total
    longest, run, run_start = 0.0, 0.0, 0
    for l in lines:
        if l["side"] == "us":
            run += l["dur"]
            if run > longest:
                longest, run_start = run, l["n"]
        else:
            run = 0.0
    moments: List[dict] = []
    for l in lines:
        for k, rx in COMPILED.items():
            if k in ("escalation", "scope", "competitor") and l["side"] == "us":
                continue  # these trackers are about what the client says
            if k == "praise" and l["side"] == "us":
                continue
            if rx.search(l["text"]):
                moments.append({"tracker": k, "label": TRACKERS[k]["label"], "line": l["n"], "t": l["t"], "speaker": l["speaker"], "side": l["side"], "text": l["text"]})
    commitments = []
    for l in lines:
        m = PROMISE.search(l["text"])
        if m and "?" not in l["text"][m.start():]:
            due, phrase = due_from(l["text"][m.start():], on)
            commitments.append({"line": l["n"], "owner": l["speaker"], "side": l["side"], "text": l["text"], "due": due.isoformat() if due else "", "due_text": phrase})
            moments.append({"tracker": "commitment", "label": "Commitment", "line": l["n"], "t": l["t"], "speaker": l["speaker"], "side": l["side"], "text": l["text"]})
    moments.sort(key=lambda x: (x["line"], x["tracker"]))
    concerns = [m for m in moments if m["tracker"] in ("escalation", "risk") and m["side"] == "them"]
    acked = 0
    for c in concerns:
        reply = next((l for l in lines[c["line"] + 1:c["line"] + 3] if l["side"] == "us"), None)
        if reply and ACK.search(reply["text"]):
            acked += 1
    sents = [sentiment(l["text"]) for l in theirs]
    half = len(theirs) // 2 or 1
    s_all, s_first, s_second = _avg(sents), _avg(sents[:half]), _avg(sents[half:])
    count = lambda k: sum(1 for m in moments if m["tracker"] == k)  # noqa: E731
    our_promises = [c for c in commitments if c["side"] == "us"]
    undated = sum(1 for c in our_promises if not c["due"])
    risk = (18 * count("escalation") + 8 * count("risk") + 8 * count("scope") + 6 * count("budget") + 5 * undated + 12 * count("competitor")
            + (round(-30 * s_all) if s_all is not None and s_all < 0 else 0) - 4 * count("praise"))
    risk = max(0, min(100, risk))
    qs = [l for l in ours if QUESTION.search(l["text"])]
    open_qs = [l for l in qs if OPEN_Q.search(l["text"])]
    parts = {
        "Talk ratio in range": 25 if 0.25 <= talk <= 0.55 else max(0, 25 - round(abs(talk - (0.55 if talk > 0.55 else 0.25)) * 100)),
        "Concerns acknowledged": 25 if not concerns else round(25 * acked / len(concerns)),
        "Our promises dated": 20 if our_promises and not undated else (10 if our_promises else 12),
        "Next step agreed": 15 if any(NEXT.search(l["text"]) for l in lines) else 0,
        "No long monologues": 15 if longest <= MONOLOGUE_MAX else max(0, 15 - round((longest - MONOLOGUE_MAX) / 10)),
    }
    lead = max({l["speaker"] for l in ours} or {""}, key=lambda n: sum(l["dur"] for l in ours if l["speaker"] == n))
    return {"id": call["id"], "talk_ratio": round(talk, 3), "longest_monologue": round(longest), "monologue_line": run_start,
            "duration": round(lines[-1]["t"] + lines[-1]["dur"]) if lines else 0, "questions": len(qs), "open_questions": len(open_qs), "client_questions": sum(1 for l in theirs if "?" in l["text"]),
            "sentiment": None if s_all is None else round(100 * s_all), "sentiment_first": None if s_first is None else round(100 * s_first),
            "sentiment_second": None if s_second is None else round(100 * s_second),
            "risk": risk, "risk_level": "high" if risk >= 60 else "medium" if risk >= 30 else "low",
            "moments": moments, "counts": {k: count(k) for k in list(TRACKERS) + ["commitment"]},
            "commitments": commitments, "concerns": len(concerns), "acknowledged": acked,
            "coaching_parts": parts, "coaching_score": sum(parts.values()), "lead": lead,
            "speakers": [{"name": n, "side": side_of(n), "seconds": round(sum(l["dur"] for l in lines if l["speaker"] == n))}
                         for n in dict.fromkeys(l["speaker"] for l in lines)]}


TIPS = {
    "Talk ratio in range": "Talk less on delivery calls: ask, then let the client talk. Aim for under half the airtime.",
    "Concerns acknowledged": "When the client raises a concern, acknowledge it first (\"You're right, that slipped\") before explaining.",
    "Our promises dated": "Put a day on every promise: \"I'll send it by Friday\", not \"soon\".",
    "Next step agreed": "End with a next step in the diary, so the call has a clear follow-through.",
    "No long monologues": "Break long explanations into short answers and check in after a minute.",
}


def coaching_notes(m: dict) -> List[str]:
    parts = m["coaching_parts"]
    weights = {"Talk ratio in range": 25, "Concerns acknowledged": 25, "Our promises dated": 20, "Next step agreed": 15, "No long monologues": 15}
    worst = sorted(parts, key=lambda k: parts[k] / weights[k])[:2]
    notes = [TIPS[k] for k in worst if parts[k] < weights[k]]
    if m["longest_monologue"] > MONOLOGUE_MAX:
        notes.insert(0, f"{m['lead']} talked for {m['longest_monologue']} seconds without a break (line L{m['monologue_line']}).")
    return notes[:3] or ["A well-run call: balanced airtime, concerns acknowledged, dated promises and a next step."]


def brief_rules(call: dict, m: dict) -> dict:
    """A plain summary when Claude is off: the facts in sentences, the top moments, and the coaching tips."""
    c = m["counts"]
    bits = [f"{call['title']} with {call.get('account', 'the client')}: client sentiment {m['sentiment'] if m['sentiment'] is not None else 'neutral'}, "
            f"risk {m['risk']} ({m['risk_level']})."]
    if c["escalation"]:
        bits.append(f"{c['escalation']} escalation moment(s).")
    if c["scope"]:
        bits.append(f"{c['scope']} scope request(s) to log as change requests.")
    if m["commitments"]:
        bits.append(f"{len(m['commitments'])} commitment(s), {sum(1 for x in m['commitments'] if x['side'] == 'us' and not x['due'])} of ours without a date.")
    order = ["escalation", "scope", "risk", "competitor", "budget", "decision", "commitment", "praise"]
    key = sorted(m["moments"], key=lambda x: (order.index(x["tracker"]), x["line"]))[:4]
    return {"summary": " ".join(bits), "key_moments": [{"line": f"L{x['line']}", "why": x["label"], "quote": x["text"]} for x in key],
            "coaching": coaching_notes(m), "next_step": ""}


def account_trends(calls: List[dict], metrics: Dict[str, dict]) -> List[dict]:
    by: Dict[str, List[dict]] = {}
    for c in calls:
        by.setdefault(c.get("account") or "Internal", []).append(c)
    out = []
    for acc, cs in by.items():
        cs = sorted(cs, key=lambda c: c.get("date", ""))
        series = [{"id": c["id"], "date": c.get("date", ""), "title": c["title"], "sentiment": metrics[c["id"]]["sentiment"],
                   "risk": metrics[c["id"]]["risk"], "talk_ratio": metrics[c["id"]]["talk_ratio"]} for c in cs]
        first, last = series[0], series[-1]
        open_ours = [x for c in cs for x in metrics[c["id"]]["commitments"] if x["side"] == "us"]
        prev = series[-2] if len(series) > 1 else last  # trend = the latest call against the one before it
        trend = "worsening" if last["risk"] - prev["risk"] >= 15 else "improving" if prev["risk"] - last["risk"] >= 15 else "steady"
        out.append({"account": acc, "calls": len(cs), "series": series, "last_risk": last["risk"], "last_sentiment": last["sentiment"], "trend": trend,
                    "commitments": len(open_ours), "scope_requests": sum(metrics[c["id"]]["counts"]["scope"] for c in cs),
                    "escalations": sum(metrics[c["id"]]["counts"]["escalation"] for c in cs)})
    return sorted(out, key=lambda a: -a["last_risk"])


def coaching_table(calls: List[dict], metrics: Dict[str, dict], team: List[str]) -> List[dict]:
    rows = []
    for person in team:
        led = [metrics[c["id"]] for c in calls if metrics[c["id"]]["lead"] == person]
        mine = [x for c in calls for x in metrics[c["id"]]["commitments"] if x["owner"] == person]
        if not led and not mine:
            continue
        avg = lambda f: round(sum(m[f] for m in led) / len(led), 3) if led else None  # noqa: E731
        parts: Dict[str, float] = {}
        for m in led:
            for k, v in m["coaching_parts"].items():
                parts[k] = parts.get(k, 0) + v / len(led)
        weakest = min(parts, key=lambda k: parts[k] / {"Talk ratio in range": 25, "Concerns acknowledged": 25, "Our promises dated": 20,
                                                       "Next step agreed": 15, "No long monologues": 15}[k]) if parts else ""
        rows.append({"name": person, "calls_led": len(led), "avg_score": round(avg("coaching_score")) if led else None, "avg_talk_ratio": avg("talk_ratio"),
                     "longest_monologue": max((m["longest_monologue"] for m in led), default=0), "questions_per_call": avg("questions"),
                     "commitments": len(mine), "dated_pct": round(100 * sum(1 for x in mine if x["due"]) / len(mine)) if mine else None,
                     "focus": weakest, "tip": TIPS.get(weakest, "")})
    return sorted(rows, key=lambda r: (r["avg_score"] is None, r["avg_score"] or 0))
