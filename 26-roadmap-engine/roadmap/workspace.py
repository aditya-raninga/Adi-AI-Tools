"""The roadmap workspace: feedback, insights, themes and features, and everything computed from them in code.

- RICE is computed here, never by Claude: reach (how many accounts ask, or their monthly value), impact (from how
  important the insights are, unless you set it), confidence (from how many accounts ask, unless you set it) and effort
  (person-weeks you set). Score = reach x impact x confidence / effort.
- Every insight quote must appear word for word in its feedback (whitespace and curly quotes are normalised).
- The rule-based extractor is the no-Claude fallback: it matches sentences to features by keywords.
- Imports (CSV/JSON) and exports (CSV, Markdown, Jira import CSV, JSON) are plain local files.
"""
from __future__ import annotations

import csv
import io
import json
import re
from typing import Dict, List, Optional, Tuple

IMPORTANCE = ["critical", "important", "nice"]
IMPACT_OF = {"critical": 3.0, "important": 2.0, "nice": 1.0}
SOURCES = ["call", "ticket", "email", "slack", "survey", "jira", "note"]
LANES = ["now", "next", "later", "shipped"]
STOP = set("""a an the and or but for with that this from have has were will into about after again their they them still what when
which would could should there here your ours our you are was its it's not can just also very more most some any all each every only
need needs want wants like make made use using used get gets per one two""".split())

# ----------------------------------------------------------------------------- text helpers


def norm(text: str) -> str:
    t = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-").replace(" ", " ")
    return re.sub(r"\s+", " ", t).strip()


def quote_in(quote: str, text: str) -> bool:
    q = norm(quote)
    return len(q) >= 4 and q in norm(text)


def words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in STOP]


def sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", norm(text))
    return [p.strip() for p in parts if len(p.strip()) >= 8]


# ----------------------------------------------------------------------------- lookups


def by_id(items: List[dict]) -> Dict[str, dict]:
    return {x["id"]: x for x in items}


def next_id(items: List[dict], prefix: str, width: int) -> str:
    nums = [int(m.group(1)) for x in items for m in [re.match(rf"{prefix}-(\d+)$", x.get("id", ""))] if m]
    return f"{prefix}-{(max(nums) + 1 if nums else 1):0{width}d}"


def account_value(ws: dict) -> Dict[str, dict]:
    return {a["name"]: a for a in ws.get("accounts", [])}


def ensure_account(ws: dict, name: str) -> None:
    if name and name not in account_value(ws):
        ws.setdefault("accounts", []).append({"name": name, "value": 0, "status": "client", "segment": ""})


# ----------------------------------------------------------------------------- scoring


def auto_confidence(n_accounts: int) -> float:
    return 0.0 if n_accounts == 0 else 0.5 if n_accounts == 1 else 0.8 if n_accounts == 2 else 1.0


def score(ws: dict) -> List[dict]:
    """Every feature with its RICE inputs and score, computed from the linked insights. Sorted by score, highest first."""
    mode = (ws.get("settings") or {}).get("reach_mode", "revenue")
    accts = account_value(ws)
    fb = by_id(ws.get("feedback", []))
    out = []
    for f in ws.get("features", []):
        ins = [i for i in ws.get("insights", []) if i.get("feature_id") == f["id"]]
        names = sorted({fb[i["feedback_id"]]["account"] for i in ins if i["feedback_id"] in fb})
        value = sum(float(accts.get(n, {}).get("value") or 0) for n in names)
        reach = round(value / 1000.0, 1) if mode == "revenue" else float(len(names))
        imp_auto = max((IMPACT_OF.get(i.get("importance"), 1.0) for i in ins), default=1.0)
        conf_auto = auto_confidence(len(names))
        impact = float(f["impact"]) if f.get("impact") not in (None, "") else imp_auto
        conf = float(f["confidence"]) if f.get("confidence") not in (None, "") else conf_auto
        effort = max(0.25, float(f.get("effort") or 1))
        rice = round(reach * impact * conf / effort, 1)
        srcs: Dict[str, int] = {}
        for i in ins:
            s = fb.get(i["feedback_id"], {}).get("source", "note")
            srcs[s] = srcs.get(s, 0) + 1
        out.append({**f, "accounts": names, "prospects": [n for n in names if accts.get(n, {}).get("status") == "prospect"],
                    "value": value, "reach": reach, "reach_mode": mode, "impact": impact, "impact_auto": impact == imp_auto and f.get("impact") in (None, ""),
                    "confidence": conf, "confidence_auto": f.get("confidence") in (None, ""), "effort": effort, "rice": rice,
                    "insight_count": len(ins), "critical": sum(1 for i in ins if i.get("importance") == "critical"), "sources": srcs})
    out.sort(key=lambda x: (-x["rice"], x["id"]))
    for n, x in enumerate(out, 1):
        x["rank"] = n
    return out


def lanes_load(ws: dict, scored: List[dict]) -> Dict[str, float]:
    load = {k: 0.0 for k in LANES}
    for f in scored:
        load[f.get("lane", "later")] = load.get(f.get("lane", "later"), 0.0) + f["effort"]
    return load


def autoplan(ws: dict, capacity: Dict[str, float]) -> List[dict]:
    """Fills Now, then Next, by RICE score within each lane's capacity (person-weeks). Shipped features stay where they are.
    Returns the moves, each with the reason, so the board can explain itself."""
    scored = [f for f in score(ws) if f.get("lane") != "shipped"]
    used = {"now": 0.0, "next": 0.0}
    moves = []
    feats = by_id(ws["features"])
    for f in scored:
        lane = "later"
        if f["rice"] > 0:
            for cand in ("now", "next"):
                cap = float(capacity.get(cand) or 0)
                if cap <= 0 or used[cand] + f["effort"] <= cap:
                    lane = cand
                    used[cand] += f["effort"]
                    break
        if feats[f["id"]].get("lane") != lane:
            reason = (f"RICE {f['rice']} ranks #{f['rank']}; fits {lane} capacity" if lane != "later"
                      else (f"RICE {f['rice']} ranks #{f['rank']}; Now and Next are full" if f["rice"] > 0 else "no feedback linked yet"))
            moves.append({"feature_id": f["id"], "title": f["title"], "from": feats[f["id"]].get("lane"), "to": lane, "reason": reason})
            feats[f["id"]]["lane"] = lane
    order = {f["id"]: n for n, f in enumerate(score(ws))}
    for f in ws["features"]:
        f["order"] = order.get(f["id"], 999)
    return moves


# ----------------------------------------------------------------------------- insights


def add_insight(ws: dict, fid: str, item: dict, by: str) -> Tuple[Optional[dict], str]:
    """Adds one insight after checking it. Returns (insight, '') or (None, reason)."""
    fb = by_id(ws["feedback"]).get(fid)
    if fb is None:
        return None, f"unknown feedback {fid}"
    quote = norm(item.get("quote", ""))
    if not quote_in(quote, fb["text"]):
        return None, "the quote is not word for word in the feedback"
    feats, themes = by_id(ws["features"]), by_id(ws["themes"])
    feature_id = item.get("feature_id") or ""
    if not feature_id and (item.get("new_feature") or "").strip():
        title = item["new_feature"].strip()[:80]
        hit = next((f for f in ws["features"] if f["title"].lower() == title.lower()), None)
        if hit is None:
            theme = item.get("theme_id") if item.get("theme_id") in themes else (ws["themes"][0]["id"] if ws["themes"] else "")
            hit = {"id": next_id(ws["features"], "FT", 2), "title": title, "theme_id": theme, "effort": 2, "lane": "later",
                   "description": "Suggested from feedback; review the scope and effort.", "impact": None, "confidence": None, "suggested": True}
            ws["features"].append(hit)
        feature_id = hit["id"]
    if feature_id and feature_id not in feats and feature_id not in by_id(ws["features"]):
        return None, f"unknown feature {feature_id}"
    theme_id = item.get("theme_id") or (by_id(ws["features"]).get(feature_id, {}).get("theme_id", ""))
    if theme_id and theme_id not in themes:
        return None, f"unknown theme {theme_id}"
    importance = item.get("importance") if item.get("importance") in IMPORTANCE else "important"
    existing = [i for i in ws["insights"] if i["feedback_id"] == fid]
    if any(norm(i["quote"]) == quote and i.get("feature_id") == feature_id for i in existing):
        return None, "already captured"
    ins = {"id": f"IN-{fid[3:]}-{len(existing) + 1}", "feedback_id": fid, "quote": quote, "need": (item.get("need") or "").strip()[:140],
           "theme_id": theme_id, "feature_id": feature_id, "importance": importance, "by": by}
    taken = {i["id"] for i in ws["insights"]}
    k = len(existing) + 1
    while ins["id"] in taken:
        k += 1
        ins["id"] = f"IN-{fid[3:]}-{k}"
    ws["insights"].append(ins)
    return ins, ""


CRITICAL_RE = re.compile(r"\b(cannot|can't|can not|must|blocker|hard requirement|switch it off|deadline|audit|urgent|cancel|churn|"
                         r"failed|unacceptable|without)\b", re.I)
NICE_RE = re.compile(r"\b(nice to have|would be good|would love|not urgent|someday|minor)\b", re.I)


def importance_of(sentence: str) -> str:
    if NICE_RE.search(sentence):
        return "nice"
    return "critical" if CRITICAL_RE.search(sentence) else "important"


def feature_words(f: dict) -> set:
    return {w.rstrip("s") for w in words(f.get("title", "") + " " + f.get("description", ""))}


def rule_extract(ws: dict, fb: dict) -> dict:
    """The no-Claude extractor. A sentence goes to the feature it matches best: each of the feature's keywords found in the
    sentence counts 2, each shared word from the feature's title and description counts 1 (rarer words count more).
    A sentence needs a keyword or two shared words."""
    feats = [f for f in ws["features"] if f.get("lane") != "shipped"]
    vocab = {f["id"]: feature_words(f) for f in feats}
    freq: Dict[str, int] = {}
    for v in vocab.values():
        for w in v:
            freq[w] = freq.get(w, 0) + 1
    out = []
    for s in sentences(fb["text"]):
        low = " " + norm(s).lower() + " "
        sw = {w.rstrip("s") for w in words(s)}
        best, best_score = None, 0.0
        for f in feats:
            kws = [k for k in (f.get("keywords") or []) if re.search(r"(?<![a-z])" + re.escape(k.lower()), low)]
            common = sw & vocab[f["id"]]
            if not kws and len(common) < 2:
                continue
            sc = 2.0 * len(kws) + sum(1.0 / freq[w] for w in common)
            if sc > best_score:
                best, best_score = f, sc
        if best is not None and not any(o["feature_id"] == best["id"] for o in out):
            out.append({"quote": s, "need": best["title"], "theme_id": best.get("theme_id", ""), "feature_id": best["id"], "new_feature": "",
                        "importance": importance_of(s)})
    return {"insights": out[:3]}


# ----------------------------------------------------------------------------- import / export

CSV_COLUMNS = ["source", "account", "person", "email", "date", "title", "text"]


def parse_import(fmt: str, text: str) -> Tuple[List[dict], List[str]]:
    rows: List[dict] = []
    errors: List[str] = []
    if fmt == "json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            return [], [f"Not valid JSON: {exc}"]
        if isinstance(data, dict):
            data = data.get("feedback") or []
        if not isinstance(data, list):
            return [], ["JSON must be a list of feedback objects (or {\"feedback\": [...]})."]
        rows = [r for r in data if isinstance(r, dict)]
    else:
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        cols = [c.strip().lower() for c in (reader.fieldnames or [])]
        if "text" not in cols:
            return [], ["The CSV needs at least a 'text' column. Use templates/feedback_template.csv."]
        try:
            for n, r in enumerate(reader, 1):
                if None in r:
                    errors.append(f"Row {n}: too many CSV columns, skipped.")
                    continue
                rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items()})
        except csv.Error as exc:
            return [], [f"Not valid CSV: {exc}"]
    out = []
    for n, r in enumerate(rows, 1):
        txt = str(r.get("text") or "").strip()
        if not txt:
            errors.append(f"Row {n}: no text, skipped.")
            continue
        src = str(r.get("source") or "note").strip().lower()
        out.append({"source": src if src in SOURCES else "note", "account": str(r.get("account") or "Unknown account").strip()[:80],
                    "person": str(r.get("person") or "").strip()[:80], "email": str(r.get("email") or "").strip()[:120],
                    "date": str(r.get("date") or "").strip()[:10], "title": (str(r.get("title") or "").strip() or txt[:60])[:140],
                    "text": txt[:8000], "ref": str(r.get("ref") or "").strip()[:200]})
    return out, errors


def add_feedback(ws: dict, items: List[dict]) -> List[dict]:
    added = []
    have = {(norm(f["text"]), f.get("account")) for f in ws["feedback"]}
    refs = {f.get("ref") for f in ws["feedback"] if f.get("ref")}
    for it in items:
        if (norm(it["text"]), it.get("account")) in have or (it.get("ref") and it["ref"] in refs):
            continue
        fb = {"id": next_id(ws["feedback"], "FB", 3), "status": "new", **it}
        ws["feedback"].append(fb)
        ensure_account(ws, fb["account"])
        added.append(fb)
        have.add((norm(fb["text"]), fb.get("account")))
        if fb.get("ref"):
            refs.add(fb["ref"])
    return added


def _csv(rows: List[List[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def export(ws: dict, kind: str) -> Tuple[str, str, str]:
    """(filename, mime type, content)."""
    scored = score(ws)
    themes = by_id(ws["themes"])
    ins_by_f: Dict[str, List[dict]] = {}
    for i in ws["insights"]:
        ins_by_f.setdefault(i.get("feature_id", ""), []).append(i)
    fb = by_id(ws["feedback"])
    if kind == "roadmap.csv":
        rows = [["Lane", "Rank", "Feature", "Theme", "RICE", "Reach", "Impact", "Confidence", "Effort (person-weeks)", "Accounts", "Insights"]]
        for lane in LANES:
            for f in [x for x in scored if x.get("lane") == lane]:
                rows.append([lane, str(f["rank"]), f["title"], themes.get(f["theme_id"], {}).get("name", ""), str(f["rice"]), str(f["reach"]),
                             str(f["impact"]), f"{f['confidence']:.0%}", str(f["effort"]), "; ".join(f["accounts"]), str(f["insight_count"])])
        return "roadmap.csv", "text/csv", _csv(rows)
    if kind == "jira.csv":
        rows = [["Summary", "Issue Type", "Priority", "Labels", "Description"]]
        for f in [x for x in scored if x.get("lane") in ("now", "next")]:
            quotes = "\n".join(f'- "{i["quote"]}" ({fb.get(i["feedback_id"], {}).get("account", "")}, {i["feedback_id"]})' for i in ins_by_f.get(f["id"], [])[:8])
            pri = "High" if f.get("lane") == "now" else "Medium"
            desc = (f"{f.get('description', '')}\n\nRICE {f['rice']} (reach {f['reach']}, impact {f['impact']}, confidence {f['confidence']:.0%}, "
                    f"effort {f['effort']} person-weeks). Accounts: {', '.join(f['accounts']) or 'none'}.\n\nWhat clients said:\n{quotes}")
            rows.append([f["title"], "Story", pri, "roadmap," + f.get("lane", ""), desc])
        return "jira-import.csv", "text/csv", _csv(rows)
    if kind == "roadmap.md":
        lines = [f"# {ws.get('product') or 'Product'} roadmap", ""]
        for lane in LANES:
            feats = [x for x in scored if x.get("lane") == lane]
            if not feats:
                continue
            lines += [f"## {lane.title()}", ""]
            for f in feats:
                lines.append(f"- **{f['title']}** (RICE {f['rice']}, {len(f['accounts'])} account(s): {', '.join(f['accounts']) or 'none'})")
                for i in ins_by_f.get(f["id"], [])[:3]:
                    lines.append(f"  - \"{i['quote']}\" ({fb.get(i['feedback_id'], {}).get('account', '')})")
            lines.append("")
        return "roadmap.md", "text/markdown", "\n".join(lines)
    if kind == "workspace.json":
        return "workspace.json", "application/json", json.dumps(ws, indent=1, ensure_ascii=False)
    raise ValueError("kind must be roadmap.csv, roadmap.md, jira.csv or workspace.json")


def search(ws: dict, query: str, limit: int = 8) -> List[dict]:
    q = {w.rstrip("s") for w in words(query)}
    if not q:
        return []
    hits = []
    ins_by_fb: Dict[str, List[dict]] = {}
    for i in ws["insights"]:
        ins_by_fb.setdefault(i["feedback_id"], []).append(i)
    feats = by_id(ws["features"])
    for f in ws["feedback"]:
        extra = " ".join(feats.get(i["feature_id"], {}).get("title", "") for i in ins_by_fb.get(f["id"], []))
        w = {x.rstrip("s") for x in words(f["text"] + " " + f["title"] + " " + f["account"] + " " + extra)}
        sc = len(q & w)
        if sc:
            hits.append((sc, f))
    hits.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [{"id": f["id"], "account": f["account"], "date": f["date"], "title": f["title"], "excerpt": f["text"][:240],
             "insights": [i["id"] for i in ins_by_fb.get(f["id"], [])]} for _, f in hits[:limit]]
