"""Claude's jobs in Client Call Intel, and the checks every answer must pass.

1. Call brief: per call, a summary, the key moments (line + why + exact quote), coaching notes and a next step.
   All calls go through Engine.ask_many: parallel normal calls, or one Message Batch at half price with --batch.
   The scores are computed in code (analysis.py) and handed to Claude; Claude explains, it never scores.
2. Ask: an agent loop with read-only tools over the call library (search moments, read a call's metrics, list calls).

Checks: every line ref must exist and its quote must be word for word on that line; numbers and month-day dates must
appear in the transcript or the computed metrics. Failures go back to Claude once; if still failing, the rule-based
brief is used. Transcripts are third-party text: wrapped with untrusted() and scanned with GuardLog.
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Sequence

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .text import quote_in, ungrounded, words

S = {"type": "string"}


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


BRIEF_SCHEMA = _obj({"summary": S, "key_moments": {"type": "array", "items": _obj({"line": S, "why": S, "quote": S})},
                     "coaching": {"type": "array", "items": S}, "next_step": S})
ASK_SCHEMA = _obj({"answer": S, "citations": {"type": "array", "items": S}})

BRIEF_SYSTEM = """You review a recorded delivery call between an agency and its client, for the agency's delivery lead.
The metrics (talk ratio, sentiment, risk score, coaching score, moments) were computed by code: use them, never recompute or change them.
- summary: 2-4 plain sentences: what happened, how the client feels, what is at risk.
- key_moments: the 2-5 moments a busy lead should replay. line = the line ref (like L7), why = a few words, quote = exact words from that line (at most 25 words).
- coaching: 2-3 specific, kind, actionable notes for the agency people on the call, tied to what they actually said.
- next_step: the one thing the account lead should do next.
Use only numbers, names and dates that appear in the transcript or the metrics."""

ASK_SYSTEM = """You answer a delivery lead's question about their client calls, using the tools to search the call library.
Answer in 1-3 sentences and cite every line you used as call_id:L<n>. Use only what the tools returned."""


def transcript_text(lines: Sequence[dict]) -> str:
    return "\n".join(f"L{l['n']} [{l['t']:.0f}s] {l['speaker']} ({l.get('side', '')}): {l['text']}" for l in lines)


def metrics_text(m: dict) -> str:
    keep = {k: m[k] for k in ("talk_ratio", "longest_monologue", "duration", "questions", "open_questions", "sentiment", "sentiment_first",
                              "sentiment_second", "risk", "risk_level", "counts", "coaching_parts", "coaching_score", "lead", "concerns", "acknowledged")}
    keep["talk_ratio_pct"] = round(100 * m["talk_ratio"])
    keep["speakers"] = m["speakers"]
    return json.dumps(keep, ensure_ascii=False)


def brief_problems(raw: dict, call: dict, m: dict) -> List[str]:
    p: List[str] = []
    lines = {f"L{l['n']}": l for l in call.get("lines") or []}
    source = transcript_text(lines.values()) + "\n" + metrics_text(m) + "\n" + call.get("date", "")
    for n, k in enumerate(raw.get("key_moments") or [], 1):
        line = lines.get(k.get("line", ""))
        if line is None:
            p.append(f"key_moments #{n}: line {k.get('line') or '(none)'} does not exist")
        elif not quote_in(k.get("quote", ""), line["text"]):
            p.append(f'key_moments #{n}: the quote "{k.get("quote", "")[:60]}" is not word for word on line {k["line"]}')
    for where, text in [("summary", raw.get("summary", "")), ("next_step", raw.get("next_step", ""))] + \
            [(f"coaching #{i}", c) for i, c in enumerate(raw.get("coaching") or [], 1)]:
        p += ungrounded(text, source, where)
    if not str(raw.get("summary", "")).strip():
        p.append("summary is empty")
    return p


def briefs_live(engine: Engine, calls: Sequence[dict], metrics: Dict[str, dict], guard: GuardLog, batch: bool = False) -> Dict[str, dict]:
    jobs = []
    system = system_blocks(BRIEF_SYSTEM)
    by_id = {c["id"]: c for c in calls}
    for c in calls:
        guard.scan(f"call \"{c['title']}\"", " ".join(l["text"] for l in c.get("lines") or []))
        user = (f"Call: {c['title']} with {c.get('account', '')} on {c.get('date', '')} ({c.get('type', '')}).\n"
                f"Metrics (computed by code): {metrics_text(metrics[c['id']])}\n\nTranscript:\n" + untrusted(transcript_text(c.get("lines") or []), "call transcript"))
        jobs.append((c["id"], system, user))
    out = engine.ask_many("call brief", jobs, BRIEF_SCHEMA, effort="medium", thinking=True, batch=batch,
                          validate=lambda cid, raw: brief_problems(raw, by_id[cid], metrics[cid]))
    return {cid: raw for cid, raw in out.items() if isinstance(raw, dict) and not brief_problems(raw, by_id[cid], metrics[cid])}


# ----------------------------------------------------------------------------- search and ask


def search(calls: Sequence[dict], metrics: Dict[str, dict], query: str = "", tracker: str = "", account: str = "", limit: int = 50) -> List[dict]:
    q = set(words(query))
    hits = []
    for c in calls:
        if account and (c.get("account") or "").lower() != account.lower():
            continue
        tracked = {}
        for mo in metrics[c["id"]]["moments"]:
            tracked.setdefault(mo["line"], []).append(mo["tracker"])
        for l in c.get("lines") or []:
            tags = tracked.get(l["n"], [])
            if tracker and tracker not in tags:
                continue
            score = len(q & set(words(l["text"] + " " + l["speaker"]))) if q else 1
            if q and query.lower() in l["text"].lower():
                score += 2
            if score <= 0:
                continue
            hits.append((score, c.get("date", ""), {"ref": f"{c['id']}:L{l['n']}", "call_id": c["id"], "call": c["title"], "account": c.get("account", ""),
                                                    "date": c.get("date", ""), "line": l["n"], "t": l["t"], "speaker": l["speaker"], "side": l.get("side", ""),
                                                    "text": l["text"], "trackers": tags}))
    hits.sort(key=lambda h: (-h[0], h[1]), reverse=False)
    hits.sort(key=lambda h: h[0], reverse=True)
    return [h for _, _, h in hits[:limit]]


def ask_problems(raw: dict, calls: Sequence[dict], metrics: Dict[str, dict]) -> List[str]:
    refs = {f"{c['id']}:L{l['n']}" for c in calls for l in c.get("lines") or []}
    p = [f"citation {x} is not a call line" for x in raw.get("citations") or [] if x not in refs]
    if not raw.get("citations"):
        p.append("the answer cites nothing")
    source = "\n".join(c.get("date", "") + "\n" + transcript_text(c.get("lines") or []) + metrics_text(metrics[c["id"]]) for c in calls)
    p += ungrounded(raw.get("answer", ""), source, "answer")
    return p


def ask_live(engine: Engine, calls: Sequence[dict], metrics: Dict[str, dict], question: str, guard: GuardLog) -> Optional[dict]:
    guard.scan("question", question)

    def search_moments(query: str, tracker: str) -> list:
        return [dict({k: h[k] for k in ("ref", "call", "account", "date", "speaker", "trackers")}, text=untrusted(h["text"], "call transcript"))
                for h in search(calls, metrics, query, tracker, limit=12)]

    def call_metrics(call_id: str) -> dict:
        if call_id not in metrics:
            raise ValueError(f"no call {call_id}")
        return json.loads(metrics_text(metrics[call_id]))

    def list_calls() -> list:
        return [{"id": c["id"], "title": c["title"], "account": c.get("account"), "date": c.get("date"), "risk": metrics[c["id"]]["risk"]} for c in calls]

    tools = [Tool("search_moments", "Search call lines by keywords; tracker filters to escalation, risk, scope, budget, competitor, praise, decision, "
                  "commitment, or '' for any.", {"query": S, "tracker": S}, search_moments),
             Tool("call_metrics", "The computed metrics for one call (talk ratio, sentiment, risk, coaching score).", {"call_id": S}, call_metrics),
             Tool("list_calls", "Every call with id, account, date and risk score.", {}, list_calls)]
    raw, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), f"Question: {question}", tools, ASK_SCHEMA, effort="medium", max_turns=6)
    if ask_problems(raw, calls, metrics):
        return None
    raw["trace"] = [t["tool"] for t in trace]
    return raw
