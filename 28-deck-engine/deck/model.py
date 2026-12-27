"""Deck sources and everything computed in code: metric changes and verdicts, the overall status, runway, the notes parser,
the plain (no-AI) deck content, the slide list, imports and exports.

A source is one deck's facts: its type (steerco, qbr or board), metrics (this period, last period, plan, which direction is
good), note items (wins, misses, risks, asks/decisions, each with an id like N3) and an optional milestone timeline.
Claude only writes words around these facts; every number on a metric slide comes from here.
"""
from __future__ import annotations

import csv
import io
import math
import re
from typing import Dict, List, Optional, Tuple

TYPES = {"steerco": "Steering committee", "qbr": "Quarterly business review", "board": "Board update"}
SECTIONS = ["wins", "misses", "risks", "asks"]
THEMES = ["midnight", "paper", "ember"]

HEADINGS = [
    ("wins", r"wins?|highlights?|good news|what went well|progress|achievements?|successes|done"),
    ("misses", r"misses|missed|lowlights?|bad news|what didn'?t go well|setbacks?|challenges|problems|issues"),
    ("risks", r"risks?|concerns?|worries|watch ?(list|outs?)|threats?"),
    ("asks", r"asks?|decisions?( needed)?|help (wanted|needed)|how you can help|requests?"),
]
VAGUE_ASK = r"\b(any (help|thoughts|ideas|advice|intros?)|anything (you|that)|whatever|general (help|advice)|help (is |would be )?(welcome|appreciated)|keep (us|me) in mind|welcome)\b"


# ----------------------------------------------------------------------------- metrics


def fmt(unit: str, v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    if unit == "$":
        return f"${v:,.0f}"
    if unit == "%":
        return f"{v:g}%"
    return f"{v:,.1f}".rstrip("0").rstrip(".") if isinstance(v, float) and v != int(v) else f"{v:,.0f}"


def metric_id(m: dict) -> str:
    return "M:" + m["name"]


def assess(m: dict) -> dict:
    """Change, direction and verdict for one metric. Verdict: better, worse, below plan, on plan or flat."""
    now, before, plan = m.get("now"), m.get("before"), m.get("plan")
    up_good = (m.get("better") or "up") == "up"
    change = None if now is None or before is None else now - before
    pct = None if change is None or not before else round(change / abs(before) * 100, 1)
    moved_well = change is not None and ((change > 0) == up_good) and change != 0
    moved_badly = change is not None and ((change < 0) == up_good) and change != 0
    plan_miss = plan is not None and now is not None and ((now < plan) if up_good else (now > plan))
    if plan_miss:
        verdict = "below plan" if up_good else "over plan"
    elif moved_badly:
        verdict = "worse"
    elif moved_well:
        verdict = "better"
    else:
        verdict = "on plan" if plan is not None else "flat"
    word = "rose" if (change or 0) > 0 else "fell" if (change or 0) < 0 else "held"
    text = f"{m['name']} {word} from {fmt(m.get('unit', ''), before)} to {fmt(m.get('unit', ''), now)}" if before is not None else \
        f"{m['name']}: {fmt(m.get('unit', ''), now)}"
    if plan is not None:
        text += f" (plan {fmt(m.get('unit', ''), plan)})"
    return {**m, "id": metric_id(m), "change": change, "pct": pct, "verdict": verdict, "miss": verdict in ("worse", "below plan", "over plan"),
            "win": verdict == "better", "text": text, "now_f": fmt(m.get("unit", ""), now), "before_f": fmt(m.get("unit", ""), before),
            "plan_f": fmt(m.get("unit", ""), plan) if plan is not None else ""}


def metrics(src: dict) -> List[dict]:
    out = [assess(m) for m in src.get("metrics", [])]
    hist = src.get("cash_history") or []
    if len(hist) >= 5:
        burns = [hist[i - 1] - hist[i] for i in range(len(hist) - 3, len(hist))]
        prev = [hist[i - 1] - hist[i] for i in range(len(hist) - 4, len(hist) - 1)]
        avg, pavg = sum(burns) / 3, sum(prev) / 3
        if avg > 0 and pavg > 0:
            out.append(assess({"name": "Runway (months)", "unit": "", "now": round(hist[-1] / avg, 1), "before": round(hist[-2] / pavg, 1),
                               "plan": None, "better": "up", "derived": f"cash divided by the average monthly net burn of the last three months"}))
    return out


def all_misses(src: dict) -> List[dict]:
    """Every miss the deck must show: the notes' misses and every metric that got worse or missed plan."""
    out = [{"id": i["id"], "text": i["text"]} for i in src["items"] if i["section"] == "misses"]
    out += [{"id": m["id"], "text": m["text"]} for m in metrics(src) if m["miss"]]
    return out


def status(src: dict) -> Tuple[str, str]:
    misses = len(all_misses(src))
    unowned = sum(1 for i in src["items"] if i["section"] == "risks" and not i.get("owner"))
    if misses >= 4 or (misses >= 2 and unowned):
        return "red", f"{misses} misses" + (f" and {unowned} risk(s) without an owner" if unowned else "")
    if misses or unowned:
        return "amber", f"{misses} miss(es)" + (f", {unowned} risk(s) without an owner" if unowned else "")
    return "green", "no misses this period"


def names(src: dict) -> List[str]:
    out = [n.strip() for n in src.get("team") or [] if n.strip()]
    out += [i["owner"] for i in src["items"] if i.get("owner")]
    return out


# ----------------------------------------------------------------------------- parsing your notes and numbers


def _section_of(line: str) -> Optional[str]:
    t = re.sub(r"^[#*\s]+|[:*\s]+$", "", line.strip()).lower()
    if not t or len(t) > 40:
        return None
    return next((k for k, rx in HEADINGS if re.fullmatch(rf"(?:{rx})(?:\s*\(.*\))?", t)), None)


def parse_notes(text: str) -> List[dict]:
    """Rough notes with headings (wins, misses, risks, asks) and bullets -> items N1, N2... Risks keep 'owner: X' and
    'mitigation: Y'; asks get 'by <date>' and are marked vague when they cannot be acted on."""
    items, cur = [], ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        sec = _section_of(line)
        if sec:
            cur = sec
            continue
        m = re.match(r"^\s*(?:[-*•+]|\d+[.)])\s+(.*)$", raw)
        body = m.group(1).strip() if m else (line if cur and len(line.split()) >= 3 else "")
        if not cur or not body:
            continue
        it = {"id": f"N{len(items) + 1}", "section": cur, "text": body, "owner": "", "mitigation": "", "by_when": "", "who": "", "vague": False}
        if cur == "risks":
            mm = re.search(r"\b(?:mitigation|plan|doing)\s*[:=-]\s*(.+)$", body, re.I)
            if mm:
                it["mitigation"], body = mm.group(1).strip(" .;"), body[:mm.start()].strip(" .;,-")
            mo = re.search(r"\bowner\s*[:=-]\s*([A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*)?)", body)
            if mo:
                it["owner"], body = mo.group(1).strip(), (body[:mo.start()] + body[mo.end():]).strip(" .;,-")
            it["text"] = body
        if cur == "asks":
            it["vague"] = bool(re.search(VAGUE_ASK, body, re.I)) or len(body.split()) < 4
            mb = re.search(r"\b(?:by|before)\s+((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+\d{1,2}|end of \w+|next \w+)", body, re.I)
            it["by_when"] = mb.group(1) if mb else ""
        items.append(it)
    return items


def _num(v: str) -> Optional[float]:
    v = (v or "").replace(",", "").replace("$", "").replace("%", "").strip()
    if not v:
        return None
    try:
        number = float(v)
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def parse_metrics(text: str) -> Tuple[List[dict], List[str]]:
    reader = csv.DictReader(io.StringIO((text or "").lstrip("﻿")))
    cols = [c.strip().lower() for c in (reader.fieldnames or [])]
    if not {"name", "now"} <= set(cols):
        return [], ["The metrics CSV needs at least the columns name and now. Use templates/metrics_template.csv."]
    out, errors, names = [], [], set()
    for n, r in enumerate(reader, 1):
        if None in r:
            errors.append(f"Row {n}: too many columns. Quote numbers containing commas.")
            continue
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        now = _num(r.get("now", ""))
        if not r.get("name") or now is None:
            errors.append(f"Row {n}: needs a name and a number in 'now'.")
            continue
        name = r["name"][:60]
        if name.casefold() in names:
            errors.append(f"Row {n}: duplicate metric name {name}.")
            continue
        if any(r.get(k) and _num(r[k]) is None for k in ("before", "plan")):
            errors.append(f"Row {n}: before and plan must be finite numbers or blank.")
            continue
        names.add(name.casefold())
        out.append({"name": r["name"][:60], "unit": r.get("unit", "") if r.get("unit", "") in ("$", "%") else "", "now": now,
                    "before": _num(r.get("before", "")), "plan": _num(r.get("plan", "")),
                    "better": "down" if r.get("better", "up").lower() == "down" else "up"})
    return out, errors


# ----------------------------------------------------------------------------- plain content (no AI) and slides


def plain_content(src: dict) -> dict:
    ms = metrics(src)
    rag, why = status(src)
    by = lambda s: [i for i in src["items"] if i["section"] == s]
    wins = [{"text": i["text"], "source": i["id"]} for i in by("wins")] + [{"text": m["text"], "source": m["id"]} for m in ms if m["win"]][:3]
    misses = [{"text": m["text"], "source": m["id"]} for m in all_misses(src)]
    risks = [{"risk": i["text"], "owner": i.get("owner") or "to be agreed", "mitigation": i.get("mitigation") or "to be agreed", "source": i["id"]}
             for i in by("risks")]
    asks = [{"ask": i["text"], "who": i.get("who") or "", "by_when": i.get("by_when") or "", "source": i["id"]} for i in by("asks") if not i.get("vague")]
    return {"headline": f"Overall {rag}: {why}.",
            "summary_points": [w["text"] for w in wins[:1]] + [m["text"] for m in misses[:2]] + [a["ask"] for a in asks[:1]] or ["Review the source notes before presenting."],
            "wins": wins, "misses": misses, "risks": risks, "asks": asks, "closing": "Questions and decisions."}


def slides(src: dict, content: dict) -> List[dict]:
    """The deck as a list of slides. Numbers on the metric and timeline slides come straight from the source."""
    ms = metrics(src)
    rag, why = status(src)
    out = [{"key": "title", "kind": "title", "title": src["title"], "subtitle": f"{TYPES[src['type']]} · {src['period']}",
            "meta": " · ".join(x for x in (src.get("client"), src.get("presenter")) if x)},
           {"key": "summary", "kind": "summary", "title": "Where we are", "headline": content["headline"], "rag": rag, "rag_why": why,
            "points": content.get("summary_points") or []}]
    if ms:
        out.append({"key": "metrics", "kind": "metrics", "title": "The numbers", "metrics": ms,
                    "notes": "; ".join(m["text"] + f" ({m['verdict']})" for m in ms)})
    out.append({"key": "wins", "kind": "list", "title": "What went well", "tone": "good", "section": "wins",
                "items": [{"text": w["text"], "source": w["source"]} for w in content["wins"]]})
    out.append({"key": "misses", "kind": "list", "title": "What did not go to plan", "tone": "bad", "section": "misses",
                "items": [{"text": m["text"], "source": m["source"]} for m in content["misses"]]})
    if content["risks"]:
        out.append({"key": "risks", "kind": "risks", "title": "Risks and what we are doing about them", "section": "risks", "items": content["risks"]})
    if src.get("timeline"):
        out.append({"key": "timeline", "kind": "timeline", "title": "Milestones", "items": src["timeline"]})
    if content["asks"]:
        out.append({"key": "asks", "kind": "asks", "title": "Decisions and asks" if src["type"] == "steerco" else "What we need from you",
                    "section": "asks", "items": content["asks"]})
    out.append({"key": "close", "kind": "close", "title": content.get("closing") or "Questions", "meta": src.get("presenter", "")})
    order = src.get("order") or []
    if order:
        rank = {k: n for n, k in enumerate(order)}
        out.sort(key=lambda s: rank.get(s["key"], 99))
    hidden = set(src.get("hidden") or [])
    for s in out:
        s["hidden"] = s["key"] in hidden
    return out


def export_md(src: dict, content: dict) -> str:
    lines = [f"# {src['title']}", "", f"{TYPES[src['type']]} · {src['period']}" + (f" · {src['client']}" if src.get("client") else ""), "",
             f"**{content['headline']}**", ""]
    ms = metrics(src)
    if ms:
        lines += ["## The numbers", "", "| Metric | Now | Before | Plan | Verdict |", "|---|---|---|---|---|"]
        lines += [f"| {m['name']} | {m['now_f']} | {m['before_f']} | {m['plan_f'] or '-'} | {m['verdict']} |" for m in ms]
        lines.append("")
    for key, title in (("wins", "What went well"), ("misses", "What did not go to plan")):
        lines += [f"## {title}", ""] + [f"- {x['text']}" for x in content[key]] + [""]
    if content["risks"]:
        lines += ["## Risks", ""] + [f"- {r['risk']} (owner: {r['owner']}; mitigation: {r['mitigation']})" for r in content["risks"]] + [""]
    if content["asks"]:
        lines += ["## Asks", ""] + [f"- {a['ask']}" + (f" ({a['who']}" + (f", by {a['by_when']})" if a['by_when'] else ")") if a['who'] else "")
                                    for a in content["asks"]] + [""]
    return "\n".join(lines)
