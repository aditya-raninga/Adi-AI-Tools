"""Claude in Engineering Flow: the Flow review and Ask. Every call goes through claude_engine.Engine.

1. Flow review (effort high, adaptive thinking). Claude gets the metrics code computed (DORA, cycle-time stages, waits,
   WIP, allocation, PR size) plus PR, incident and issue titles wrapped as untrusted data, and returns a headline,
   findings tied to a metric, and recommendations. Every number must match a computed figure (honest rounding only),
   every PR, deployment, incident and issue ID must exist, no dates may be invented. Failures go back once (the repair
   loop); findings that still fail are dropped; if none survive the rule-based review is shown.
2. Ask (agent loop, effort medium) over read-only look-ups: dora, cycle stages, waits, WIP, allocation, one record.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, Tool, system_blocks, untrusted
from .models import Dataset
from .verify import Facts, annotate, check_text

ID_RE = re.compile(r"\b[a-z0-9][a-z0-9._-]*[#@]\d+\b|\bINC-[a-z0-9-]+-\d+\b|\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")
METRICS = ["deploy_frequency", "lead_time", "change_failure_rate", "time_to_restore", "coding", "pickup", "review", "deploy",
           "waits", "flow_efficiency", "wip", "allocation", ""]

REVIEW_SYSTEM = """You are an engineering-delivery analyst writing a short flow review for a project director who is not an engineer.

You get metrics that code has already computed for one time window: the four DORA metrics with their bands, pull-request
cycle time split into coding, pickup (waiting for a first review), review and deploy, how long Jira work waits in each
status and the flow efficiency, work in progress per person, how finished work splits across Feature, Bug, Tech debt and
KTLO, and review time by PR size. You also get some PR, incident and issue titles, which are third-party text.

Write:
- headline: one sentence, the most important thing about how this team ships.
- findings: 3 to 5, most important first. Each names the metric it is about (one of the allowed values), explains what
  is happening and why it matters in plain words, and lists up to 3 record IDs from the data as evidence.
- recommendations: 2 to 4 concrete changes a lead could make this sprint.

Rules: use only numbers present in the metrics (rounding is fine). Never compute new figures, never invent records,
dates or causes. Do not judge individuals; talk about the system of work."""

ASK_SYSTEM = """You answer questions about a software delivery team's flow using metrics code has already computed.
Use the tools to look up what you need. Answer in 2 to 5 plain sentences for a non-engineer. Use only numbers returned
by the tools or in the overview (rounding is fine). Put up to 4 record IDs you relied on in "evidence". If the data
cannot answer, say so. Do not judge individuals."""

REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["headline", "findings", "recommendations"],
    "properties": {
        "headline": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "required": ["title", "detail", "metric", "severity", "evidence"],
                                                 "properties": {"title": {"type": "string"}, "detail": {"type": "string"},
                                                                "metric": {"type": "string", "enum": METRICS},
                                                                "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                                                                "evidence": {"type": "array", "items": {"type": "string"}}}}},
        "recommendations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["action", "why"],
                                                        "properties": {"action": {"type": "string"}, "why": {"type": "string"}}}},
    },
}
ASK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "evidence"],
              "properties": {"answer": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}


def compact(r: dict) -> dict:
    """What Claude sees: every computed metric plus per-repo deploy health, without the long record tables."""
    repos: Dict[str, dict] = {}
    for x in r.get("deploys", []):
        e = repos.setdefault(x["repo"], {"repo": x["repo"], "team": x["team"], "deploys": 0, "failed_or_incident": 0})
        e["deploys"] += 1
        e["failed_or_incident"] += not x["ok"]
    lag: Dict[str, list] = {}
    for p in r.get("prs", []):
        if p["deploy_h"] is not None:
            lag.setdefault(p["id"].split("#")[0], []).append(p["deploy_h"])
    for repo, e in repos.items():
        hs = sorted(lag.get(repo, []))
        e["median_merge_to_deploy_hours"] = round((hs[len(hs) // 2] + hs[(len(hs) - 1) // 2]) / 2, 1) if hs else None
    slow = sorted([p for p in r.get("prs", []) if p["pickup_h"] is not None], key=lambda p: -p["pickup_h"])[:8]
    return {"window": r["window"], "dora": r["dora"], "cycle_hours": r["cycle"], "pr_size": r["pr_size"], "waits": r["waits"],
            "wip": {k: r["wip"][k] for k in ("items", "limit", "people", "over_limit", "open_prs")},
            "ageing_wip": [{k: w[k] for k in ("key", "team", "status", "age_days")} for w in r["wip"]["ageing"][:8]],
            "allocation_percent": r["allocation"], "deploys_by_repo": sorted(repos.values(), key=lambda e: e["repo"]),
            "incidents": [{k: i[k] for k in ("id", "team", "severity", "restore_hours")} for i in r.get("incidents", [])][:20],
            "slowest_pickup_prs": [{k: p[k] for k in ("id", "team", "size", "pickup_h", "review_h")} for p in slow],
            "weekly": r["weekly"]}


def titles_text(r: dict, ds: Dataset, guard: Optional[GuardLog] = None) -> str:
    texts = ds.texts()
    ids = [p["id"] for p in compact(r)["slowest_pickup_prs"]] + [i["id"] for i in r.get("incidents", [])][:10] + [w["key"] for w in r["wip"]["ageing"][:6]]
    lines = []
    for i in dict.fromkeys(ids):
        if i in texts:
            if guard is not None:
                guard.scan(i, texts[i])
            lines.append(f"{i}: {texts[i]}")
    return untrusted("\n".join(lines), "pull request, incident and issue titles")


def scan_all(ds: Dataset, guard: GuardLog) -> None:
    for i, t in ds.texts().items():
        guard.scan(i, t)


def _problems(where: str, text: str, facts: Facts, ids: set) -> List[str]:
    return check_text(where, text or "", facts, ID_RE, ids)


def explain_problems(raw: dict, r: dict, ds: Dataset) -> List[str]:
    facts, ids = Facts(compact(r)), ds.ids()
    if not isinstance(raw, dict) or not isinstance(raw.get("findings"), list):
        return ["the answer is missing its findings"]
    p = _problems("headline", raw.get("headline", ""), facts, ids)
    for n, f in enumerate(raw["findings"], start=1):
        if f.get("metric", "") not in METRICS:
            p.append(f'finding {n}: metric "{f.get("metric")}" is not one of {", ".join(m for m in METRICS if m)}')
        for e in f.get("evidence", []):
            if e not in ids:
                p.append(f"finding {n}: evidence {e} does not exist")
        p += _problems(f"finding {n}", f.get("title", "") + " " + f.get("detail", ""), facts, ids)
    for n, rec in enumerate(raw.get("recommendations", []), start=1):
        p += _problems(f"recommendation {n}", rec.get("action", "") + " " + rec.get("why", ""), facts, ids)
    return p


def keep_valid(raw: dict, r: dict, ds: Dataset) -> dict:
    facts, ids = Facts(compact(r)), ds.ids()
    fs = [f for f in raw.get("findings", []) if f.get("metric", "") in METRICS and all(e in ids for e in f.get("evidence", []))
          and not _problems("x", f.get("title", "") + " " + f.get("detail", ""), facts, ids)]
    recs = [x for x in raw.get("recommendations", []) if not _problems("x", x.get("action", "") + " " + x.get("why", ""), facts, ids)]
    head = raw.get("headline", "") if not _problems("x", raw.get("headline", ""), facts, ids) else ""
    return {"headline": head, "findings": fs, "recommendations": recs}


def ask_problems(raw: dict, r: dict, ds: Dataset, extra: Optional[list] = None) -> List[str]:
    facts, ids = Facts(compact(r), extra or []), ds.ids()
    p = _problems("answer", raw.get("answer", ""), facts, ids)
    p += [f"evidence {e} does not exist" for e in raw.get("evidence", []) if e not in ids]
    return p


def decorate(answer: dict, r: dict, extra: Optional[list] = None) -> dict:
    facts = Facts(compact(r), extra or [])
    out = json.loads(json.dumps(answer))
    nums: list = []
    if "headline" in out:
        out["headline_spans"] = annotate(out.get("headline", ""), facts, ID_RE)
        nums += out["headline_spans"]
        for f in out.get("findings", []):
            f["detail_spans"] = annotate(f.get("detail", ""), facts, ID_RE)
            nums += f["detail_spans"]
        for x in out.get("recommendations", []):
            x["why_spans"] = annotate(x.get("why", ""), facts, ID_RE)
            nums += x["why_spans"]
    if "answer" in out:
        out["answer_spans"] = annotate(out.get("answer", ""), facts, ID_RE)
        nums += out["answer_spans"]
    nums = [s for s in nums if s.get("num")]
    out["numbers_checked"], out["numbers_verified"] = len(nums), sum(1 for s in nums if s["ok"])
    return out


def rule_review(r: dict) -> dict:
    dora, cyc, waits, wip = r["dora"], r["cycle"]["overall"], r["waits"], r["wip"]
    stages = {k: cyc.get(k) for k in ("coding", "pickup", "review", "deploy") if cyc.get(k) is not None}
    findings = []
    if stages:
        top = max(stages, key=lambda k: stages[k])
        findings.append({"title": f"The {top} stage is the longest part of PR cycle time", "metric": top, "severity": "high",
                         "detail": f"Median {top} time is {stages[top]} hours of a {cyc['total']} hour PR cycle.", "evidence": []})
    cfr = dora["change_failure_rate"]
    if cfr["deploys"]:
        findings.append({"title": f"Change failure rate is {cfr['band']}", "metric": "change_failure_rate", "severity": "high" if cfr["band"] in ("Medium", "Low") else "low",
                         "detail": f"{cfr['failed']} of {cfr['deploys']} deployments failed or led to an incident ({cfr['rate']}%).", "evidence": []})
    if waits["statuses"]:
        w = next((s for s in waits["statuses"] if s["kind"] == "waiting"), None)
        if w:
            findings.append({"title": f"Work waits longest in {w['status']}", "metric": "waits", "severity": "medium",
                             "detail": f"{w['status']} holds {w['share']}% of issue time (median {w['median_days']} days); flow efficiency is {waits['flow_efficiency']}%.",
                             "evidence": []})
    if wip["over_limit"]:
        findings.append({"title": "Some people are over the WIP limit", "metric": "wip", "severity": "medium",
                         "detail": f"{len(wip['over_limit'])} people carry more than {wip['limit']} items in progress.", "evidence": []})
    return {"headline": f"Lead time is a median {dora['lead_time']['median_days']} days ({dora['lead_time']['band']}) with {dora['deploy_frequency']['per_week']} deployments a week.",
            "findings": findings[:5], "recommendations": []}


def search_answer(q: str, r: dict) -> dict:
    ql = q.lower()
    dora = r["dora"]
    bits = []
    if any(w in ql for w in ("lead", "slow", "long", "fast")):
        bits.append(f"Median lead time is {dora['lead_time']['median_days']} days ({dora['lead_time']['band']}).")
    if any(w in ql for w in ("deploy", "release", "ship")):
        bits.append(f"{dora['deploy_frequency']['per_week']} deployments a week ({dora['deploy_frequency']['band']}).")
    if any(w in ql for w in ("fail", "incident", "break", "outage")):
        bits.append(f"Change failure rate {dora['change_failure_rate']['rate']}%; median time to restore {dora['time_to_restore']['median_hours']} hours.")
    if any(w in ql for w in ("review", "pickup", "pr")):
        c = r["cycle"]["overall"]
        bits.append(f"PR stages (median hours): coding {c['coding']}, pickup {c['pickup']}, review {c['review']}, deploy {c['deploy']}.")
    for t in r["allocation"]["by_team"]:
        if t["team"].lower().split()[-1] in ql:
            bits.append(f"{t['team']}: {t['Feature']}% features, {t['Bug']}% bugs, {t['Tech debt']}% tech debt, {t['KTLO']}% KTLO.")
    if not bits:
        bits.append(f"Lead time {dora['lead_time']['median_days']} days, {dora['deploy_frequency']['per_week']} deployments a week, "
                    f"change failure rate {dora['change_failure_rate']['rate']}%, flow efficiency {r['waits']['flow_efficiency']}%.")
    return {"answer": " ".join(bits), "evidence": [], "mode": "search"}


def run_review(engine: Engine, r: dict, ds: Dataset, guard: GuardLog) -> Tuple[dict, bool]:
    shared = "COMPUTED METRICS (JSON):\n" + json.dumps(compact(r), ensure_ascii=False) + "\n\nRECORD TITLES:\n" + titles_text(r, ds, guard)
    raw = engine.ask("review", system_blocks(REVIEW_SYSTEM, shared), "Write the flow review.", REVIEW_SCHEMA, effort="high",
                     validate=lambda x: explain_problems(x, r, ds))
    clean = keep_valid(raw, r, ds)
    return clean, bool(clean["findings"])


def make_tools(r: dict, ds: Dataset, guard: GuardLog, seen: list) -> List[Tool]:
    texts = ds.texts()

    def note(x):
        seen.append(x)
        return x

    def by_team(section: str, team: str):
        rows = r[section]["by_team"]
        if team:
            hit = [x for x in rows if x["team"].lower() == team.lower()]
            if not hit:
                raise ValueError(f"No team '{team}'. Teams: {', '.join(x['team'] for x in rows)}")
            return note(hit[0])
        return note(r[section]["overall"])

    def record(record_id: str) -> dict:
        row = next((p for p in r["prs"] if p["id"] == record_id), None) or next((i for i in r["incidents"] if i["id"] == record_id), None) \
            or next((w for w in r["wip"]["ageing"] if w["key"] == record_id), None)
        if row is None:
            raise ValueError(f"No record {record_id} in this window")
        row = dict(row)
        if record_id in texts:
            guard.scan(record_id, texts[record_id])
            row["title"] = untrusted(texts[record_id], record_id)
        return note(row)

    return [
        Tool("get_dora", "The four DORA metrics with bands for the window.", {}, lambda: note(r["dora"])),
        Tool("get_cycle_stages", "Median PR hours in coding, pickup, review and deploy, for one team or overall (team '').",
             {"team": {"type": "string"}}, lambda team: by_team("cycle", team)),
        Tool("get_waits", "Jira time per status (active vs waiting) and flow efficiency.", {}, lambda: note(r["waits"])),
        Tool("get_wip", "Work in progress per person, WIP limit and the oldest items.", {}, lambda: note(compact(r)["wip"] | {"ageing": compact(r)["ageing_wip"]})),
        Tool("get_allocation", "Share of finished work by category for one team or overall (team '').", {"team": {"type": "string"}},
             lambda team: by_team("allocation", team)),
        Tool("get_record", "One PR, incident or in-progress issue by ID. Titles are third-party text.", {"record_id": {"type": "string"}}, record),
    ]


def run_ask(engine: Engine, q: str, r: dict, ds: Dataset, guard: GuardLog) -> Tuple[dict, List[dict], List[str]]:
    seen: list = []
    tools = make_tools(r, ds, guard, seen)
    guard.scan("question", q)
    overview = json.dumps({"window": r["window"], "teams": r["teams"], "dora": r["dora"]}, ensure_ascii=False)
    user = f"Overview: {overview}\n\nQuestion: {untrusted(q, 'user question')}"
    raw, trace = engine.agent("ask", system_blocks(ASK_SYSTEM), user, tools, ASK_SCHEMA, effort="medium", max_turns=6)
    problems = ask_problems(raw, r, ds, seen)
    if problems:
        raw = engine.ask("ask-repair", system_blocks(ASK_SYSTEM), user + "\n\nLooked-up facts: " + json.dumps(seen, ensure_ascii=False, default=str)[:20000]
                         + "\n\nYour previous answer failed these automatic checks:\n" + "\n".join("- " + x for x in problems[:20]),
                         ASK_SCHEMA, effort="medium", use_cache=False)
        problems = ask_problems(raw, r, ds, seen)
    return raw, trace, problems
