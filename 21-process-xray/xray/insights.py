"""Claude in Process X-Ray: the X-Ray explanation and Ask. Every call goes through claude_engine.Engine.

1. Explain (effort high, adaptive thinking). Claude gets the computed process facts (code did all the maths) plus the
   summaries of example tickets, wrapped as untrusted data. It returns a headline, findings and recommendations.
   Every number must match a computed figure (honest rounding only), every ticket key must exist, every activity
   must be a real step, and no dates may be invented. A failing answer goes back once with the exact problems
   (the engine's repair loop); findings that still fail are dropped, and if none survive the rule-based findings
   are shown instead.
2. Ask (agent loop, effort medium). Claude can call read-only look-ups over the analysis (activity, transition,
   variants, case, breakdown) before answering. Same number and ticket checks; repaired once.

Without a key the demo shows saved answers (checked by the same rules) and your own data gets rule-based findings.
"""
from __future__ import annotations

import json
import re
import statistics
from typing import Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .mining import EventLog
from .verify import Facts, annotate, check_text

CASE_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")

EXPLAIN_SYSTEM = """You are a process-mining analyst explaining a delivery team's ticket workflow to a busy project director.

You get facts that code has already computed from the event log: throughput times, time spent in each step, the
directly-follows graph, variants, rework loops, conformance against the intended flow, and drivers (which client,
type or priority is over-represented in slow, reworked or non-conforming tickets). You also get the summaries of a
few example tickets, which are third-party text.

Write a short, plain-English X-Ray:
- headline: one sentence, the single most important thing about how this process really runs.
- findings: 3 to 5, most important first. Each names the step it is about (activity: exactly one of the activity
  names in the facts, or "" for the whole process), explains what is happening and why it matters, and lists up to
  3 ticket keys from the facts as evidence_cases.
- recommendations: 2 to 4 concrete changes a project lead could make this week.

Rules: use only numbers that appear in the facts (you may round, e.g. 4.27 -> 4.3). Never compute new figures, never
invent tickets, dates or causes the facts do not support. Write days as "4.3 days" and rates as "23.5%"."""

ASK_SYSTEM = """You answer questions about a team's ticket workflow using a process-mining analysis that code has already computed.
Use the tools to look up exactly what you need. Answer in 2 to 5 plain sentences for a busy project director.
Use only numbers returned by the tools or present in the overview (rounding is fine). Cite up to 4 ticket keys you
looked at in "cases". If the data cannot answer the question, say so plainly."""

EXPLAIN_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["headline", "findings", "recommendations"],
    "properties": {
        "headline": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "required": ["title", "detail", "activity", "severity", "evidence_cases"],
                                                 "properties": {"title": {"type": "string"}, "detail": {"type": "string"},
                                                                "activity": {"type": "string"},
                                                                "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                                                                "evidence_cases": {"type": "array", "items": {"type": "string"}}}}},
        "recommendations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["action", "why"],
                                                        "properties": {"action": {"type": "string"}, "why": {"type": "string"}}}},
    },
}
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "cases"],
              "properties": {"answer": {"type": "string"}, "cases": {"type": "array", "items": {"type": "string"}}}}


# ----------------------------------------------------------------------------- facts given to Claude


def compact_facts(result: dict) -> dict:
    """What Claude sees: everything computed, minus the per-case table (too long, and not needed)."""
    return {
        "summary": result["summary"], "intended_flow": result["model"],
        "activities": [{k: a[k] for k in ("name", "events", "cases", "median_days", "p90_days", "total_days", "share_of_time",
                                          "repeat_rate", "open_now", "slowest_cases")} for a in result["activities"]],
        "transitions": [{k: e[k] for k in ("from", "to", "count", "cases", "median_days", "backward", "example_cases")}
                        for e in result["edges"][:30]],
        "variants": [{k: v[k] for k in ("id", "steps", "cases", "share", "median_days", "conforming", "deviations", "example_cases")}
                     for v in result["variants"][:8]],
        "rework_loops": result["loops"], "deviations": result["deviations"][:10], "drivers": result["drivers"],
        "bottlenecks_by_total_time": result["bottlenecks"],
        "median_days_per_step_by_client": result.get("step_matrix", {}).get("client", []),
    }


def facts_index(result: dict) -> Facts:
    return Facts(compact_facts(result))


def known_cases(log: EventLog) -> set:
    return set(log.cases)


def example_text(result: dict, log: EventLog, guard: Optional[GuardLog] = None, limit: int = 18) -> str:
    """Summaries of the tickets the facts point at, wrapped as untrusted third-party text."""
    ids: List[str] = []
    for a in result["activities"]:
        ids += a["slowest_cases"][:2]
    for lp in result["loops"][:3]:
        ids += lp["example_cases"][:2]
    for d in result["deviations"][:3]:
        ids += d["example_cases"][:2]
    seen, lines = set(), []
    for cid in ids:
        if cid in seen or cid not in log.cases:
            continue
        seen.add(cid)
        c = log.cases[cid]
        if guard is not None:
            guard.scan(f"ticket {cid}", c.summary)
        lines.append(f"{cid} ({c.attrs.get('client', '')}, {c.attrs.get('type', '')}): {c.summary}")
        if len(lines) >= limit:
            break
    return untrusted("\n".join(lines), "ticket summaries")


def scan_all(log: EventLog, guard: GuardLog) -> None:
    for cid, c in log.cases.items():
        if c.summary:
            guard.scan(f"ticket {cid}", c.summary)


# ----------------------------------------------------------------------------- validators


def _text_problems(where: str, text: str, facts: Facts, cases: set) -> List[str]:
    return check_text(where, text or "", facts, CASE_RE, cases)


def explain_problems(raw: dict, result: dict, log: EventLog) -> List[str]:
    facts, cases = facts_index(result), known_cases(log)
    acts = {a["name"] for a in result["activities"]}
    p: List[str] = []
    if not isinstance(raw, dict) or not isinstance(raw.get("findings"), list):
        return ["the answer is missing its findings"]
    p += _text_problems("headline", raw.get("headline", ""), facts, cases)
    for i, f in enumerate(raw.get("findings", []), start=1):
        where = f"finding {i}"
        if f.get("activity") and f["activity"] not in acts:
            p.append(f'{where}: activity "{f["activity"]}" is not a step in this process (use one of: {", ".join(sorted(acts))})')
        for cid in f.get("evidence_cases", []):
            if cid not in cases:
                p.append(f"{where}: evidence case {cid} does not exist")
        p += _text_problems(where, f.get("title", "") + " " + f.get("detail", ""), facts, cases)
    for i, r in enumerate(raw.get("recommendations", []), start=1):
        p += _text_problems(f"recommendation {i}", r.get("action", "") + " " + r.get("why", ""), facts, cases)
    return p


def keep_valid(raw: dict, result: dict, log: EventLog) -> dict:
    """After the repair loop: drop any finding or recommendation that still fails."""
    facts, cases = facts_index(result), known_cases(log)
    acts = {a["name"] for a in result["activities"]}
    findings = []
    for f in raw.get("findings", []):
        bad = (f.get("activity") and f["activity"] not in acts) or any(c not in cases for c in f.get("evidence_cases", [])) \
            or _text_problems("x", f.get("title", "") + " " + f.get("detail", ""), facts, cases)
        if not bad:
            findings.append(f)
    recs = [r for r in raw.get("recommendations", []) if not _text_problems("x", r.get("action", "") + " " + r.get("why", ""), facts, cases)]
    head = raw.get("headline", "") if not _text_problems("x", raw.get("headline", ""), facts, cases) else ""
    return {"headline": head, "findings": findings, "recommendations": recs}


def ask_problems(raw: dict, result: dict, log: EventLog, extra_facts: Optional[list] = None) -> List[str]:
    facts = Facts(compact_facts(result), extra_facts or [])
    cases = known_cases(log)
    p = _text_problems("answer", raw.get("answer", ""), facts, cases)
    for cid in raw.get("cases", []):
        if cid not in cases:
            p.append(f"cited case {cid} does not exist")
    return p


def decorate(answer: dict, result: dict, extra_facts: Optional[list] = None) -> dict:
    """Adds per-number verification spans for the page."""
    facts = Facts(compact_facts(result), extra_facts or [])
    out = json.loads(json.dumps(answer))
    if "headline" in out:
        out["headline_spans"] = annotate(out.get("headline", ""), facts, CASE_RE)
        for f in out.get("findings", []):
            f["detail_spans"] = annotate(f.get("detail", ""), facts, CASE_RE)
        for r in out.get("recommendations", []):
            r["why_spans"] = annotate(r.get("why", ""), facts, CASE_RE)
    if "answer" in out:
        out["answer_spans"] = annotate(out.get("answer", ""), facts, CASE_RE)
    nums = [s for k in ("headline_spans", "answer_spans") for s in out.get(k, []) if s.get("num")]
    for f in out.get("findings", []):
        nums += [s for s in f.get("detail_spans", []) if s.get("num")]
    for r in out.get("recommendations", []):
        nums += [s for s in r.get("why_spans", []) if s.get("num")]
    out["numbers_checked"] = len(nums)
    out["numbers_verified"] = sum(1 for s in nums if s["ok"])
    return out


# ----------------------------------------------------------------------------- rule-based findings (no Claude)


def rule_findings(result: dict) -> dict:
    s = result["summary"]
    acts = sorted([a for a in result["activities"] if a["median_days"] > 0], key=lambda a: -a["total_days"])
    findings = []
    if acts:
        a = acts[0]
        findings.append({"title": f"{a['name']} holds the most time", "activity": a["name"], "severity": "high",
                         "detail": f"Tickets spend a median {a['median_days']} days in {a['name']} (P90 {a['p90_days']} days), {a['share_of_time']}% of all recorded time.",
                         "evidence_cases": a["slowest_cases"][:3]})
    if result["loops"]:
        lp = result["loops"][0]
        findings.append({"title": f"Rework loop: {lp['from']} back to {lp['to']}", "activity": lp["from"], "severity": "high",
                         "detail": f"{lp['cases']} tickets ({lp['rate']}% of cases) went back from {lp['from']} to {lp['to']}.",
                         "evidence_cases": lp["example_cases"][:3]})
    for d in result["deviations"][:2]:
        if d["type"] == "rework":
            continue
        findings.append({"title": d["detail"], "activity": "", "severity": "medium",
                         "detail": f"{d['cases']} tickets ({d['rate']}%) show this deviation from the intended flow.",
                         "evidence_cases": d["example_cases"][:3]})
    for dr in result["drivers"][:2]:
        label = {"slow": "slow", "rework": "reworked", "nonconforming": "off the intended flow"}[dr["metric"]]
        findings.append({"title": f"{dr['value']} tickets are more often {label}", "activity": "", "severity": "medium",
                         "detail": f"{dr['rate']}% of {dr['value']} tickets are {label}, against {dr['overall']}% overall ({dr['lift']} times).",
                         "evidence_cases": []})
    return {"headline": f"Median ticket takes {s['median_throughput_days']} days end to end; {s['conformance_rate']}% follow the intended flow.",
            "findings": findings[:5], "recommendations": []}


def search_answer(question: str, result: dict) -> dict:
    """No Claude: answer from the computed facts that match the question's words."""
    q = question.lower()
    s = result["summary"]
    bits, cases = [], []
    for a in result["activities"]:
        if a["name"].lower() in q:
            bits.append(f"{a['name']}: {a['events']} visits across {a['cases']} tickets, median {a['median_days']} days, "
                        f"P90 {a['p90_days']} days, {a['share_of_time']}% of all time.")
            cases += a["slowest_cases"][:2]
    for d in result["drivers"]:
        if d["value"].lower().split()[0] in q:
            bits.append(f"{d['value']}: {d['metric']} rate {d['rate']}% against {d['overall']}% overall.")
    if any(w in q for w in ("rework", "loop", "back", "bounce")) and result["loops"]:
        lp = result["loops"][0]
        bits.append(f"Biggest loop: {lp['from']} back to {lp['to']}, {lp['cases']} tickets ({lp['rate']}%).")
        cases += lp["example_cases"][:2]
    if not bits:
        bits.append(f"{s['cases']} tickets; median {s['median_throughput_days']} days end to end; rework {s['rework_rate']}%; "
                    f"{s['conformance_rate']}% follow the intended flow.")
    return {"answer": " ".join(bits), "cases": cases[:4], "mode": "search"}


# ----------------------------------------------------------------------------- live Claude


def run_explain(engine: Engine, result: dict, log: EventLog, guard: GuardLog) -> Tuple[dict, bool]:
    facts = json.dumps(compact_facts(result), ensure_ascii=False)
    shared = "COMPUTED PROCESS FACTS (JSON):\n" + facts + "\n\nEXAMPLE TICKETS:\n" + example_text(result, log, guard)
    raw = engine.ask("explain", system_blocks(EXPLAIN_SYSTEM, shared), "Write the X-Ray for this process.", EXPLAIN_SCHEMA,
                     effort="high", validate=lambda r: explain_problems(r, result, log))
    clean = keep_valid(raw, result, log)
    return clean, bool(clean["findings"])


def make_tools(result: dict, log: EventLog, guard: GuardLog, seen: list) -> List[Tool]:
    acts = {a["name"].lower(): a for a in result["activities"]}

    def note(x):
        seen.append(x)
        return x

    def get_activity(name: str) -> dict:
        a = acts.get(name.lower())
        if a is None:
            raise ValueError(f"No step '{name}'. Steps: {', '.join(x['name'] for x in result['activities'])}")
        return note(a)

    def get_transition(from_step: str, to_step: str) -> dict:
        e = next((e for e in result["edges"] if e["from"].lower() == from_step.lower() and e["to"].lower() == to_step.lower()), None)
        return note(e or {"from": from_step, "to": to_step, "count": 0})

    def get_variants(limit: int) -> list:
        return note(result["variants"][:max(1, min(int(limit), 15))])

    def get_case(case_id: str) -> dict:
        row = next((c for c in result["cases"] if c["id"] == case_id), None)
        if row is None:
            raise ValueError(f"No ticket {case_id}")
        c = log.cases[case_id]
        guard.scan(f"ticket {case_id}", c.summary)
        return note({**row, "summary": untrusted(c.summary, f"ticket {case_id}")})

    def breakdown(attribute: str) -> list:
        rows: Dict[str, dict] = {}
        for c in result["cases"]:
            v = c.get(attribute, "")
            if not v:
                continue
            r = rows.setdefault(v, {"value": v, "cases": 0, "rework": 0, "nonconforming": 0, "closed_days": []})
            r["cases"] += 1
            r["rework"] += c["rework"]
            r["nonconforming"] += not c["conforming"]
            if c["closed"]:
                r["closed_days"].append(c["days"])
        out = []
        for r in rows.values():
            ds = sorted(r.pop("closed_days"))
            r["median_days"] = round(statistics.median(ds), 1) if ds else None
            r["rework_rate"] = round(100.0 * r["rework"] / r["cases"], 1)
            r["nonconforming_rate"] = round(100.0 * r["nonconforming"] / r["cases"], 1)
            out.append(r)
        return note(sorted(out, key=lambda r: -r["cases"]))

    return [
        Tool("get_activity", "Stats for one process step: visits, tickets, median/P90 days, share of time, repeats, slowest tickets.",
             {"name": {"type": "string"}}, get_activity),
        Tool("get_transition", "Stats for one directly-follows transition between two steps.",
             {"from_step": {"type": "string"}, "to_step": {"type": "string"}}, get_transition),
        Tool("get_variants", "The most common paths through the process.", {"limit": {"type": "integer"}}, get_variants),
        Tool("get_case", "One ticket: its path, days, deviations and summary (third-party text).", {"case_id": {"type": "string"}}, get_case),
        Tool("breakdown", "Per value of client, type or priority: tickets, median days, rework and non-conformance rates.",
             {"attribute": {"type": "string", "enum": ["client", "type", "priority"]}}, breakdown),
    ]


def run_ask(engine: Engine, question: str, result: dict, log: EventLog, guard: GuardLog) -> Tuple[dict, List[dict], List[str]]:
    seen: list = []
    tools = make_tools(result, log, guard, seen)
    overview = json.dumps({"summary": result["summary"], "steps": [a["name"] for a in result["activities"]],
                           "bottlenecks": result["bottlenecks"]}, ensure_ascii=False)
    guard.scan("question", question)
    user = f"Overview: {overview}\n\nQuestion: {untrusted(question, 'user question')}"
    raw, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), user, tools, ASK_SCHEMA, effort="medium", max_turns=6)
    problems = ask_problems(raw, result, log, seen)
    if problems:
        retry = engine.ask("ask-repair", system_blocks(ASK_SYSTEM), user + "\n\nLooked-up facts: " + json.dumps(seen, ensure_ascii=False, default=str)[:20000]
                           + "\n\nYour previous answer failed these automatic checks:\n" + "\n".join("- " + x for x in problems[:20]),
                           ASK_SCHEMA, effort="medium", use_cache=False)
        problems = ask_problems(retry, result, log, seen)
        raw = retry
    return raw, trace, problems
