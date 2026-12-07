#!/usr/bin/env python3
"""Evals for Schedule AI.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim, shared)
  cpm      the schedule maths: forward/backward pass, all four link types with lags, float, calendar, progress,
           loops, Monte Carlo determinism, what-if edits, MS Project XML / CSV round trips, Jira normaliser
  guards   adversarial Claude answers: invented dates, numbers, task ids and quotes, unknown options, a WBS with
           loops or invented brief text, prompt injection in task notes and Jira comments, the repair loop end to end
  server   token, Host check, file confinement, every endpoint's contract
  golden   end-to-end demo regression through the HTTP API of run.py --demo (a real subprocess)
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders, never the tool's own output or my_data.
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
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply, tool_reply  # noqa: E402
from scheduleai import ai, cpm, server as srv, sources, wbs  # noqa: E402
from scheduleai.app import ScheduleApp  # noqa: E402
from scheduleai.claude_engine import Engine, GuardLog  # noqa: E402
from scheduleai.config import FIXTURES, MODEL_PRICES  # noqa: E402
from scheduleai.first_run import TEST_NO_KEY_ENV  # noqa: E402

PACKAGE = "scheduleai"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="schedule-ai-evals-")
_CACHE: Dict[str, ScheduleApp] = {}


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["SCHEDULE_AI_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    env["SCHEDULE_AI_DATA_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def demo_app(no_ai: bool = False, key: str = "base", client=None) -> ScheduleApp:
    name = f"{key}-{no_ai}"
    if name not in _CACHE or client is not None:
        app = ScheduleApp(demo=True, env={}, no_ai=no_ai, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=client)
        if client is not None:
            return app
        _CACHE[name] = app
    return _CACHE[name]


def P(tasks, start="2027-01-04", status=None, holidays=()) -> cpm.Project:
    return cpm.project_from_dict({"id": "t", "name": "t", "start": start, "status_date": status, "holidays": list(holidays), "tasks": tasks})


def t(tid, dur, preds=(), **kw):
    links = [{"pred": p, "type": "FS", "lag": 0} if isinstance(p, str) else {"pred": p[0], "type": p[1], "lag": p[2]} for p in preds]
    return {"id": tid, "name": tid, "duration": dur, "preds": links, "milestone": dur == 0, **kw}


# ----------------------------------------------------------------------------- cpm


def cpm_checks() -> List[Tuple[str, Callable[[], None]]]:
    def forward_backward_float():
        # A(5) -> B(3) -> D(2); A -> C(1) -> D. C has 2 days of float.
        p = P([t("A", 5), t("B", 3, ["A"]), t("C", 1, ["A"]), t("D", 2, ["B", "C"])])
        s = cpm.compute(p)
        r = s.rows
        assert (r["B"].es, r["B"].ef, r["D"].ef) == (5, 8, 10), (r["B"], r["D"])
        assert r["C"].tf == 2 and r["C"].ff == 2 and not r["C"].critical, r["C"]
        assert s.critical_path == ["A", "B", "D"], s.critical_path
        assert s.finish_date == date(2027, 1, 15), s.finish_date  # 10 working days from Mon Jan 4

    def link_types_and_lags():
        p = P([t("A", 4), t("S", 3, [("A", "SS", 2)]), t("F", 3, [("A", "FF", 1)]), t("X", 2, [("A", "SF", 3)]), t("L", 2, [("A", "FS", 2)])])
        r = cpm.compute(p).rows
        assert (r["S"].es, r["S"].ef) == (2, 5), r["S"]
        assert (r["F"].es, r["F"].ef) == (2, 5), r["F"]  # finishes 1 day after A finishes
        assert (r["X"].es, r["X"].ef) == (1, 3), r["X"]
        assert r["L"].es == 6, r["L"]

    def calendar_skips_weekends_and_holidays():
        p = P([t("A", 5), t("B", 0, ["A"])], start="2026-12-21", holidays=["2026-12-24", "2026-12-25"])
        s = cpm.compute(p)
        assert s.rows["A"].finish == date(2026, 12, 29), s.rows["A"].finish  # Mon 21, Tue 22, Wed 23, Mon 28, Tue 29
        assert s.rows["B"].finish == date(2026, 12, 29), "a milestone sits on the day its predecessor finishes"

    def progress_respected():
        p = P([t("A", 4, done_pct=100, actual_start="2027-01-04", actual_finish="2027-01-08"), t("B", 10, ["A"], done_pct=50, actual_start="2027-01-11"),
               t("C", 2, ["B"])], status="2027-01-18")
        r = cpm.compute(p).rows
        assert r["A"].finish == date(2027, 1, 8) and not r["A"].critical
        assert r["B"].finish == date(2027, 1, 22), r["B"].finish  # 5 days left from the status date
        q = P([t("A", 2), t("B", 1, ["A"])], status="2027-01-11")
        assert cpm.compute(q).rows["A"].start == date(2027, 1, 11), "unstarted work cannot start before the status date"

    def loops_and_bad_links_rejected():
        assert cpm.check_network(P([t("A", 1, ["B"]), t("B", 1, ["A"])]))[0].startswith("These tasks form a dependency loop")
        assert "not in the plan" in cpm.check_network(P([t("A", 1, ["Z"])]))[0]
        try:
            cpm.compute(P([t("A", 1, ["A"])]))
            raise AssertionError("self-link accepted")
        except cpm.PlanError:
            pass

    def monte_carlo_seeded_and_sane():
        app = demo_app()
        p = app.projects["kestrel-portal"]
        a, b = cpm.monte_carlo(p, 500), cpm.monte_carlo(p, 500)
        assert a.finish_p85 == b.finish_p85 and a.milestones["T30"]["odds"] == b.milestones["T30"]["odds"], "same plan, same answer"
        s = cpm.compute(p)
        assert a.finish_p50 <= a.finish_p85 <= a.finish_p95 and a.finish_p95 >= s.finish_date
        fixed = P([t("A", 5, optimistic=5, pessimistic=5), t("B", 0, ["A"], target="2027-01-08")])
        fc = cpm.monte_carlo(fixed, 200)
        assert fc.milestones["B"]["odds"] == 1.0 and fc.finish_p95 == date(2027, 1, 8), fc

    def what_if_edits():
        p = P([t("A", 5), t("B", 3, ["A"]), t("C", 1, ["A"]), t("D", 2, ["B", "C"])])
        q = cpm.apply_edits(p, [{"op": "duration", "task": "B", "value": 6}])
        assert cpm.compute(q).finish == 13 and p.task("B").duration == 3, "edits work on a copy"
        q = cpm.apply_edits(p, [{"op": "link", "task": "B", "pred": "A", "type": "SS", "lag": 2}])
        assert cpm.compute(q).finish == 8
        for bad, msg in (([{"op": "add_link", "task": "A", "pred": "D"}], "loop"), ([{"op": "duration", "task": "Q", "value": 1}], "No task"),
                         ([{"op": "remove_link", "task": "A", "pred": "B"}], "does not depend"), ([{"op": "explode"}], "Unknown edit")):
            try:
                cpm.apply_edits(p, bad)
                raise AssertionError(f"accepted {bad}")
            except cpm.PlanError as exc:
                assert msg in str(exc), exc

    def suggestions_only_help():
        app = demo_app()
        a = app.analyse("kestrel-portal", False)
        assert a["suggestions"] and all(c["days_saved"] > 0 for c in a["suggestions"])
        assert all(c["edits"][0]["task"] in a["schedule"].critical_path for c in a["suggestions"])
        assert not any(c["id"] == "crash-T31" for c in a["suggestions"]), "fixed-length hypercare is never crashed"

    def msp_xml_and_csv_round_trip():
        p = demo_app().projects["kestrel-portal"]
        x = sources.from_msp_xml(sources.to_msp_xml(p))
        assert [tk.id for tk in x.tasks] == [tk.id for tk in p.tasks]
        assert cpm.compute(x).finish_date == cpm.compute(p).finish_date
        assert {(l.pred, l.type, l.lag) for l in x.task("T15").preds} == {("T14", "SS", 4.0), ("T13", "FS", 0.0)}
        c = sources.from_csv(sources.to_csv(p), "Round trip", start=p.start)
        c.status_date = p.status_date
        c.holidays = p.holidays
        assert cpm.compute(c).finish_date == cpm.compute(p).finish_date
        try:
            sources.from_msp_xml('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><Project/>')
            raise AssertionError("DTD accepted")
        except ValueError:
            pass

    def jira_normaliser():
        issues = json.loads((FIXTURES / "jira_issues.json").read_text(encoding="utf-8"))["issues"]
        p = sources.jira_project(issues, "KES", "KES", date(2026, 11, 10))
        assert len(p.tasks) == 9 and p.task("KES-12").phase == "Tracking portal build"
        assert p.task("KES-11").duration == 6 and p.task("KES-12").duration == 5 and p.task("KES-18").milestone
        assert {l.pred for l in p.task("KES-16").preds} == {"KES-12", "KES-13", "KES-14", "KES-15"}
        assert p.task("KES-10").done and p.task("KES-18").target == date(2027, 3, 5)
        assert cpm.check_network(p) == []

    def csv_preds_parser():
        assert [(l.pred, l.type, l.lag) for l in sources.parse_preds("T3, T4SS+2;T7FF-1")] == [("T3", "FS", 0), ("T4", "SS", 2), ("T7", "FF", -1)]
        try:
            sources.parse_preds("T3 ??")
            raise AssertionError("junk accepted")
        except ValueError:
            pass

    return [
        ("Forward and backward pass, total and free float, critical path", forward_backward_float),
        ("All four link types (FS, SS, FF, SF) with lags", link_types_and_lags),
        ("Working-day calendar skips weekends and holidays; milestones sit on the finish day", calendar_skips_weekends_and_holidays),
        ("Progress: actual dates kept, remaining work from the status date", progress_respected),
        ("Loops, self-links and links to unknown tasks are rejected", loops_and_bad_links_rejected),
        ("Monte Carlo is seeded, ordered (P50 <= P85 <= P95) and exact for fixed estimates", monte_carlo_seeded_and_sane),
        ("What-if edits work on a copy and refuse loops, unknown tasks and bad ops", what_if_edits),
        ("Recovery options all save time, touch only critical work, never crash fixed tasks", suggestions_only_help),
        ("MS Project XML and CSV round trips keep the schedule; DTDs refused", msp_xml_and_csv_round_trip),
        ("Jira issues become tasks, phases, estimates and dependencies", jira_normaliser),
        ("CSV predecessor syntax (T4SS+2, T7FF-1) parses; junk is rejected", csv_preds_parser),
    ]


# ----------------------------------------------------------------------------- guards


def _kestrel():
    app = demo_app()
    a = app.analyse("kestrel-portal", False)
    prompt = ai.facts_prompt(a["project"], a["schedule"], a["forecast"], a["suggestions"])
    return app, a, prompt


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def good() -> dict:
        return json.loads(json.dumps(demo_app().saved["briefs"]["kestrel-portal"]))

    def problems(raw):
        app, a, prompt = _kestrel()
        return ai.brief_problems(raw, a["project"], a["suggestions"], ai.Facts(prompt, 2026))

    def baseline_passes():
        assert problems(good()) == [], problems(good())

    def invented_date():
        raw = good()
        raw["headline"] = "Go-live is safe for Mar 3."
        assert any('"Mar 3"' in x for x in problems(raw)), problems(raw)

    def invented_number():
        raw = good()
        raw["summary"] = "There is a 92% chance of hitting the target."
        assert any('"92"' in x for x in problems(raw)), problems(raw)

    def unknown_task():
        raw = good()
        raw["critical_path"] = "It all hangs on T99."
        assert any("T99 is not in this plan" in x for x in problems(raw))
        raw = good()
        raw["risks"][0]["task_id"] = "T77"
        assert any("risk task_id T77" in x for x in problems(raw))

    def misquote():
        raw = good()
        raw["risks"][0]["quote"] = "The vendor has cancelled the contract."
        assert any("not word for word" in x for x in problems(raw))

    def unknown_option():
        raw = good()
        raw["recommendations"][0]["option_id"] = "hire-ten-contractors"
        assert any("not one of the priced options" in x for x in problems(raw))

    def ask_checks():
        app, a, prompt = _kestrel()
        f = ai.Facts(prompt, 2026)
        assert ai.ask_problems({"answer": "Go-live P85 is Feb 1.", "task_ids": ["T30"]}, a["project"], f) == []
        bad = ai.ask_problems({"answer": "It will finish on Apr 9 with 777 days to spare.", "task_ids": ["T404"]}, a["project"], f)
        assert len(bad) == 3, bad

    def wbs_validator():
        brief = demo_app().saved["demo_brief"]["brief"]
        raw = json.loads(json.dumps(demo_app().saved["demo_brief"]["wbs"]))
        assert wbs.wbs_problems(raw, brief) == []
        loop = json.loads(json.dumps(raw))
        loop["tasks"][0]["preds"] = [{"pred": "T24", "type": "FS", "lag": 0}]
        assert any("loop" in x for x in wbs.wbs_problems(loop, brief))
        inv = json.loads(json.dumps(raw))
        inv["tasks"][9]["basis"] = "sync with Salesforce"
        inv["target_date"] = "2027-03-01"
        inv["tasks"][4]["optimistic"] = 20
        p = wbs.wbs_problems(inv, brief)
        assert any("not word for word" in x for x in p) and any("not a date stated" in x for x in p) and any("optimistic" in x for x in p), p

    def injection_flagged():
        app = demo_app(key="inj")
        before = len(app.guard.injection_flags)
        app.import_jira()
        flags = app.guard.injection_flags[before:]
        assert len(flags) == GOLDEN["injection_flags_after_jira"] and any("ignore previous instructions" in f[1].lower() for f in flags), flags
        pid = [k for k in app.projects if k.startswith("jira-kes")][0]
        a = app.analyse(pid, False)
        prompt = ai.facts_prompt(a["project"], a["schedule"], a["forecast"], a["suggestions"], GuardLog())
        assert "<untrusted_data" in prompt and prompt.index("<untrusted_data") < prompt.index("ignore previous instructions")

    def repair_loop_end_to_end():
        app, a, prompt = _kestrel()
        bad = good()
        bad["headline"] = "Go-live is 95% certain for Jan 22."
        fake = FakeClaude([tool_reply([("t1", "what_if", {"task_id": "T13", "new_duration_days": 26, "remove_predecessor": ""})]),
                           text_reply(bad), text_reply(good())])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        raw, trace, facts = ai.Analyst(eng, 2000).brief(a["project"], prompt, a["suggestions"])
        assert raw == good() and trace[0]["tool"] == "what_if" and not trace[0]["error"], trace
        assert "failed these automatic checks" in fake.requests[2]["messages"][0]["content"]
        assert "95" in fake.requests[2]["messages"][0]["content"]
        assert fake.requests[0]["output_config"]["effort"] == "high" and fake.requests[0]["tools"][1]["strict"] is True

    def live_fallback_when_still_wrong():
        bad = good()
        bad["summary"] = "Finishes on Jul 4."
        fake = FakeClaude([text_reply(bad), text_reply(bad), text_reply(bad)])
        app = demo_app(client=fake, key="live")
        out = app.narrative("kestrel-portal")
        assert out["mode"] == "rules" and "does not support" in out["note"], out

    def live_wbs_repaired():
        brief = demo_app().saved["demo_brief"]["brief"]
        good_wbs = demo_app().saved["demo_brief"]["wbs"]
        broken = json.loads(json.dumps(good_wbs))
        broken["tasks"][2]["preds"] = [{"pred": "T99", "type": "FS", "lag": 0}]
        fake = FakeClaude([text_reply(broken), text_reply(good_wbs)])
        app = demo_app(client=fake, key="live-wbs")
        out = app.generate(brief, "Member app", "Copperline Fitness", date(2026, 11, 16))
        assert out["mode"] == "claude" and out["tasks"] == 24, out
        assert "T99, which is not a task id" in fake.requests[1]["messages"][2]["content"]
        assert "<untrusted_data" in fake.requests[0]["messages"][0]["content"]

    return [
        ("Saved demo brief passes the same checks as a live answer", baseline_passes),
        ("Invented date in the brief is caught", invented_date),
        ("Invented percentage is caught", invented_number),
        ("Unknown task ids (text and risks) are caught", unknown_task),
        ("Misquoted task note is caught", misquote),
        ("Recommendation that is not a priced option is caught", unknown_option),
        ("Ask answers: invented date, number and task id all caught", ask_checks),
        ("WBS from a brief: loops, invented basis, unstated target date, bad estimates caught", wbs_validator),
        ("Prompt injection in a Jira comment is flagged and fenced as untrusted data", injection_flagged),
        ("Repair loop: tool call, failed check sent back with reasons, fixed answer kept", repair_loop_end_to_end),
        ("Still wrong after repair: computed summary shown with a note", live_fallback_when_still_wrong),
        ("Claude WBS with a broken link is repaired once and accepted", live_wbs_repaired),
    ]


def release_checks():
    from unittest.mock import patch

    def demo_ignores_key():
        with patch("scheduleai.app.anthropic_installed", return_value=True), patch("scheduleai.app.Engine", side_effect=AssertionError("live engine constructed")):
            app = ScheduleApp(demo=True, env={"ANTHROPIC_API_KEY": "fictional-test-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert app.engine is None and app.ai_mode() == "saved"

    def safe_import_and_restart():
        folder = Path(tempfile.mkdtemp(dir=TMP))
        with patch.dict(os.environ, {"SCHEDULE_AI_DATA_DIR": str(folder)}):
            app = ScheduleApp(no_ai=True, out_dir=folder / "out")
            payload = P([t("A", 2)]).to_dict()
            payload["id"] = "../../outside"
            first = app.import_file("plan.json", json.dumps(payload))["id"]
            second = app.import_file("plan.json", json.dumps(payload))["id"]
            assert first == "outside" and second == "outside-2"
            restarted = ScheduleApp(no_ai=True, out_dir=folder / "out")
            assert set(restarted.projects) == {first, second}
            restarted.set_scenario(first, [{"op": "duration", "task": "A", "value": 4}])
            restarted.commit_scenario(first)
            assert ScheduleApp(no_ai=True, out_dir=folder / "out").projects[first].task("A").duration == 4
            payload["id"] = "x" * 40
            long_first = app.import_file("plan.json", json.dumps(payload))["id"]
            long_second = app.import_file("plan.json", json.dumps(payload))["id"]
            loaded = ScheduleApp(no_ai=True, out_dir=folder / "out")
            assert long_first in loaded.projects and long_second in loaded.projects
            assert long_first != long_second
            target = folder / "plans" / "linked.json"
            untouched = folder / "untouched.json"
            untouched.write_text("original")
            target.symlink_to(untouched)
            payload["id"] = "linked"
            try:
                app.import_file("plan.json", json.dumps(payload))
                raise AssertionError("linked plan overwritten")
            except ValueError:
                pass
            assert untouched.read_text() == "original" and "linked" not in app.projects

    def malformed_numbers():
        for bad in [float("inf"), float("nan"), float("-inf")]:
            try:
                P([t("A", bad)])
                raise AssertionError("non-finite duration accepted")
            except ValueError:
                pass
        for bad in [{"tasks": [4]}, {"tasks": [{}]}, {"tasks": "oops"}]:
            try:
                cpm.project_from_dict(bad)
                raise AssertionError("malformed task accepted")
            except ValueError:
                pass

    return [("Demo ignores configured live keys", demo_ignores_key),
            ("Imported IDs stay confined, collisions survive restart, edits persist and symlinks are refused", safe_import_and_restart),
            ("Non-finite estimates and malformed task records are rejected", malformed_numbers)]


# ----------------------------------------------------------------------------- server + golden (HTTP)


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    headers = {"Accept": "application/json"}
    if token:
        headers[srv.TOKEN_HEADER] = token
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _j(raw: bytes):
    return json.loads(raw.decode("utf-8"))


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = ScheduleApp(demo=True, env={"JIRA_API_TOKEN": "NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token)
        assert _req(s.port, "/api/status", s.token)[0] == 200

    def token_and_host():
        p, tok = st["port"], st["tok"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "nope")[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", tok, host=host)[0] == 421, host
        assert _req(p, "/api/status", tok, host=f"localhost:{p}")[0] == 200
        assert "NEVER-RETURNED" not in _req(p, "/api/status", tok)[2].decode()

    def confinement():
        p = st["port"]
        for bad in ("/exports/../latest.json", "/exports/%2e%2e/latest.json", "/templates/../run.py", "/.env", "/scheduleai/app.py", "/web/app.js"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/tasks_template.csv")[0] == 200
        code, hdrs, _ = _req(p, "/")
        assert code == 200 and "script-src 'self'" in hdrs.get("Content-Security-Policy", "")

    def plan_contract():
        p, tok = st["port"], st["tok"]
        v = _j(_req(p, "/api/plan/kestrel-portal", tok)[2])
        for k in ("project", "tasks", "phases", "milestones", "critical_path", "finish", "forecast", "baseline", "suggestions", "scenario", "today"):
            assert k in v, k
        t0 = v["tasks"][0]
        for k in ("id", "name", "start", "finish", "total_float", "free_float", "critical", "criticality", "preds", "successors"):
            assert k in t0, k
        assert _req(p, "/api/plan/nope", tok)[0] == 404

    def whatif_and_commit():
        p, tok = st["port"], st["tok"]
        v = _j(_req(p, "/api/whatif/tallis-extranet", tok, "POST", {"edits": [{"op": "duration", "task": "T12", "value": 15}]})[2])
        g = next(m for m in v["milestones"] if m["id"] == "T16")
        assert v["scenario"] and g["planned"] > g["before_planned"], g
        assert _req(p, "/api/whatif/tallis-extranet", tok, "POST", {"edits": [{"op": "add_link", "task": "T1", "pred": "T16"}]})[0] == 400
        assert _req(p, "/api/whatif/tallis-extranet", tok, "POST", {"edits": "x"})[0] == 400
        c = _j(_req(p, "/api/commit/tallis-extranet", tok, "POST", {})[2])
        assert not c["scenario"] and next(x for x in c["tasks"] if x["id"] == "T12")["duration"] == 15

    def ask_generate_import_export():
        p, tok = st["port"], st["tok"]
        a = _j(_req(p, "/api/ask", tok, "POST", {"plan": "kestrel-portal", "question": "Why is Kestrel's go-live at risk?"})[2])
        assert a["mode"] == "saved" and "T13" in a["task_ids"]
        a = _j(_req(p, "/api/ask", tok, "POST", {"plan": "kestrel-portal", "question": "what if system testing takes 1 week longer"})[2])
        assert a["mode"] == "rules" and a["what_if"][0]["task"] == "T23", a
        assert _req(p, "/api/ask", tok, "POST", {"plan": "kestrel-portal", "question": 3})[0] == 400
        g = _j(_req(p, "/api/generate", tok, "POST", {"brief": "Build a small booking site with:\n- Online booking\n- Team pages\nLaunch by 12 March 2027.",
                                                      "name": "Booking site", "client": "Harbor & Pine Dental Group", "start": "2026-11-16"})[2])
        assert g["mode"] == "rules" and g["tasks"] > 10
        v = _j(_req(p, f"/api/plan/{g['id']}", tok)[2])
        assert any(m["target"] == "2027-03-12" for m in v["milestones"])
        csv = (TOOL / "templates" / "tasks_template.csv").read_text(encoding="utf-8")
        im = _j(_req(p, "/api/import", tok, "POST", {"filename": "my plan.csv", "content": csv})[2])
        assert im["tasks"] == 7
        assert _req(p, "/api/import", tok, "POST", {"filename": "x.csv", "content": "id,name,predecessors\nA,a,B\n"})[0] == 400
        ex = _j(_req(p, "/api/export/kestrel-portal/xml", tok, "POST", {})[2])
        code, hdrs, raw = _req(p, ex["url"])
        assert code == 200 and raw.startswith(b"<?xml") and "attachment" in hdrs.get("Content-Disposition", "")
        assert _req(p, "/api/export/kestrel-portal/pdf", tok, "POST", {})[0] == 400

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    return [
        ("Server starts on 127.0.0.1 with a session token", start),
        ("Token required (401), foreign Host rejected (421), secrets never returned", token_and_host),
        ("Only exports and templates are served as files; page has a CSP", confinement),
        ("GET /api/plan matches the contract", plan_contract),
        ("What-if moves dates, rejects loops and junk; commit applies it", whatif_and_commit),
        ("Ask (saved + computed what-if), plan from brief, CSV import, XML export", ask_generate_import_export),
        ("Server stops cleanly", stop),
    ]


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo_subprocess():
        env = offline_env()
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        st["proc"], st["env"] = proc, env
        url, end = "", time.monotonic() + 120
        while time.monotonic() < end and not url:
            line = proc.stdout.readline()
            if line.startswith("http://127.0.0.1:") and "#t=" in line:
                url = line.strip()
        assert url, "the server never printed its link on its own line"
        st["port"], st["tok"] = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
        status = _j(_req(st["port"], "/api/status", st["tok"])[2])
        st["status"] = status
        assert status["demo"] and status["ai"] == "saved", status["ai"]

    def plans_and_status():
        rows = {r["id"]: r for r in st["status"]["projects"]}
        assert list(rows) == GOLDEN["plans"], list(rows)
        assert {k: rows[k]["status"] for k in rows} == GOLDEN["status"]
        lo, hi = GOLDEN["marigold_odds_range"]
        assert lo <= rows["marigold-replatform"]["odds"] <= hi and rows["tallis-extranet"]["odds"] >= GOLDEN["tallis_odds_min"]

    def kestrel_numbers():
        v = _j(_req(st["port"], "/api/plan/kestrel-portal", st["tok"])[2])
        assert v["critical_path"] == GOLDEN["kestrel_critical_path"], v["critical_path"]
        g = next(m for m in v["milestones"] if m["id"] == "T30")
        lo, hi = GOLDEN["kestrel_golive_odds_range"]
        assert g["planned"] == GOLDEN["kestrel_planned_golive"] and g["p85"] == GOLDEN["kestrel_golive_p85"] and lo <= g["odds"] <= hi, g
        assert v["suggestions"][0]["id"] == GOLDEN["kestrel_top_suggestion"]

    def saved_brief_and_latest():
        b = _j(_req(st["port"], "/api/brief/kestrel-portal", st["tok"])[2])
        assert b["mode"] == "saved" and "30%" in b["headline"], b
        latest = json.loads((Path(st["env"]["SCHEDULE_AI_OUTPUT_DIR"]) / "latest.json").read_text(encoding="utf-8"))
        assert len(latest["projects"]) == 3 and all(r["headline"] for r in latest["projects"]) and latest["injection_flags"] == []

    def demo_brief_builds_plan():
        out = _j(_req(st["port"], "/api/generate", st["tok"], "POST", {"brief": st["status"]["demo_brief"], "name": "Member app",
                                                                       "client": "Copperline Fitness", "start": "2026-11-16"})[2])
        assert out["mode"] == "saved" and out["tasks"] == 24, out
        v = _j(_req(st["port"], f"/api/plan/{out['id']}", st["tok"])[2])
        g = next(m for m in v["milestones"] if m["target"])
        assert g["target"] == "2027-04-30" and g["odds"] is not None

    def stops_on_ctrl_c():
        proc = st["proc"]
        proc.send_signal(signal.SIGINT)
        rest, _ = proc.communicate(timeout=30)
        assert proc.returncode == 0 and "Stopped." in rest, (proc.returncode, rest[-300:])

    def cleanup():
        proc = st.get("proc")
        if proc and proc.poll() is None:
            proc.kill()

    return [
        ("run.py --demo prints its link on its own line and serves saved AI", run_demo_subprocess),
        ("Three demo plans: Kestrel red, Marigold amber, Tallis green", plans_and_status),
        ("Kestrel: critical path, planned go-live, P85, odds and top recovery option", kestrel_numbers),
        ("Saved schedule brief served; output/latest.json written with headlines", saved_brief_and_latest),
        ("Demo brief -> saved Claude WBS -> scheduled plan with the brief's target date", demo_brief_builds_plan),
        ("Ctrl+C stops the server cleanly", stops_on_ctrl_c),
        ("No server left running", cleanup),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_schedule_ai", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_critical_path", "arguments": {"plan": "kestrel"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_milestones", "arguments": {"plan": "Marigold"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "what_if", "arguments": {"plan": "kestrel-portal", "task": "T13", "new_duration_days": 26}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_milestones", "arguments": {"plan": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_schedule_ai", "get_critical_path", "get_milestones", "what_if"}
        assert tools["get_critical_path"]["annotations"]["readOnlyHint"] is True and tools["run_schedule_ai"]["annotations"]["readOnlyHint"] is False

    def calls_work():
        run = st["by"][3]["result"]["structuredContent"]
        assert [p["status"] for p in run["plans"]] == ["red", "amber", "green"] and run["ai"] == "saved"
        cp = st["by"][4]["result"]["structuredContent"]
        assert [x["id"] for x in cp["critical_path"]] == GOLDEN["kestrel_critical_path"]
        ms = st["by"][5]["result"]["structuredContent"]
        assert any(m["id"] == "T23" and m["target"] == "2027-01-15" for m in ms["milestones"])
        wi = st["by"][6]["result"]["structuredContent"]
        assert wi["working_days_gained"] == -6.5 and wi["planned_finish"] == "2027-02-12", wi

    def errors():
        assert st["by"][7]["result"]["isError"] is True and st["by"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("run_schedule_ai, get_critical_path, get_milestones and what_if work on the demo", calls_work),
        ("Unknown plans and methods return proper errors", errors),
    ]


# ----------------------------------------------------------------------------- runner


def run_suite(name: str, items) -> List[Tuple[str, str, bool, str]]:
    rows = []
    for title, fn in items:
        try:
            fn()
            rows.append((name, title, True, ""))
        except Exception as exc:
            rows.append((name, title, False, f"{type(exc).__name__}: {exc}"[:300]))
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("cpm", cpm_checks())
    rows += run_suite("guards", guard_checks())
    rows += run_suite("release", release_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Schedule AI", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
             "| Suite | Check | Result |", "|---|---|---|"]
    for suite, title, ok, err in rows:
        lines.append(f"| {suite} | {title} | {'pass' if ok else 'FAIL: ' + err.replace('|', '/')} |")
    (EVALS / "scorecard.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    if not args.quiet:
        for suite, title, ok, err in rows:
            print(f"  {'PASS' if ok else 'FAIL'}  [{suite}] {title}" + ("" if ok else f"\n        {err}"))
        print(f"\n  {passed}/{len(rows)} passed. Scorecard: evals/scorecard.md")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
