"""Claude's part: rewrite the comms drafts (client update, internal update) and the postmortem summary in clear, calm language.

Code decides everything factual (times, severity, status, metrics). Claude gets those facts plus the timeline, with every
Slack message wrapped as untrusted data, and its drafts are checked: every number and time must appear in the facts or the
timeline; the severity it names must be the declared one; it may not call an open incident resolved. A failing draft goes
back once with the reasons; if it still fails, the template draft is used. Nothing is ever sent."""
from __future__ import annotations

import json
import re
from typing import List, Optional, Tuple

from .claude_engine import system_blocks, untrusted

_NUM = r"(?<![A-Za-z\d.])\d+(?:\.\d+)?"
S = {"type": "string"}
DRAFT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["client_update", "internal_update"],
                "properties": {"client_update": S, "internal_update": S}}
SUMMARY_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["summary"], "properties": {"summary": S}}
DRAFT_SYSTEM = """You write incident communications for a small agency's delivery team. You get the incident facts (decided by the team's
tools: severity, status, times, metrics) and the incident timeline. Write:
- client_update: a short, calm, honest email to the client contact: what is affected since when, what we know, what we are doing, when the
  next update comes. No internal jargon (no pod names, no ticket numbers), no blame, no guesses. Start with "Subject: ...". Sign off with the
  comms lead's name and the agency.
- internal_update: two to four lines for the team's Slack channel: id, severity, status, cause, latest action, next client update.
Use only times and numbers that appear in the facts or the timeline. Never change the severity or the status."""
SUMMARY_SYSTEM = """You write the summary paragraph of a blameless postmortem: what happened, who was affected, for how long, the cause and
the fix, in three or four plain sentences. No blame, no names of individuals as causes. Use only times and numbers in the facts."""


def facts_text(inc: dict, met: dict, pm: dict, drafts: dict) -> str:
    return json.dumps({"incident": {k: inc.get(k) for k in ("id", "title", "severity", "status", "declared", "resolved", "impact", "users_affected")},
                       "metrics": met, "services": pm["services"], "client": pm["client"], "next_update": drafts.get("next_update"),
                       "template_drafts": drafts}, ensure_ascii=False)


def timeline_text(ev: List[dict]) -> str:
    return "\n".join(f"{e['at'][11:16]} [{e['label']}] {e['who']}: {e['text']}" for e in ev if e["tag"] != "flagged" and e["internal"])


def problems(texts: List[str], inc: dict, known: str) -> List[str]:
    out = []
    flat = known.replace(",", "")
    nums = set(re.findall(_NUM, flat)) | {n.split(".")[0] for n in re.findall(_NUM, flat)}
    nums |= {n.lstrip("0") or "0" for n in nums}  # "2026-11-04" also grounds "November 4"
    for t in texts:
        if not isinstance(t, str) or not t.strip():
            out.append("a draft is empty")
            continue
        for clock in re.findall(r"\b\d{1,2}:\d{2}\b", t):
            if not re.search(r"(?<!\d)" + re.escape(clock) + r"(?!\d)", known):
                out.append(f"unknown time {clock}")
        for other in re.findall(r"\bINC-\d+\b", t, re.I):
            if other.upper() != inc["id"]:
                out.append("wrong incident ID")
        for n in re.findall(_NUM, re.sub(r"\b(SEV\d|INC-\d+)\b", " ", t).replace(",", "")):
            if n not in nums:
                out.append(f"the number {n} is not in the incident facts or timeline")
        for sev in set(re.findall(r"\bSEV\s?(\d)\b", t, re.I)):
            if f"SEV{sev}" != inc["severity"]:
                out.append(f"the draft says SEV{sev}, but the declared severity is {inc['severity']}")
        if inc["status"] != "Resolved" and re.search(r"\b(?:resolved|all[- ]clear|service has been restored|back to normal)\b", t, re.I):
            out.append("the draft says the incident is resolved, but it is still open")
    return out


def rewrite(engine, inc: dict, met: dict, ev: List[dict], pm: dict, drafts: dict) -> Tuple[Optional[dict], List[str]]:
    known = facts_text(inc, met, pm, drafts) + "\n" + timeline_text(ev)
    shared = "INCIDENT FACTS\n" + facts_text(inc, met, pm, drafts) + "\n\nTIMELINE (UTC)\n" + untrusted(timeline_text(ev), f"{inc['id']} channel and alerts")
    raw = engine.ask("comms drafts", system_blocks(DRAFT_SYSTEM, shared=shared), "Write the two drafts now.", DRAFT_SCHEMA, effort="medium",
                     validate=lambda r: problems([r.get("client_update", ""), r.get("internal_update", "")], inc, known), use_cache=False)
    bad = problems([raw.get("client_update", ""), raw.get("internal_update", "")], inc, known)
    return (None, bad) if bad else (raw, [])


def summarise(engine, inc: dict, met: dict, ev: List[dict], pm: dict, drafts: dict) -> Optional[str]:
    known = facts_text(inc, met, pm, drafts) + "\n" + timeline_text(ev)
    shared = "INCIDENT FACTS\n" + facts_text(inc, met, pm, drafts) + "\n\nTIMELINE (UTC)\n" + untrusted(timeline_text(ev), inc["id"])
    raw = engine.ask("postmortem summary", system_blocks(SUMMARY_SYSTEM, shared=shared), "Write the summary.", SUMMARY_SCHEMA, effort="medium",
                     validate=lambda r: problems([r.get("summary", "")], dict(inc, status="Resolved"), known))
    return None if problems([raw.get("summary", "")], dict(inc, status="Resolved"), known) else raw["summary"].strip()
