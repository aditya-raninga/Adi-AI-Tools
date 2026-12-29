#!/usr/bin/env python3
"""Builds the demo data for Autopilot PM.

    python3 scripts/build_demo_data.py            rebuild the saved briefs in demo_data/recorded/ (deterministic)
    python3 scripts/build_demo_data.py --record   first re-record the three cadences against the sibling tools found next to
                                                  this one (each runs from a temporary copy in demo mode), then rebuild

A recorded run is the full event log of a real cadence run plus each step's result, so the demo replays exactly what the
agent did, with no dependency on the siblings being installed. The saved brief is written from those results by code in
Claude's place, and must pass the same checks as a live Claude brief (every bullet cites steps, every number is in them).
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

from autopilot import agent  # noqa: E402
from autopilot.config import CADENCES, Settings  # noqa: E402

OUT = TOOL / "demo_data" / "recorded"
LEADS = {"monday": "This week's plan", "midweek": "Risks this week", "friday": "This week in review"}


def scrub(obj, tokens):
    text = json.dumps(obj, ensure_ascii=False)
    for t in tokens:
        text = text.replace(t, "")
    return json.loads(text)


def record(cadence: str) -> dict:
    run = agent.Run(f"recorded-{cadence}", cadence, "live")
    agent.execute(run, Settings(), True, TOOL.name)
    snap = run.snapshot()
    rec = {"cadence": cadence, "title": CADENCES[cadence]["title"], "recorded_at": snap["started"], "events": snap["events"],
           "results": {sid: {k: r[k] for k in ("sibling", "name", "tool", "data", "summary", "highlights")} for sid, r in run.results.items()},
           "gaps": (snap["brief"] or {}).get("gaps", [])}
    return scrub(rec, [str(Path.home()), tempfile.gettempdir(), "/private"])


def clean(t: str) -> str:
    if len(t) > 260:
        cut = t[:260].rfind(". ")
        t = t[:cut + 1] if cut > 80 else t[:t[:250].rfind(" ")] + "…"
    t = re.sub(r"\s*\([^)]*\b\d+ [a-z ]+\)$", "", t.strip())  # drop trailing "(3 findings)" style counts
    return t if t.endswith("…") else t.rstrip(".") + "."


def saved_brief(rec: dict) -> dict:
    results = rec["results"]
    groups = {}
    for sid, r in results.items():
        groups.setdefault(r["sibling"], []).append(sid)
    bullets = []
    for sib, sids in groups.items():
        r0 = dict(results[sids[0]], name=agent.pretty(results[sids[0]]["sibling"]))
        texts = []
        for sid in sids:
            r = results[sid]
            head = agent._head(r["data"]) if isinstance(r["data"], dict) else ""
            for t in ([head] if head else r["highlights"][:1]):
                if t and t not in texts and len(t.split()) >= 6 and len(texts) < 2:
                    texts.append(t)
        if not texts:
            continue
        refs = " ".join(f"[{x}]" for x in sids)
        b = {"text": f"{r0['name']}: " + " ".join(clean(t) for t in texts[:2]) + f" {refs}", "steps": sids}
        if not agent.synth_problems({"headline": "x", "bullets": [b]}, results):
            bullets.append(b)
    first = next((b["text"].split(": ", 1)[1].split(" [")[0] for b in bullets), "")
    headline = f"{LEADS[rec['cadence']]}: {first}" if first else CADENCES[rec["cadence"]]["title"]
    brief = {"headline": re.sub(r"\s*\[S\d+\].*$", "", headline), "bullets": bullets[:8]}
    if agent.synth_problems(brief, results):
        brief["headline"] = f"{CADENCES[rec['cadence']]['title']}: {len(results)} tool calls answered."
    problems = agent.synth_problems(brief, results)
    if problems:
        raise SystemExit(f"{rec['cadence']}: saved brief fails the checks: {problems}")
    return dict(brief, by="saved", gaps=rec.get("gaps", []),
                results={sid: {k: r[k] for k in ("sibling", "name", "tool", "summary", "highlights")} for sid, r in results.items()})


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for cadence in CADENCES:
        path = OUT / f"{cadence}.json"
        if "--record" in sys.argv[1:] or not path.is_file():
            rec = record(cadence)
            print(f"  recorded {cadence}: {sum(1 for e in rec['events'] if e['type'] == 'result')} step(s)")
        else:
            rec = json.loads(path.read_text(encoding="utf-8"))
        rec["brief"] = saved_brief(rec)
        for e in rec["events"]:
            if e["type"] == "synth":
                e["by"], e["summary"] = "saved", "Wrote the brief (saved demo answer: every bullet cites its steps and every number was checked)."
        path.write_bytes((json.dumps(rec, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print("Demo data written to demo_data/recorded/")


if __name__ == "__main__":
    main()
