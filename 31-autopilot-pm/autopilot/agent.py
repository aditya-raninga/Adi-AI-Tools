"""The autopilot: discovers sibling tools, plans a cadence, calls them over MCP, chains results, and writes the brief.

Call policy (for the rule planner and for Claude alike; trusts sibling metadata):
- Only tools that are read-only, or `run_*` tools treated as local refreshes (and not marked destructive), are called.
  Anything else that writes (make_report, set_action_state...) is refused. Names and annotations do not sandbox arbitrary code.
  A refresh may update local sibling workspace state, including automations.
- Every argument must match the tool's input schema; unknown tools and siblings are refused.
- Sibling results are third-party text: they are scanned for prompt injection and wrapped as untrusted data before Claude sees them.
- In demo mode each sibling runs from a temporary copy of its folder, so a demo run never touches the siblings' own files.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .claude_engine import Engine, GuardLog, scan_injection, system_blocks, untrusted
from .config import CADENCES, Settings
from .mcp_client import MCPClient, MCPError

CLIENT_KEYS = ("client", "account", "client_name", "account_name", "customer")
PERSON_KEYS = ("person", "owner", "assignee")
TEXT_KEYS = ("headline", "summary", "tldr", "answer", "title", "text", "name", "why", "detail", "message", "description")
NUM_RE = re.compile(r"(?<![A-Za-z\d.\-])\d+(?:[.,]\d+)?(?![\d])")
STEP_RE = re.compile(r"\[(S\d+)\]")


# ----------------------------------------------------------------------------- discovery


@dataclass
class Sibling:
    folder: str  # "01-sentinel"
    path: Path  # .../01-sentinel/mcp_server.py
    number: int
    name: str  # "Sentinel"
    tools: List[dict] = field(default_factory=list)
    status: str = "found"  # found | connected | failed | skipped
    detail: str = ""


def pretty(folder: str) -> str:
    words = {"ai": "AI", "pmo": "PMO", "xray": "X-ray", "pm": "PM", "os": "OS"}
    return " ".join(words.get(w, w.capitalize()) for w in folder[3:].split("-"))


def discover(s: Settings, self_folder: str) -> List[Sibling]:
    out = []
    for p in sorted(Path(s.siblings_dir).glob("[0-9][0-9]-*/mcp_server.py")):
        folder = p.parent.name
        if folder == self_folder or (s.include and folder not in s.include) or folder in s.exclude:
            continue
        out.append(Sibling(folder, p, int(folder[:2]), pretty(folder)))
    return out


def allowed(tool: dict) -> Tuple[bool, str]:
    ann = tool.get("annotations") or {}
    if ann.get("destructiveHint") is True:
        return False, "marked destructive"
    if ann.get("readOnlyHint") is True:
        return True, "read-only"
    if str(tool.get("name", "")).startswith("run_"):
        return True, "refreshes the tool's own analysis only"
    return False, "writes something and is not a run_ refresh"


# ----------------------------------------------------------------------------- arguments


def fill_args(tool: dict, cadence: str, demo: bool) -> Optional[dict]:
    """Arguments for a tool from its schema, with $top_client / $top_person placeholders resolved at run time.
    None when a required argument cannot be filled."""
    sch = tool.get("inputSchema") or {}
    props = sch.get("properties") or {}
    req = set(sch.get("required") or [])
    name = str(tool.get("name", "")).lower()
    cad = CADENCES[cadence]
    args: Dict[str, Any] = {}
    for key, spec in props.items():
        k = key.lower()
        typ = spec.get("type")
        val: Any = None
        if typ == "boolean" and "demo" in k:
            val = demo
        elif "enum" in spec and spec["enum"]:
            opts = [str(x) for x in spec["enum"]]
            val = next((o for o in opts if any(w in o.lower() for w in cad["keywords"])), opts[0]) if key in req else None
        elif k in ("account", "client", "client_name", "account_name") or (k in ("name", "project") and "person" not in name):
            val = "$top_client" if key in req else ("$opt_client" if k in ("account", "client") else None)
        elif k in ("name", "person") and "person" in name:
            val = "$top_person"
        elif k in ("question",):
            val = cad["question"]
        elif k in ("query",) and key in req:
            val = cad["keywords"][0]
        elif typ == "integer" and key in req:
            val = 14 if "day" in k else 4
        if val is None:
            if key in req:
                return None
            continue
        args[key] = val
    return args


def resolve(args: dict, ents: Dict[str, Counter]) -> Tuple[Optional[dict], str]:
    out = {}
    for k, v in args.items():
        if v in ("$top_client", "$top_person", "$opt_client"):
            kind = "person" if v == "$top_person" else "client"
            if not ents[kind]:
                if v == "$opt_client":
                    continue  # optional filter: leave it out until a client is known
                return None, f"no {kind} known yet to fill '{k}'"
            out[k] = ents[kind].most_common(1)[0][0]
        else:
            out[k] = v
    return out, ""


def validate_args(tool: dict, args: dict) -> List[str]:
    sch = tool.get("inputSchema") or {}
    props = sch.get("properties") or {}
    problems = [f"missing required argument '{r}'" for r in sch.get("required") or [] if r not in args]
    tmap = {"string": str, "boolean": bool, "integer": int, "number": (int, float), "array": list, "object": dict}
    for k, v in args.items():
        if k not in props:
            if sch.get("additionalProperties") is False or props:
                problems.append(f"unknown argument '{k}'")
            continue
        t = props[k].get("type")
        if isinstance(v, str) and v in ("$top_client", "$top_person", "$opt_client"):
            continue
        if t in tmap and not isinstance(v, tmap[t]) or (t == "integer" and isinstance(v, bool)):
            problems.append(f"argument '{k}' must be {t}")
        if "enum" in props[k] and v not in props[k]["enum"]:
            problems.append(f"argument '{k}' must be one of {props[k]['enum']}")
    return problems


# ----------------------------------------------------------------------------- reading results


def walk_entities(obj: Any, ents: Dict[str, Counter], parent: Optional[dict] = None) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if isinstance(v, str) and 2 < len(v) < 60:
                if kl in CLIENT_KEYS:
                    ents["client"][v] += 1
                elif kl in PERSON_KEYS or (kl == "name" and any(x in obj for x in ("role", "load_index", "band", "capacity"))):
                    ents["person"][v] += 1
            walk_entities(v, ents, obj)
    elif isinstance(obj, list):
        for x in obj[:50]:
            walk_entities(x, ents, parent)


def _text_of(d: dict) -> str:
    for k in TEXT_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            extra = next((f" ({d[c]})" for c in CLIENT_KEYS if isinstance(d.get(c), str) and d[c] not in v), "")
            return (v.strip() + extra)[:200]
    return ""


SKIP_KEYS = {"injection_flags", "claude_usage", "warnings", "ai", "ai_mode", "demo", "as_of", "today", "latest_json", "generated_at", "mode",
             "notes", "tool", "window", "one_on_one_agenda", "recognition_draft"}
HEAD_KEYS = ("headline", "summary", "tldr", "answer", "message", "verdict", "support_note")


def _head(d: dict) -> str:
    for k in HEAD_KEYS:
        if isinstance(d.get(k), str) and d[k].strip():
            return d[k].strip()
    for k, v in d.items():
        if k not in SKIP_KEYS and isinstance(v, dict):
            for kk in HEAD_KEYS:
                if isinstance(v.get(kk), str) and v[kk].strip():
                    return v[kk].strip()
    return ""


def _kv(d: dict, limit: int = 4) -> List[str]:
    out = []
    for k, v in d.items():
        if k in SKIP_KEYS:
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(f"{k.replace('_', ' ')} {v}")
        elif isinstance(v, dict):
            out += [f"{kk.replace('_', ' ')} {vv}" for kk, vv in v.items() if isinstance(vv, (int, float, str)) and not isinstance(vv, bool)
                    and len(str(vv)) < 40 and kk not in SKIP_KEYS][:limit]
        if len(out) >= limit:
            break
    return out[:limit]


def summarise(data: Any, text: str) -> Tuple[str, List[str]]:
    """One line and up to four highlights from any tool result, without knowing its shape."""
    if isinstance(data, dict):
        head = _head(data)
        lists = [(k, v) for k, v in data.items() if k not in SKIP_KEYS and isinstance(v, list) and v and isinstance(v[0], dict)]
        highlights: List[str] = []
        for k, v in lists[:2]:
            for item in v[:3]:
                t = _text_of(item)
                if t and t not in highlights:
                    highlights.append(t)
        counts = ", ".join(f"{len(v)} {k.replace('_', ' ')}" for k, v in lists[:3])
        if not head:
            head = counts or "; ".join(_kv(data)) or "Answered"
            if not highlights:
                highlights = _kv(data)[1:4] if not counts else []
        elif counts:
            head = f"{head} ({counts})"
        return head[:240], highlights[:4]
    if isinstance(data, list):
        hl = [t for t in (_text_of(x) for x in data[:4] if isinstance(x, dict)) if t]
        return f"{len(data)} item(s)", hl
    t = (text or "").strip().splitlines()
    return (t[0][:240] if t else "No content"), [x[:200] for x in t[1:4] if x.strip()]


# ----------------------------------------------------------------------------- planning


def rule_plan(cadence: str, sibs: List[Sibling], demo: bool, max_siblings: int) -> List[dict]:
    """Deterministic plan: the siblings whose tools best match the cadence, each refreshed then queried."""
    words = CADENCES[cadence]["keywords"]

    def score(t: dict) -> int:
        hay = (t.get("name", "") + " " + t.get("description", "")).lower().replace("_", " ")
        return sum(1 for w in words if w in hay)

    ranked = []
    for sb in sibs:
        if sb.status != "connected":
            continue
        tools = [t for t in sb.tools if allowed(t)[0]]
        total = sum(score(t) for t in tools)
        if total:
            ranked.append((total, sb, tools))
    ranked.sort(key=lambda x: (-x[0], x[1].number))
    chosen = ranked[:max_siblings]
    # siblings that need a client name go after those that can supply one
    chosen.sort(key=lambda x: (any("$top_" in json.dumps(fill_args(t, cadence, demo) or {}) for t in x[2] if t["name"].startswith("run_")), -x[0], x[1].number))
    steps = []
    for total, sb, tools in chosen:
        run = next((t for t in tools if t["name"].startswith("run_")), None)
        queries = sorted([t for t in tools if not t["name"].startswith("run_") and fill_args(t, cadence, demo) is not None],
                         key=lambda t: (-score(t), "$top_" in json.dumps(fill_args(t, cadence, demo)), t["name"]))
        if run is not None:
            args = fill_args(run, cadence, demo)
            if args is not None:
                steps.append({"sibling": sb.folder, "tool": run["name"], "arguments": args,
                              "reasoning": f"{sb.name} matches the {CADENCES[cadence]['title'].lower()} on {total} keyword(s); refresh it first so its answers are current."})
        if queries and score(queries[0]):
            q = queries[0]
            if "$top_" in json.dumps(fill_args(q, cadence, demo)) and run is None:
                feeders = [t for t in queries if "$top_" not in json.dumps(fill_args(t, cadence, demo))]
                feeder = next((t for t in feeders if t["name"].startswith(("get_", "list_"))), feeders[0] if feeders else None)
                if feeder is not None:
                    steps.append({"sibling": sb.folder, "tool": feeder["name"], "arguments": fill_args(feeder, cadence, demo),
                                  "reasoning": f"{q['name']} needs a name, so first ask {sb.name} {feeder['name']} for the current picture."})
            hits = [w for w in words if w in (q["name"] + " " + q.get("description", "")).lower().replace("_", " ")]
            steps.append({"sibling": sb.folder, "tool": q["name"], "arguments": fill_args(q, cadence, demo),
                          "reasoning": f"{q['name']} is {sb.name}'s closest tool for this cadence (mentions {', '.join(hits[:3])})."})
    return steps


PLAN_INSTRUCTIONS = """You are an autonomous project-management agent running a weekly cadence for an agency owner.
You have a catalogue of sibling tools (each an MCP server) and their tools. Plan up to 12 tool calls that best serve the cadence goal.
Rules:
- Use only siblings and tools in the catalogue, and only tools marked allowed.
- `arguments` is a JSON object (as a string) that matches the tool's input schema. You may use "$top_client" or "$top_person"
  for a client or person name that an earlier step will reveal.
- Prefer refreshing a sibling (its run_ tool) before querying it. Order calls so earlier results can inform later ones.
- `reasoning` is one sentence the owner will read in the run log: why this call, now."""

PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"steps": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                         "properties": {"sibling": {"type": "string"}, "tool": {"type": "string"},
                                                                        "arguments": {"type": "string"}, "reasoning": {"type": "string"}},
                                                         "required": ["sibling", "tool", "arguments", "reasoning"]}}},
    "required": ["steps"],
}


def catalogue(sibs: List[Sibling]) -> List[dict]:
    return [{"sibling": sb.folder, "name": sb.name,
             "tools": [{"name": t["name"], "description": (t.get("description") or "")[:300], "allowed": allowed(t)[0],
                        "input_schema": t.get("inputSchema") or {}} for t in sb.tools]}
            for sb in sibs if sb.status == "connected"]


def plan_problems(raw: dict, sibs: List[Sibling]) -> List[str]:
    by = {sb.folder: sb for sb in sibs if sb.status == "connected"}
    problems = []
    steps = raw.get("steps") or []
    if not steps:
        problems.append("the plan has no steps")
    if len(steps) > 12:
        problems.append("the plan has more than 12 steps")
    for i, st in enumerate(steps):
        sb = by.get(st.get("sibling", ""))
        if sb is None:
            problems.append(f"step {i + 1}: sibling '{st.get('sibling')}' is not available")
            continue
        tool = next((t for t in sb.tools if t["name"] == st.get("tool")), None)
        if tool is None:
            problems.append(f"step {i + 1}: {sb.folder} has no tool '{st.get('tool')}'")
            continue
        ok, why = allowed(tool)
        if not ok:
            problems.append(f"step {i + 1}: {st['tool']} is not allowed ({why})")
        try:
            args = json.loads(st.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            problems.append(f"step {i + 1}: arguments are not a JSON object")
            continue
        problems += [f"step {i + 1}: {p}" for p in validate_args(tool, args)]
    return problems


def claude_plan(engine: Engine, cadence: str, sibs: List[Sibling]) -> List[dict]:
    cad = CADENCES[cadence]
    user = (f"Cadence: {cad['title']}. Goal: {cad['goal']}\n\nCATALOGUE (tool descriptions come from sibling tools):\n"
            + untrusted(json.dumps(catalogue(sibs), ensure_ascii=False), "tool catalogue"))
    raw = engine.ask("plan", system_blocks(PLAN_INSTRUCTIONS), user, PLAN_SCHEMA, effort="medium", validate=lambda r: plan_problems(r, sibs))
    if plan_problems(raw, sibs):
        raise ValueError("Claude's plan failed the checks twice")
    return [{"sibling": st["sibling"], "tool": st["tool"], "arguments": json.loads(st["arguments"] or "{}"), "reasoning": st["reasoning"]}
            for st in raw["steps"]]


# ----------------------------------------------------------------------------- synthesis


SYNTH_INSTRUCTIONS = """You write the agency owner's weekly brief from the results of tool calls made by an autonomous PM agent.
Write a one-sentence headline and 4-8 bullets. Each bullet cites the step ids it rests on, like [S3], both in the text and in `steps`.
Use only facts in the step results; every number must appear in a cited step's result. Be direct: what matters, and what to do.
Mention gaps (tools that failed or were missing) only if they matter."""

SYNTH_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"headline": {"type": "string"},
                   "bullets": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                           "properties": {"text": {"type": "string"}, "steps": {"type": "array", "items": {"type": "string"}}},
                                                           "required": ["text", "steps"]}}},
    "required": ["headline", "bullets"],
}


def _norm(n: str) -> str:
    n = n.replace(",", "")
    try:
        f = float(n)
        return str(int(f)) if f == int(f) else f"{f:g}"
    except ValueError:
        return n


def nums_of(obj: Any) -> set:
    t = json.dumps(obj, ensure_ascii=False)
    out = {_norm(x) for x in NUM_RE.findall(t)}
    for f in re.findall(r"\d+\.\d+", t):  # shares such as 0.38 may be written as 38%
        v = float(f)
        if 0 < v < 1:
            out.add(str(int(round(v * 100))))
    return out


def synth_problems(raw: dict, results: Dict[str, dict]) -> List[str]:
    problems = []
    if not (raw.get("headline") or "").strip():
        problems.append("headline is empty")
    if not raw.get("bullets"):
        problems.append("brief has no bullets")
    head_nums = set()
    for r in results.values():
        head_nums |= nums_of(r.get("data"))
    for n in NUM_RE.findall(STEP_RE.sub("", raw.get("headline") or "")):
        if _norm(n) not in head_nums:
            problems.append(f'headline: the number "{n}" is not in any step result')
    for i, b in enumerate(raw.get("bullets") or []):
        steps = b.get("steps") or []
        if not steps:
            problems.append(f"bullet {i + 1}: cites no step")
        for sid in steps:
            if sid not in STEP_RE.findall(b.get("text") or ""):
                problems.append(f"bullet {i + 1}: step {sid} has no visible citation")
        nums = set()
        for sid in steps:
            r = results.get(sid)
            if r is None:
                problems.append(f"bullet {i + 1}: step {sid} does not exist or failed")
            else:
                nums |= nums_of(r.get("data"))
        for sid in STEP_RE.findall(b.get("text") or ""):
            if sid not in steps:
                problems.append(f"bullet {i + 1}: [{sid}] is in the text but not in steps")
        for n in NUM_RE.findall(STEP_RE.sub("", b.get("text") or "")):
            if _norm(n) not in nums:
                problems.append(f'bullet {i + 1}: the number "{n}" is not in the cited steps')
    return problems


def claude_synth(engine: Engine, cadence: str, results: Dict[str, dict], gaps: List[str]) -> dict:
    body = "\n\n".join(f"[{sid}] {r['sibling']}.{r['tool']}\n{json.dumps(r.get('data'), ensure_ascii=False)[:3500]}" for sid, r in results.items())
    user = (f"Cadence: {CADENCES[cadence]['title']}. Goal: {CADENCES[cadence]['goal']}\nGaps: {'; '.join(gaps) or 'none'}\n\n"
            f"STEP RESULTS:\n{untrusted(body, 'sibling tool results')}")
    raw = engine.ask("brief", system_blocks(SYNTH_INSTRUCTIONS), user, SYNTH_SCHEMA, effort="medium", validate=lambda r: synth_problems(r, results))
    if synth_problems(raw, results):
        raise ValueError("Claude's brief failed the checks twice")
    return raw


def rule_brief(cadence: str, results: Dict[str, dict], gaps: List[str]) -> dict:
    bullets = []
    for sid, r in results.items():
        if r["tool"].startswith("run_") and any(x["sibling"] == r["sibling"] and not x["tool"].startswith("run_") for x in results.values()):
            text = r["summary"]
        else:
            text = r["summary"] + ("; " + "; ".join(r["highlights"][:2]) if r["highlights"] else "")
        bullets.append({"text": f"{r['name']}: {text} [{sid}]", "steps": [sid]})
    ok = len(results)
    return {"headline": f"{CADENCES[cadence]['title']}: {ok} tool call(s) answered" + (f"; {len(gaps)} gap(s) noted." if gaps else "."),
            "bullets": bullets[:12]}


# ----------------------------------------------------------------------------- the run


class Run:
    """One cadence run. Events are appended as they happen; the web page polls them."""

    def __init__(self, run_id: str, cadence: str, mode: str):
        self.id, self.cadence, self.mode = run_id, cadence, mode
        self.events: List[dict] = []
        self.status = "running"
        self.brief: Optional[dict] = None
        self.started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._t0 = time.monotonic()
        self.lock = threading.Lock()
        self.guard = GuardLog()
        self.usage: dict = {}
        self.results: Dict[str, dict] = {}

    def emit(self, type_: str, _t: Optional[float] = None, **kw) -> dict:
        with self.lock:
            ev = {"n": len(self.events), "t": round(time.monotonic() - self._t0, 2) if _t is None else _t, "type": type_, **kw}
            self.events.append(ev)
            return ev

    def since(self, n: int) -> List[dict]:
        with self.lock:
            return self.events[n:]

    def snapshot(self) -> dict:
        return {"id": self.id, "cadence": self.cadence, "title": CADENCES.get(self.cadence, {}).get("title", self.cadence), "mode": self.mode,
                "status": self.status, "started": self.started, "events": self.events, "brief": self.brief,
                "injection_flags": [{"where": w, "phrase": p} for w, p in self.guard.injection_flags], "claude_usage": self.usage}


def _sandbox(src: Path, root: Path) -> Path:
    dst = root / src.name
    if not dst.exists():
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("output", "my_data", "__pycache__", ".env", "settings.ini", "*token*.json",
                                                              "google_credentials.json", ".git", "*.mp4", "*.mov"))
    return dst


def execute(run: Run, s: Settings, demo: bool, self_folder: str, engine: Optional[Engine] = None,
            planner: str = "rules", on_done: Optional[Callable[[Run], None]] = None) -> None:
    """Runs one cadence live against whatever siblings exist. Never raises; every failure becomes an event."""
    cad = CADENCES[run.cadence]
    clients: Dict[str, MCPClient] = {}
    tmp = Path(tempfile.mkdtemp(prefix="autopilot-sandbox-")) if demo else None
    try:
        run.emit("start", title=cad["title"], goal=cad["goal"], reasoning=f"Running the {cad['title'].lower()}: {cad['goal']}")
        sibs = discover(s, self_folder)
        run.emit("discover", count=len(sibs), siblings=[sb.folder for sb in sibs],
                 summary=f"Found {len(sibs)} sibling tool(s) with an MCP server" + ("" if sibs else ": nothing to call, so the brief will say so."))
        for sb in sibs:
            t0 = time.monotonic()
            try:
                folder = _sandbox(sb.path.parent, tmp) if tmp else sb.path.parent
                c = MCPClient(folder / "mcp_server.py", ["--demo"] if demo else [], timeout=s.call_timeout).start()
                clients[sb.folder] = c
                info = c.initialize()
                sb.tools = c.list_tools()
                sb.status = "connected"
                n_ok = sum(1 for t in sb.tools if allowed(t)[0])
                run.emit("connect", server=sb.folder, ok=True, ms=int((time.monotonic() - t0) * 1000),
                         summary=f"{(info.get('serverInfo') or {}).get('name', sb.folder)}: {len(sb.tools)} tool(s), {n_ok} allowed",
                         tools=[{"name": t["name"], "allowed": allowed(t)[0]} for t in sb.tools])
            except (MCPError, OSError) as exc:
                sb.status, sb.detail = "failed", str(exc)[:200]
                run.emit("connect", server=sb.folder, ok=False, ms=int((time.monotonic() - t0) * 1000), summary=f"Could not connect: {sb.detail}",
                         reasoning="Carrying on without it; the brief will list it as a gap.")
        plan: List[dict] = []
        if planner == "claude" and engine is not None:
            try:
                plan = claude_plan(engine, run.cadence, sibs)
                run.emit("plan", by="claude", steps=len(plan), summary=f"Claude planned {len(plan)} call(s); every one passed the safety and schema checks.")
            except Exception as exc:
                run.emit("plan", by="rules", summary=f"Claude's plan was not usable ({type(exc).__name__}); using the rule planner instead.")
        if not plan:
            plan = rule_plan(run.cadence, sibs, demo, s.max_siblings)
            run.emit("plan", by="rules", steps=len(plan), summary=f"Planned {len(plan)} call(s) across {len({p['sibling'] for p in plan})} sibling(s) by matching the cadence to each tool's description.")
        ents: Dict[str, Counter] = {"client": Counter(), "person": Counter()}
        results: Dict[str, dict] = {}
        gaps = [f"{sb.folder} could not be reached ({sb.detail[:80]})" for sb in sibs if sb.status == "failed"]
        covered = {p["sibling"] for p in plan}
        for i, step in enumerate(plan, 1):
            sid = f"S{i}"
            sb = next(x for x in sibs if x.folder == step["sibling"])
            tool = next((t for t in sb.tools if t["name"] == step["tool"]), {})
            ok_policy, why = allowed(tool)
            if not ok_policy:
                run.emit("skip", step=sid, server=sb.folder, tool=step["tool"], summary=f"Refused: {why}.")
                continue
            args, missing = resolve(step["arguments"], ents)
            if args is None and not step.get("_deferred"):
                plan.append(dict(step, _deferred=True))
                run.emit("skip", step=sid, server=sb.folder, tool=step["tool"], summary=f"Deferred: {missing}; will retry after the other calls.")
                continue
            if args is None:
                run.emit("skip", step=sid, server=sb.folder, tool=step["tool"], summary=f"Skipped: {missing}.")
                gaps.append(f"{sb.folder}.{step['tool']} skipped ({missing})")
                continue
            chained = [k for k, v in step["arguments"].items() if isinstance(v, str) and v.startswith("$") and k in args]
            run.emit("call", step=sid, server=sb.folder, tool=step["tool"], input=args, reasoning=step["reasoning"]
                     + (f" Uses {', '.join(f'{k}={args[k]}' for k in chained)} from earlier results." if chained else ""))
            t0 = time.monotonic()
            try:
                res = clients[sb.folder].call(step["tool"], args, timeout=s.call_timeout)
            except MCPError as exc:
                run.emit("result", step=sid, server=sb.folder, tool=step["tool"], ok=False, ms=int((time.monotonic() - t0) * 1000),
                         summary=f"Failed: {str(exc)[:200]}", reasoning="Moving on; this gap goes in the brief.")
                gaps.append(f"{sb.folder}.{step['tool']} failed")
                continue
            ms = int((time.monotonic() - t0) * 1000)
            if not res["ok"]:
                run.emit("result", step=sid, server=sb.folder, tool=step["tool"], ok=False, ms=ms, summary=f"The tool returned an error: {res['text'][:200]}")
                gaps.append(f"{sb.folder}.{step['tool']} returned an error")
                continue
            flags = run.guard.scan(f"{sb.folder}.{step['tool']}", json.dumps(res["data"], ensure_ascii=False) if res["data"] is not None else res["text"])
            summary, highlights = summarise(res["data"], res["text"])
            walk_entities(res["data"], ents)
            results[sid] = {"sibling": sb.folder, "name": sb.name, "tool": step["tool"], "data": res["data"] if res["data"] is not None else res["text"][:4000],
                            "summary": summary, "highlights": highlights}
            run.emit("result", step=sid, server=sb.folder, tool=step["tool"], ok=True, ms=ms, summary=summary, highlights=highlights,
                     flags=flags, entities={k: [x for x, _ in v.most_common(3)] for k, v in ents.items() if v},
                     data_preview=json.dumps(res["data"], ensure_ascii=False)[:1500] if res["data"] is not None else res["text"][:1500])
        for sb in sibs:
            if sb.status == "connected" and sb.folder not in covered:
                pass  # connected but not relevant to this cadence: not a gap
        brief = None
        if engine is not None and results:
            try:
                brief = dict(claude_synth(engine, run.cadence, results, gaps), by="claude")
                run.emit("synth", by="claude", summary="Claude wrote the brief; every bullet cites steps and every number was checked against them.")
            except Exception as exc:
                run.emit("synth", by="rules", summary=f"Claude's brief was not usable ({type(exc).__name__}); writing it from the results directly.")
        if brief is None:
            brief = dict(rule_brief(run.cadence, results, gaps), by="rules")
            if engine is None:
                run.emit("synth", by="rules", summary="Wrote the brief from the step results (Claude is off).")
        brief["gaps"] = gaps
        brief["results"] = {sid: {k: r[k] for k in ("sibling", "name", "tool", "summary", "highlights")} for sid, r in results.items()}
        run.brief = brief
        run.results = results
        run.usage = engine.telemetry.summary() if engine is not None else {}
        run.emit("end", ok=True, summary=f"Done: {len(results)} call(s) answered, {len(gaps)} gap(s).", calls=len(results), gaps=len(gaps))
        run.status = "done"
    except Exception as exc:  # the run log shows it; the app keeps going
        run.emit("end", ok=False, summary=f"The run stopped: {type(exc).__name__}: {exc}"[:300])
        run.status = "failed"
    finally:
        for c in clients.values():
            try:
                c.close()
            except Exception:
                pass
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
        if on_done:
            on_done(run)


def replay(run: Run, recorded: dict, speed: float = 1.0, on_done: Optional[Callable[[Run], None]] = None) -> None:
    """Plays a recorded run back with its original pacing (gaps capped), so the demo never depends on siblings."""
    try:
        prev = 0.0
        for ev in recorded.get("events", []):
            gap = max(0.0, float(ev.get("t", 0)) - prev)
            prev = float(ev.get("t", 0))
            time.sleep(min(1.2, max(0.25 if ev["type"] in ("call", "result", "connect") else 0.1, gap)) / max(0.01, speed))
            body = {k: v for k, v in ev.items() if k not in ("n", "t", "type")}
            run.emit(ev["type"], _t=float(ev.get("t", 0)), **body)
            if ev["type"] == "result" and ev.get("flags"):
                for ph in ev["flags"]:
                    run.guard.injection_flags.append((f"{ev.get('server')}.{ev.get('tool')}", ph))
        run.brief = recorded.get("brief")
        run.status = "done"
    except Exception as exc:
        run.emit("end", ok=False, summary=f"Replay stopped: {exc}"[:300])
        run.status = "failed"
    finally:
        if on_done:
            on_done(run)


__all__ = ["Run", "Sibling", "allowed", "discover", "execute", "replay", "rule_plan", "plan_problems", "synth_problems", "summarise",
           "fill_args", "scan_injection"]
