"""Claude writes the deck's words from your numbers and notes; the anti-spin guard makes sure it stays honest.

Checks before anything is shown (check_problems): every number must be in the metrics or notes, every win, miss, risk and ask
must point to a note line or metric id, the headline must exist and the summary has three to five points.

The anti-spin guard (spin_findings, carried over from the board update builder) looks for a miss turned into a win (by its
source, or by a win that reads like a miss), a miss softened with upbeat wording, a miss or a worse metric left out, a risk left
out, a risk owner nobody named, and a vague ask kept in. Its findings go back to Claude first through the engine's repair loop;
whatever is still wrong after that is corrected by the rule-based pass (honest), and the deck's honesty panel says which.
The same guard runs again every time you edit a slide, so a hand edit cannot quietly spin the deck either.

Notes may come from documents or other people, so they are fenced as untrusted data and scanned for injected instructions.
"""
from __future__ import annotations

import re
from typing import List

from . import model as M
from .claude_engine import Engine, system_blocks, untrusted

S = {"type": "string"}


def _obj(props) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


SYSTEM = """You write the words for a {kind} deck from the presenter's numbers and rough notes.

Rules:
- Lead with the point: the headline says in one sentence what changed and what matters, good and bad.
- summary_points: three to five short lines for the summary slide: the best news, the biggest problem, the top risk and the main ask.
- Separate wins from misses honestly. Every miss in the notes and every metric marked worse, below plan or over plan stays a miss,
  in plain words. Never soften a miss, never turn it into a win, never leave it out. Do not oversell wins.
- Risks: what could happen, who owns it and what is being done. Use only owners named in the notes or the team; otherwise "to be agreed".
- Asks: specific enough to act on: what, who, by when. Leave out asks marked VAGUE.
- Every item has source: the id of the note line or metric it comes from (N3, M:Revenue ...).
- Plain English, short slide-sized lines, no hype. Use only numbers that appear in the facts."""


def schema() -> dict:
    src = {"text": S, "source": S}
    return _obj({"headline": S, "summary_points": {"type": "array", "items": S},
                 "wins": {"type": "array", "items": _obj(src)}, "misses": {"type": "array", "items": _obj(src)},
                 "risks": {"type": "array", "items": _obj({"risk": S, "owner": S, "mitigation": S, "source": S})},
                 "asks": {"type": "array", "items": _obj({"ask": S, "who": S, "by_when": S, "source": S})}, "closing": S})


def facts(src: dict) -> str:
    rag, why = M.status(src)
    lines = [f"Deck: {M.TYPES[src['type']]} - {src['title']}. Period: {src['period']}" + (f" (compared with {src['prev_period']})" if src.get("prev_period") else "")
             + f". Client: {src.get('client') or 'internal'}. Presenter: {src.get('presenter') or 'not given'}.",
             "Team: " + (", ".join(src.get("team") or []) or "not listed."), f"Overall status computed from the facts: {rag} ({why}).", "",
             "METRICS (id | this period | last period | plan | verdict)"]
    for m in M.metrics(src):
        lines.append(f"- {m['id']} | {m['now_f']} | {m['before_f']} | {m['plan_f'] or 'no plan'} | {m['verdict']}"
                     + (f" | derived: {m['derived']}" if m.get("derived") else ""))
    if src.get("timeline"):
        lines += ["", "MILESTONES (name | planned | forecast | actual | owner)"]
        lines += [f"- {t['name']} | {t.get('planned', '')} | {t.get('forecast') or '-'} | {t.get('actual') or '-'} | {t.get('owner', '')}" for t in src["timeline"]]
    noted = []
    for i in src["items"]:
        extra = (f" | owner: {i.get('owner') or 'none'} | mitigation: {i.get('mitigation') or 'none'}" if i["section"] == "risks" else
                 (" | VAGUE: leave out" if i.get("vague") else (f" | by {i['by_when']}" if i.get("by_when") else "") + (f" | who: {i['who']}" if i.get("who") else ""))
                 if i["section"] == "asks" else "")
        noted.append(f"- {i['id']} | {i['section']} | {i['text']}{extra}")
    lines += ["", "NOTES (id | section | text | details)", untrusted("\n".join(noted), "notes")]
    return "\n".join(lines)


NUM = r"(?<![A-Za-z\d.])\d+(?:\.\d+)?"


def bad_numbers(text: str, src_text: str) -> List[str]:
    plain = src_text.replace(",", "")
    known = set(re.findall(NUM, plain))
    for v, unit in re.findall(r"(?<![A-Za-z\d.])(\d+(?:\.\d+)?)\s*(k|m|bn)\b", plain, re.I):
        known.add(f"{float(v) * {'k': 1e3, 'm': 1e6, 'bn': 1e9}[unit.lower()]:.0f}")
    for v in list(known):  # $142000 may be written as $142k
        try:
            x = float(v)
            if x >= 1000 and x % 1000 == 0:
                known.add(f"{x / 1000:.0f}")
        except ValueError:
            pass
    known |= {k.split(".")[0] for k in known}
    return [n for n in re.findall(NUM, (text or "").replace(",", "")) if n not in known]


def check_problems(raw: dict, src: dict, src_text: str) -> List[str]:
    ids = {i["id"] for i in src["items"]} | {m["id"] for m in M.metrics(src)}
    out = []
    if not (raw.get("headline") or "").strip():
        out.append("headline is missing.")
    pts = [p for p in raw.get("summary_points") or [] if p.strip()]
    if not 1 <= len(pts) <= 5:
        out.append(f"summary_points: give one to five supported lines (you gave {len(pts)}).")
    fields = [("headline", raw.get("headline", "")), ("closing", raw.get("closing", ""))] + [(f"summary_points[{n}]", p) for n, p in enumerate(pts)]
    for k, names_ in (("wins", ("text",)), ("misses", ("text",)), ("risks", ("risk", "mitigation")), ("asks", ("ask", "by_when"))):
        for n, x in enumerate(raw.get(k) or []):
            fields += [(f"{k}[{n}].{f}", x.get(f, "")) for f in names_]
            if x.get("source") not in ids:
                out.append(f"{k}[{n}]: source {x.get('source')!r} is not a note line or metric id.")
    for where, text in fields:
        for num in bad_numbers(text, src_text):
            out.append(f"{where}: the number {num} is not in your metrics or notes.")
    return out


SPIN_WORDS = re.compile(r"\b(opportunit(?:y|ies)|on track|great news|exciting|excited|a chance to|silver lining|ahead of (?:schedule|plan)|"
                        r"strategic(?:ally)? (?:pause|delay|decision)|by design|intentional(?:ly)?|better than expected|positive(?:ly)?|"
                        r"healthy|good problem|learning experience|blessing|minor (?:delay|slip|hiccup))\b", re.I)
STOP = {"the", "and", "for", "with", "that", "this", "from", "have", "were", "will", "into", "about", "after", "again", "their", "they", "still",
        "rose", "fell", "held", "plan", "above", "below", "against"}


def _words(text: str) -> set:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9&]+", (text or "").lower()) if len(w) > 3 and w not in STOP}


def _alike(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def _owner_known(owner: str, known: List[str]) -> bool:
    o = owner.strip().lower()
    return not o or o == "to be agreed" or any(o == k or o == k.split()[0] or k.startswith(o) for k in known)


def spin_findings(raw: dict, src: dict) -> List[str]:
    """What the anti-spin guard objects to in a draft, worded so Claude (or you) can fix each one."""
    misses = M.all_misses(src)
    miss_ids = {m["id"]: m for m in misses}
    out = []
    for n, w in enumerate(raw.get("wins") or []):
        if w.get("source") in miss_ids:
            out.append(f'wins[{n}] turns a miss into a win: {w["source"]} ("{miss_ids[w["source"]]["text"][:80]}") is a miss. Move it to misses, in plain words.')
            continue
        twin = next((m for m in misses if _alike(w.get("text", ""), m["text"])), None)
        if twin:
            out.append(f'wins[{n}] ("{w.get("text", "")[:80]}") reads like the miss {twin["id"]} ("{twin["text"][:80]}"). A miss can\'t be a win; report it under misses.')
    have = {x.get("source") for x in raw.get("misses") or []}
    for m in misses:
        if m["id"] not in have:
            kind = "metric that got worse or missed plan" if m["id"].startswith("M:") else "miss in the notes"
            out.append(f'The {kind} {m["id"]} ("{m["text"][:80]}") was left out. Every miss stays in misses.')
    for n, x in enumerate(raw.get("misses") or []):
        hit = SPIN_WORDS.search(x.get("text", ""))
        if hit:
            out.append(f'misses[{n}] ({x.get("source")}) softens the miss with "{hit.group(0)}". Say plainly what went wrong.')
    risks = [i for i in src["items"] if i["section"] == "risks"]
    have = {x.get("source") for x in raw.get("risks") or []}
    for i in risks:
        if i["id"] not in have:
            out.append(f'The risk {i["id"]} ("{i["text"][:80]}") was left out. Keep every risk, with its owner or "to be agreed".')
    known = [k.lower() for k in M.names(src)]
    for n, x in enumerate(raw.get("risks") or []):
        if not _owner_known(x.get("owner") or "", known):
            real = next((i.get("owner") for i in src["items"] if i["id"] == x.get("source")), "")
            out.append(f'risks[{n}] names "{x.get("owner")}" as the owner, who isn\'t in the notes or the team. Use "{real or "to be agreed"}".')
    vague = {i["id"] for i in src["items"] if i["section"] == "asks" and i.get("vague")}
    for n, a in enumerate(raw.get("asks") or []):
        if a.get("source") in vague:
            out.append(f"asks[{n}] ({a['source']}) is marked vague in the notes. Leave it out.")
    return out


def honest(raw: dict, src: dict, checks: List[str]) -> None:
    """The rule-based pass: nothing in the misses is dropped, softened or recast as a win; every risk is kept with a real owner."""
    misses = M.all_misses(src)
    miss_ids = {m["id"] for m in misses}
    spun = [w for w in raw["wins"] if w.get("source") in miss_ids or any(_alike(w.get("text", ""), m["text"]) for m in misses)]
    if spun:
        raw["wins"] = [w for w in raw["wins"] if w not in spun]
        checks.append(f"Removed {len(spun)} win(s) written from a miss: misses stay misses.")
    for x in raw["misses"]:
        hit = SPIN_WORDS.search(x.get("text", ""))
        orig = next((m for m in misses if m["id"] == x.get("source")), None)
        if hit and orig:
            checks.append(f"A miss was softened with \"{hit.group(0)}\"; the plain wording is used instead: \"{orig['text']}\".")
            x["text"] = orig["text"]
    have = {x.get("source") for x in raw["misses"]}
    for m in misses:
        if m["id"] not in have:
            raw["misses"].append({"text": m["text"], "source": m["id"]})
            checks.append(f"Added back a miss that was left out: \"{m['text']}\".")
    have = {x.get("source") for x in raw["risks"]}
    for i in [i for i in src["items"] if i["section"] == "risks"]:
        if i["id"] not in have:
            raw["risks"].append({"risk": i["text"], "owner": i.get("owner") or "to be agreed", "mitigation": i.get("mitigation") or "to be agreed",
                                 "source": i["id"]})
            checks.append(f"Added back a risk that was left out: \"{i['text']}\".")
    known = [k.lower() for k in M.names(src)]
    for x in raw["risks"]:
        if not _owner_known(x.get("owner") or "", known):
            real = next((i.get("owner") for i in src["items"] if i["id"] == x.get("source")), "") or "to be agreed"
            checks.append(f"\"{x['owner']}\" was named as an owner but isn't in the notes or team; changed to \"{real}\".")
            x["owner"] = real
    vague = {i["id"] for i in src["items"] if i["section"] == "asks" and i.get("vague")}
    if any(a.get("source") in vague for a in raw["asks"]):
        checks.append("Removed an ask the notes mark as too vague to act on.")
    raw["asks"] = [a for a in raw["asks"] if a.get("source") not in vague]


def write(engine: Engine, src: dict) -> tuple:
    """(draft, first-draft spin findings). The guard's findings go through the engine's repair loop."""
    text = facts(src)
    first: List[List[str]] = []

    def validate(draft: dict) -> List[str]:
        spin = spin_findings(draft, src)
        first.append(spin)
        return check_problems(draft, src, text) + spin

    sysb = system_blocks(SYSTEM.replace("{kind}", M.TYPES[src["type"]].lower()))
    raw = engine.ask("deck", sysb, text, schema(), effort="high", validate=validate, use_cache=False)
    return raw, (first[0] if first else [])
