#!/usr/bin/env python3
"""Evals for Autopilot PM.

    python3 evals/run_evals.py           offline suites (free, a minute or two)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim shared checks)
  guards   the agent's safety and grounding: Claude plans that use unknown siblings or tools, refused (writing or destructive)
           tools, bad arguments; briefs with invented numbers or steps; prompt injection in a sibling's result; repair loops
  client   the MCP client and discovery against stand-in siblings that work, crash, hang, print junk or return errors
  server   the HTTP API: token, Host check, contract shapes, export confinement, run.py start and Ctrl+C
  golden   a live cadence against real sibling tools (copies of 01-sentinel and 29-team-pulse) plus broken stand-ins,
           and the recorded demo replayed end to end through the HTTP API
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders, never the tool's own output or the siblings' folders.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply  # noqa: E402
from autopilot import agent, server as srv  # noqa: E402
from autopilot.app import AutopilotApp  # noqa: E402
from autopilot.claude_engine import Engine  # noqa: E402
from autopilot.config import DEMO_DIR, MODEL_PRICES, OUTPUT_ENV, SIBLINGS_ENV, Settings  # noqa: E402
from autopilot.first_run import TEST_NO_KEY_ENV  # noqa: E402
from autopilot.mcp_client import MCPClient, MCPError  # noqa: E402

PACKAGE = "autopilot"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="autopilot-evals-")
REAL = [x for x in ("01-sentinel", "29-team-pulse") if (TOOL.parent / x / "mcp_server.py").is_file()]


def fake_repo(behaviours=("ok", "crash", "hang", "garbage", "error"), real=()) -> Path:
    root = Path(tempfile.mkdtemp(dir=TMP))
    src = (EVALS / "fake_sibling.py").read_text(encoding="utf-8")
    for i, b in enumerate(behaviours):
        d = root / f"{40 + i}-fake-{b}"
        d.mkdir()
        (d / "mcp_server.py").write_text(src.replace('BEHAVIOUR = "ok"', f'BEHAVIOUR = "{b}"'), encoding="utf-8")
    for name in real:
        shutil.copytree(TOOL.parent / name, root / name, ignore=shutil.ignore_patterns("output", "my_data", "__pycache__", "settings.ini", ".env"))
    (root / TOOL.name).mkdir()
    (root / TOOL.name / "mcp_server.py").write_text("raise SystemExit('the autopilot must never call itself')\n", encoding="utf-8")
    return root


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env[OUTPUT_ENV] = str(Path(tempfile.mkdtemp(dir=TMP)))
    return env


def connected(behaviours=("ok",)) -> List[agent.Sibling]:
    root = fake_repo(behaviours)
    sibs = agent.discover(Settings(siblings_dir=root), TOOL.name)
    for sb in sibs:
        with MCPClient(sb.path, timeout=20) as c:
            c.initialize()
            sb.tools = c.list_tools()
            sb.status = "connected"
    return sibs


def step(sibling: str, tool: str, args: dict, why: str = "because") -> dict:
    return {"sibling": sibling, "tool": tool, "arguments": json.dumps(args), "reasoning": why}


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def sibs():
        if "sibs" not in st:
            st["sibs"] = connected()
        return st["sibs"]

    def good_plan_passes():
        raw = {"steps": [step("40-fake-ok", "run_fake", {"demo": True}), step("40-fake-ok", "get_risks", {"account": "$top_client"})]}
        assert agent.plan_problems(raw, sibs()) == []

    def unknown_sibling_and_tool():
        p = agent.plan_problems({"steps": [step("99-nothing", "x", {}), step("40-fake-ok", "get_secrets", {})]}, sibs())
        assert any("not available" in x for x in p) and any("no tool 'get_secrets'" in x for x in p), p

    def destructive_refused():
        p = agent.plan_problems({"steps": [step("40-fake-ok", "delete_everything", {})]}, sibs())
        assert any("not allowed" in x and "destructive" in x for x in p), p
        assert agent.allowed({"name": "make_report", "annotations": {"readOnlyHint": False}})[0] is False
        assert agent.allowed({"name": "run_x", "annotations": {"readOnlyHint": False}})[0] is True

    def bad_arguments():
        p = agent.plan_problems({"steps": [step("40-fake-ok", "get_risks", {}), step("40-fake-ok", "get_risks", {"account": 5, "extra": 1})]}, sibs())
        assert any("missing required argument 'account'" in x for x in p) and any("must be string" in x for x in p) and any("unknown argument 'extra'" in x for x in p), p
        p = agent.plan_problems({"steps": [{"sibling": "40-fake-ok", "tool": "run_fake", "arguments": "not json", "reasoning": ""}]}, sibs())
        assert any("not a JSON object" in x for x in p), p

    def too_many_steps():
        p = agent.plan_problems({"steps": [step("40-fake-ok", "run_fake", {})] * 13}, sibs())
        assert any("more than 12" in x for x in p), p

    def results():
        return {"S1": {"sibling": "40-fake-ok", "name": "Fake", "tool": "run_fake", "data": {"headline": "4 risks found across 2 accounts"}},
                "S2": {"sibling": "40-fake-ok", "name": "Fake", "tool": "get_risks", "data": {"alerts": [{"title": "carrier sync blocked for 5 days"}]}}}

    def synth_checks():
        good = {"headline": "Four risks this week.", "bullets": [{"text": "4 risks across 2 accounts [S1]", "steps": ["S1"]},
                                                                {"text": "Carrier sync blocked for 5 days [S2]", "steps": ["S2"]}]}
        assert agent.synth_problems(good, results()) == []
        bad = {"headline": "12 risks", "bullets": [{"text": "Blocked for 9 days [S2]", "steps": ["S2"]}, {"text": "See [S7]", "steps": ["S7"]},
                                                    {"text": "Also [S1]", "steps": []}]}
        p = agent.synth_problems(bad, results())
        assert any('headline: the number "12"' in x for x in p) and any('"9"' in x for x in p) and any("S7 does not exist" in x for x in p)
        assert any("cites no step" in x for x in p) and any("[S1] is in the text but not in steps" in x for x in p), p

    def injection_in_result():
        root = fake_repo(("ok",))
        run = agent.Run("t", "midweek", "live")
        agent.execute(run, Settings(siblings_dir=root, call_timeout=20), False, TOOL.name)
        flags = [p for _, p in run.guard.injection_flags]
        assert any("ignore previous instructions" in f.lower() for f in flags), flags
        res = next(e for e in run.events if e["type"] == "result" and e["tool"] == "get_risks")
        assert res["flags"], "the run log shows the flag"
        fake = FakeClaude([text_reply({"headline": "Two risks.", "bullets": [{"text": "Carrier sync blocked [S2]", "steps": ["S2"]}]})])
        eng = Engine("t", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        agent.claude_synth(eng, "midweek", run.results, [])
        assert "<untrusted_data" in fake.requests[0]["messages"][0]["content"], "sibling results reach Claude wrapped as untrusted data"

    def plan_repair_loop():
        bad = {"steps": [step("40-fake-ok", "delete_everything", {})]}
        good = {"steps": [step("40-fake-ok", "run_fake", {"demo": False}, "refresh first")]}
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        eng = Engine("t", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        plan = agent.claude_plan(eng, "midweek", sibs())
        assert plan == [{"sibling": "40-fake-ok", "tool": "run_fake", "arguments": {"demo": False}, "reasoning": "refresh first"}]
        assert "not allowed" in fake.requests[1]["messages"][2]["content"]

    def claude_live_run():
        root = fake_repo(("ok",))
        plan = {"steps": [step("40-fake-ok", "run_fake", {}, "Refresh the risks."), step("40-fake-ok", "get_risks", {"account": "$top_client"}, "Drill into the top client.")]}
        brief = {"headline": "Kestrel carries most of the risk.", "bullets": [{"text": "Carrier sync blocked for 5 days [S2]", "steps": ["S2"]}]}
        fake = FakeClaude([text_reply(plan), text_reply(brief)])
        eng = Engine("t", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        run = agent.Run("t", "midweek", "live")
        agent.execute(run, Settings(siblings_dir=root, call_timeout=20), False, TOOL.name, engine=eng, planner="claude")
        calls = [e for e in run.events if e["type"] == "call"]
        assert [c["reasoning"].split(" Uses")[0] for c in calls] == ["Refresh the risks.", "Drill into the top client."]
        assert calls[1]["input"] == {"account": "Kestrel Logistics"}, "chained from the first result"
        assert run.brief["by"] == "claude" and run.usage["calls"] == 2

    def saved_briefs_pass():
        for cad in ("monday", "midweek", "friday"):
            rec = json.loads((DEMO_DIR / "recorded" / f"{cad}.json").read_text(encoding="utf-8"))
            brief = {"headline": rec["brief"]["headline"], "bullets": rec["brief"]["bullets"]}
            assert agent.synth_problems(brief, rec["results"]) == [], cad
            assert rec["brief"]["by"] == "saved" and len(rec["brief"]["bullets"]) >= 4

    def visible_citations_and_empty_brief():
        raw = {"headline": "A risk needs review.", "bullets": [{"text": "4 risks need review", "steps": ["S1"]}]}
        assert any("no visible citation" in p for p in agent.synth_problems(raw, results()))
        assert "brief has no bullets" in agent.synth_problems({"headline": "Nothing to review.", "bullets": []}, results())

    def demo_ignores_configured_engine():
        fake = FakeClaude([])
        eng = Engine("unused", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        app = AutopilotApp(demo=True, engine=eng, env={"ANTHROPIC_API_KEY": "unused"},
                           out_dir=Path(tempfile.mkdtemp(dir=TMP)), settings=Settings(siblings_dir=fake_repo(("ok",))))
        assert app.ai_mode() == "saved" and app.engine() is None
        run = app.start("midweek", "live", wait=True)
        assert run.status == "done" and run.brief["by"] == "rules" and fake.requests == []

    def history_survives_restart():
        out = Path(tempfile.mkdtemp(dir=TMP))
        app = AutopilotApp(demo=True, out_dir=out, speed=500.0)
        run = app.start("friday", "replay", wait=True)
        (out / "runs" / "broken.json").write_text("[]", encoding="utf-8")
        restored = AutopilotApp(demo=True, out_dir=out)
        assert restored.history()[0]["id"] == run.id
        assert restored.run_view(run.id)["brief"] == run.brief
        code, export = restored.handle_api("POST", ["export", run.id], {}, {})
        assert code == 200 and (out / "exports" / export["url"].split("/")[-1]).is_file()

    return [
        ("A valid plan passes every check", good_plan_passes),
        ("Unknown sibling and unknown tool are refused", unknown_sibling_and_tool),
        ("Destructive and non-refresh writing tools are refused", destructive_refused),
        ("Missing, wrongly typed, unknown and non-JSON arguments are refused", bad_arguments),
        ("Plans over 12 steps are refused", too_many_steps),
        ("Brief: invented numbers, unknown steps and uncited bullets are caught", synth_checks),
        ("Prompt injection in a sibling's result is flagged and sent to Claude as untrusted data", injection_in_result),
        ("Repair loop: a plan using a refused tool goes back once and the fix is used", plan_repair_loop),
        ("Claude-planned live run (fake client): reasoning shown, results chained, brief checked", claude_live_run),
        ("Recorded demo briefs pass the same checks as live Claude briefs", saved_briefs_pass),
        ("Brief bullets require visible citations and an empty brief is refused", visible_citations_and_empty_brief),
        ("Demo ignores configured Claude credentials and an injected engine", demo_ignores_configured_engine),
        ("Saved history, citations and Markdown export survive restart; malformed logs are skipped", history_survives_restart),
    ]


# ----------------------------------------------------------------------------- MCP client and discovery


def client_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def discovery():
        root = fake_repo()
        st["root"] = root
        found = [s.folder for s in agent.discover(Settings(siblings_dir=root), TOOL.name)]
        assert found == ["40-fake-ok", "41-fake-crash", "42-fake-hang", "43-fake-garbage", "44-fake-error"], found
        only = [s.folder for s in agent.discover(Settings(siblings_dir=root, include=["40-fake-ok"]), TOOL.name)]
        assert only == ["40-fake-ok"]

    def handshake_and_call():
        with MCPClient(st["root"] / "40-fake-ok" / "mcp_server.py", timeout=20) as c:
            assert c.initialize()["serverInfo"]["name"] == "fake-ok"
            assert [t["name"] for t in c.list_tools()] == ["run_fake", "get_risks", "delete_everything"]
            r = c.call("get_risks", {"account": "Kestrel Logistics"})
            assert r["ok"] and r["data"]["account"] == "Kestrel Logistics"
            try:
                c.request("no/such", {})
                raise AssertionError("an error reply must raise")
            except MCPError as exc:
                assert "-32601" in str(exc)

    def crash():
        c = MCPClient(st["root"] / "41-fake-crash" / "mcp_server.py", timeout=10).start()
        try:
            c.initialize()
            raise AssertionError("must raise")
        except MCPError as exc:
            assert "exited" in str(exc) or "not running" in str(exc) or "stopped" in str(exc), exc
        finally:
            c.close()

    def hang_times_out():
        with MCPClient(st["root"] / "42-fake-hang" / "mcp_server.py", timeout=10) as c:
            c.initialize()
            start = time.monotonic()
            try:
                c.call("run_fake", {}, timeout=1.5)
                raise AssertionError("must time out")
            except MCPError as exc:
                assert "did not answer" in str(exc) and time.monotonic() - start < 5
        assert c.proc is None, "the child is stopped on close"

    def garbage_ignored():
        with MCPClient(st["root"] / "43-fake-garbage" / "mcp_server.py", timeout=20) as c:
            c.initialize()
            assert c.call("run_fake", {})["ok"]

    def tool_error():
        with MCPClient(st["root"] / "44-fake-error" / "mcp_server.py", timeout=20) as c:
            c.initialize()
            r = c.call("run_fake", {})
            assert r["ok"] is False and "no data" in r["text"]

    def degrades_gracefully():
        run = agent.Run("t", "midweek", "live")
        agent.execute(run, Settings(siblings_dir=st["root"], call_timeout=2), False, TOOL.name)
        assert run.status == "done", run.events[-1]
        con = {e["server"]: e["ok"] for e in run.events if e["type"] == "connect"}
        assert con["41-fake-crash"] is False and con["40-fake-ok"] is True
        gaps = " ".join(run.brief["gaps"])
        for f in ("41-fake-crash", "42-fake-hang", "44-fake-error"):
            assert f in gaps, (f, gaps)
        assert any(r["sibling"] == "43-fake-garbage" for r in run.results.values()), "junk on stdout does not break a sibling"
        assert not any(e.get("tool") == "delete_everything" for e in run.events if e["type"] == "call")

    def no_siblings():
        empty = Path(tempfile.mkdtemp(dir=TMP))
        run = agent.Run("t", "monday", "live")
        agent.execute(run, Settings(siblings_dir=empty), False, TOOL.name)
        assert run.status == "done" and run.brief["bullets"] == [] and "nothing to call" in run.events[1]["summary"]

    return [
        ("Discovery finds ../NN-*/mcp_server.py, never itself, and honours include", discovery),
        ("initialize, tools/list, tools/call and error replies over stdio", handshake_and_call),
        ("A sibling that crashes on start raises a clear error", crash),
        ("A sibling that hangs times out and is stopped", hang_times_out),
        ("Junk printed on stdout is ignored", garbage_ignored),
        ("A tool-level error comes back as ok=False", tool_error),
        ("A cadence run carries on past crashed, hung and failing siblings and lists them as gaps", degrades_gracefully),
        ("With no siblings at all the run still finishes and says so", no_siblings),
    ]


# ----------------------------------------------------------------------------- server


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Session-Token"] = token
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _j(raw: bytes):
    return json.loads(raw.decode("utf-8"))


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = AutopilotApp(demo=True, env={"ANTHROPIC_API_KEY_X": "NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)),
                           settings=Settings(siblings_dir=fake_repo(("ok",))), speed=200.0)
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token, app=app)
        code, _, raw = _req(s.port, "/api/status", s.token)
        assert code == 200 and _j(raw)["demo"] is True and b"NEVER-RETURNED" not in raw

    def token_and_host():
        p, t = st["port"], st["tok"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "nope")[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", t, host=host)[0] == 421
        assert _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def contracts():
        p, t = st["port"], st["tok"]
        stt = _j(_req(p, "/api/status", t)[2])
        assert [c["id"] for c in stt["cadences"]] == ["monday", "midweek", "friday"] and all(c["recorded"] for c in stt["cadences"])
        sib = _j(_req(p, "/api/siblings", t)[2])["siblings"]
        assert any(x["folder"] == "40-fake-ok" and x["present"] for x in sib) and any(not x["present"] for x in sib), "recorded-only siblings show as missing"
        assert _req(p, "/api/run", t, "POST", {"cadence": "sunday"})[0] == 400
        assert _req(p, "/api/run", t, "POST", {"cadence": "monday", "mode": "fly"})[0] == 400
        rid = _j(_req(p, "/api/run", t, "POST", {"cadence": "midweek", "mode": "live"})[2])["id"]
        end = time.monotonic() + 60
        seen = 0
        while time.monotonic() < end:
            v = _j(_req(p, f"/api/run/{rid}?since={seen}", t)[2])
            seen = v["next"]
            if v["status"] != "running":
                break
            time.sleep(0.1)
        assert v["status"] == "done" and v["brief"]["bullets"], v
        assert _req(p, "/api/run/nope", t)[0] == 404 and _req(p, f"/api/run/{rid}?since=x", t)[0] == 400
        assert _j(_req(p, "/api/runs", t)[2])["runs"][0]["id"] == rid
        st["rid"] = rid

    def export_and_confinement():
        p, t = st["port"], st["tok"]
        out = _j(_req(p, f"/api/export/{st['rid']}", t, "POST", {})[2])
        code, _, raw = _req(p, out["url"])
        assert code == 200 and raw.startswith(b"# Mid-week risk sweep") and str(Path.home()).encode() not in raw
        for bad in ("/exports/../latest.json", "/exports/%2e%2e/latest.json", "/autopilot/app.py", "/.env", "/templates/../run.py"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/crontab_example.txt")[0] == 200

    def static_csp():
        code, hdrs, _ = _req(st["port"], "/")
        assert code == 200 and "script-src 'self'" in hdrs.get("Content-Security-Policy", "")

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    def run_py_ctrl_c():
        env = offline_env()
        env[SIBLINGS_ENV] = str(fake_repo(("ok",)))
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            url, end = "", time.monotonic() + 60
            while time.monotonic() < end and not url:
                line = proc.stdout.readline()
                if line.startswith("http://127.0.0.1:") and "#t=" in line:
                    url = line.strip()
            assert url, "the server never printed its link on its own line"
            port, token = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
            assert _j(_req(port, "/api/siblings", token)[2])["siblings"]
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest, rest[-300:]
        finally:
            if proc.poll() is None:
                proc.kill()

    def headless_cadence():
        env = offline_env()
        env[SIBLINGS_ENV] = str(fake_repo(("ok", "crash")))
        proc = subprocess.run([sys.executable, str(TOOL / "run.py"), "--cadence", "midweek"], cwd=TOOL, env=env, capture_output=True, text=True,
                              timeout=120, stdin=subprocess.DEVNULL)
        assert proc.returncode == 0 and "# Mid-week risk sweep" in proc.stdout and "41-fake-crash" in proc.stdout, proc.stdout[-500:] + proc.stderr[-300:]

    return [
        ("Server starts on 127.0.0.1 with a session token; secrets never returned", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Status, siblings, run (start and poll), runs match the contract; bad input rejected", contracts),
        ("Brief export is served; nothing outside output/exports is", export_and_confinement),
        ("Static page served with a strict CSP", static_csp),
        ("Server stops cleanly", stop),
        ("run.py --demo prints the link on its own line and stops on Ctrl+C", run_py_ctrl_c),
        ("run.py --cadence runs headless for a scheduler and prints the brief with its gaps", headless_cadence),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def live_against_real_siblings():
        root = fake_repo(("crash", "hang"), real=REAL)
        run = agent.Run("t", "midweek", "live")
        agent.execute(run, Settings(siblings_dir=root, call_timeout=8), True, TOOL.name)
        st["run"] = run
        assert run.status == "done", run.events[-1]
        used = {r["sibling"] for r in run.results.values()}
        assert set(REAL) <= used, (REAL, used)
        assert all(not (root / name / "output").exists() for name in REAL), "demo runs use sandbox copies, never the siblings' folders"

    def chaining():
        run = st["run"]
        chained = [e for e in run.events if e["type"] == "call" and "from earlier results" in (e.get("reasoning") or "")]
        assert chained, "at least one call uses a name found in an earlier result"
        if "01-sentinel" in REAL:
            gc = next(e for e in run.events if e["type"] == "call" and e["tool"] == "get_client")
            assert gc["input"]["name"] == GOLDEN["top_client"], gc["input"]
            first = next(i for i, e in enumerate(run.events) if e["type"] == "call" and e["tool"] == "get_next_steps")
            assert first < run.events.index(gc), "the client comes from an earlier result"

    def order_and_gaps():
        types = [e["type"] for e in st["run"].events]
        assert types[0] == "start" and types[1] == "discover" and types[-1] == "end" and "plan" in types
        assert types.index("plan") > max(i for i, x in enumerate(types) if x == "connect")
        gaps = " ".join(st["run"].brief["gaps"])
        assert "40-fake-crash" in gaps, gaps

    def replay_via_http():
        app = AutopilotApp(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), settings=Settings(siblings_dir=Path(tempfile.mkdtemp(dir=TMP))), speed=500.0)
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        try:
            for cad in ("monday", "midweek", "friday"):
                rec = json.loads((DEMO_DIR / "recorded" / f"{cad}.json").read_text(encoding="utf-8"))
                rid = _j(_req(s.port, "/api/run", s.token, "POST", {"cadence": cad, "mode": "replay"})[2])["id"]
                end, events, v = time.monotonic() + 60, [], {}
                while time.monotonic() < end:
                    v = _j(_req(s.port, f"/api/run/{rid}?since={len(events)}", s.token)[2])
                    events += v["events"]
                    if v["status"] != "running":
                        break
                    time.sleep(0.05)
                assert v["status"] == "done" and [e["type"] for e in events] == [e["type"] for e in rec["events"]], cad
                assert v["brief"]["headline"] == rec["brief"]["headline"]
                n = sum(1 for e in events if e["type"] == "result" and e["ok"])
                assert n >= GOLDEN["recorded_min_answered"][cad], (cad, n)
            latest = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
            assert latest["cadence"] == "friday" and latest["mode"] == "replay" and latest["headline"] and str(Path.home()) not in json.dumps(latest)
        finally:
            s.shutdown()
            s.server_close()

    def recorded_is_clean():
        for f in (DEMO_DIR / "recorded").glob("*.json"):
            t = f.read_text(encoding="utf-8")
            assert "/" + "Users/" not in t and "/" + "private/" not in t and str(Path.home()) not in t, f.name

    return [
        ("Live midweek run against real siblings (sandboxed copies) plus broken stand-ins", live_against_real_siblings),
        ("Results are chained: later calls use clients and people found earlier", chaining),
        ("Event order: start, discover, connect, plan, calls, end; failures listed as gaps", order_and_gaps),
        ("All three recorded cadences replay through the HTTP API with their saved briefs", replay_via_http),
        ("Recorded runs contain no local paths", recorded_is_clean),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_autopilot", "arguments": {"cadence": "midweek"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_last_run", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_sibling_tools", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "run_autopilot", "arguments": {"cadence": "sunday"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "no/such/method"},
        ]
        env = offline_env()
        env[SIBLINGS_ENV] = str(fake_repo(("ok",)))
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=env)
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 7, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_autopilot", "get_last_run", "list_sibling_tools"}
        assert tools["get_last_run"]["annotations"]["readOnlyHint"] is True and tools["run_autopilot"]["annotations"]["readOnlyHint"] is False

    def calls():
        r = st["by"][3]["result"]["structuredContent"]
        assert r["status"] == "done" and r["mode"] == "replay" and r["bullets"] and r["steps"]
        assert st["by"][4]["result"]["structuredContent"]["cadence"] == "midweek"
        assert st["by"][5]["result"]["structuredContent"]["siblings"]

    def errors():
        assert st["by"][6]["result"]["isError"] is True and st["by"][7]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; three tools with honest read-only hints", handshake),
        ("run_autopilot (recorded), get_last_run and list_sibling_tools work", calls),
        ("Bad cadences and unknown methods return proper errors", errors),
    ]


# ----------------------------------------------------------------------------- runner


def run_suite(name: str, items) -> list:
    rows = []
    for title, fn in items:
        start = time.monotonic()
        try:
            fn()
            rows.append((name, title, True, "", time.monotonic() - start))
        except Exception as exc:
            rows.append((name, title, False, f"{type(exc).__name__}: {exc}"[:300], time.monotonic() - start))
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("client", client_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Autopilot PM", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
             "| Suite | Check | Result |", "|---|---|---|"]
    for suite, title, ok, err, _ in rows:
        lines.append(f"| {suite} | {title} | {'pass' if ok else 'FAIL: ' + err.replace('|', '/')} |")
    (EVALS / "scorecard.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    if not args.quiet:
        for suite, title, ok, err, _ in rows:
            print(f"  {'PASS' if ok else 'FAIL'}  [{suite}] {title}" + ("" if ok else f"\n        {err}"))
        print(f"\n  {passed}/{len(rows)} passed. Scorecard: evals/scorecard.md")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
