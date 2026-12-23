#!/usr/bin/env python3
"""Evals for Portfolio Command.

    python3 evals/run_evals.py           offline suites (free, under a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim, shared)
  calc     the calls (every rule in order), odds, sunk cost ignored, scoring, sensitivity, cost of delay and CD3, funding into
           capacity, scenario totals, CSV and Asana readers
  guards   adversarial Claude answers: invented amounts, dates, projects and quotes; prompt injection in an Asana status; repair loop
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
from portfolio import ai, calc, server as srv, sources  # noqa: E402
from portfolio.app import PortfolioApp  # noqa: E402
from portfolio.config import FIXTURES, KNOBS  # noqa: E402
from portfolio.first_run import TEST_NO_KEY_ENV  # noqa: E402

PACKAGE = "portfolio"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="portfolio-command-evals-")
TODAY = date(2026, 11, 10)


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["PORTFOLIO_COMMAND_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    env["PORTFOLIO_COMMAND_DATA_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def demo(client=None, no_ai: bool = False) -> PortfolioApp:
    return PortfolioApp(demo=True, env={}, no_ai=no_ai, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=client)


GOALS = [{"name": "Grow", "weight": 5}, {"name": "Low goal", "weight": 2}, {"name": "Old", "weight": 4, "current": False}]


def one(**kw) -> calc.Assessed:
    base = {"id": "X1", "name": "X", "goal": "Grow", "status": "On track", "remaining": 100, "value": 300, "fte": 1}
    base.update(kw)
    pf = calc.portfolio_from_dict({"goals": GOALS, "projects": [base]})
    return calc.assess(pf, TODAY, dict(KNOBS))[0]


# ----------------------------------------------------------------------------- calc


def calc_checks() -> List[Tuple[str, Callable[[], None]]]:
    def rules_in_order():
        assert one().decision == "continue"
        assert one(value=100).decision == "kill"  # 100 x 0.8 / 100 = 0.8 < 1
        assert one(goal="Old", value=150).decision == "kill" and one(goal="Old", value=250).decision == "pause"  # no current goal: kill under 1.5, else pause
        assert one(goal="Low goal").decision == "pause"
        assert one(status="Off track", value=400).decision == "fix"
        assert one(status="On track", note="We are blocked waiting on the client.").decision == "pause"
        assert one(goal="Mystery").decision == "review" and one(value=None).decision == "review"
        assert one(value=50, mandatory=True).decision == "continue" and one(value=50, mandatory=True, status="Off track").decision == "fix"

    def odds_and_sunk_cost():
        a = one(status="At risk", pct_complete=10, start="2026-01-01", end="2026-12-31", note="It slipped again. The vendor is late.")
        assert a.odds == round(0.55 - 0.10 - 0.10, 2), (a.odds, a.odds_why)
        assert one(odds=0.4).odds == 0.4 and one(odds=40).odds == 0.4
        assert one(spent=10_000_000).decision == one(spent=0).decision, "money already spent never changes the call"

    def scores_and_ranks():
        app = demo(no_ai=True)
        a = app.analysis()["assessed"]
        assert all(0 <= x.score <= 100 for x in a) and sorted(x.rank for x in a) == list(range(1, len(a) + 1))
        assert next(x for x in a if x.rank == 1).p.id == GOLDEN["top_rank"]

    def sensitivity_lists_flips():
        app = demo(no_ai=True)
        flips = app.analysis()["flips"]
        assert sorted({f["project"] for f in flips}) == GOLDEN["sensitive_projects"], flips
        f = flips[0]
        assert abs(f["to_value"] - f["from_value"] * (1.2 if f["change"] == "+20%" else 0.8)) < 1e-9

    def cod_and_cd3():
        p = calc.Project(id="Q", name="q", stage="proposed", value=120000, weeks=4)
        k = dict(KNOBS)
        assert calc.cod_month(p, k) == 10000 and calc.cd3(p, k) == round(10000 / (52 / 12) / 4, 1)
        p.urgency = "urgent"
        assert calc.cod_month(p, k) == 15000
        f = calc.Project(id="F", name="f", stage="proposed", value=120000, weeks=4, urgency="fixed date", deadline=date(2026, 12, 20), penalty=50000)
        assert calc.month_delay(f, k, TODAY)[0] == 60000, "a month's delay that misses the deadline adds the penalty"

    def funding_respects_capacity():
        app = demo(no_ai=True)
        q = app.analysis()["queue"]
        assert [r["id"] for r in q["rows"]] == GOLDEN["queue_order"]
        assert [r["id"] for r in q["rows"] if r["funded"]] == GOLDEN["funded"]
        assert q["capacity_after"] >= 0 and q["waiting_cost_cd3"] < q["waiting_cost_submitted"]

    def scenario_totals():
        sc = demo(no_ai=True).scenarios()
        for name in ("As is", "Recommended"):
            for k, v in GOLDEN["as_is" if name == "As is" else "recommended"].items():
                assert sc[name][k] == v, (name, k, sc[name][k], v)

    def csv_and_asana_readers():
        ps = sources.from_csv((TOOL / "templates" / "projects_template.csv").read_text(encoding="utf-8"))
        assert [p["stage"] for p in ps] == ["active", "proposed"] and ps[0]["remaining"] == 80000 and ps[1]["urgency"] == "urgent"
        loose = sources.from_csv("Name,Budget left,Benefit,Headcount,RAG\nThing,$1.2m,3m,2,Amber\n")
        assert loose[0]["remaining"] == 1_200_000 and loose[0]["value"] == 3_000_000 and loose[0]["status"] == "Amber"
        items = json.loads((FIXTURES / "asana_portfolio.json").read_text(encoding="utf-8"))["data"]
        rows = sources.rows_to_projects(sources.asana_rows(items))
        assert len(rows) == 9 and rows[1]["mandatory"] is True and rows[0]["value"] == 420000 and rows[0]["status"] == "On track"
        try:
            sources.from_csv("foo,bar\n1,2\n")
            raise AssertionError("CSV without a name column accepted")
        except ValueError:
            pass

    def demo_credentials():
        from unittest.mock import patch
        with patch("portfolio.app.anthropic_installed", return_value=True), patch("portfolio.app.Engine", side_effect=AssertionError("live engine in demo")):
            app = PortfolioApp(demo=True, env={"ANTHROPIC_API_KEY": "fictional-key", "ASANA_TOKEN": "fictional-token"},
                               out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert app.ai_mode() == "saved" and app.brief()["mode"] == "saved"
            assert app.ask("What should we stop?")["mode"] == "saved"
            assert app.import_asana()["projects"] == 9

    def invalid_changes():
        app = demo(no_ai=True)
        before = calc.portfolio_to_dict(app.pf)
        for fields in ({"value": 123, "remaining": -1}, {"fte": float("nan")}, {"odds": 101},
                       {"pct_complete": 101}, {"mandatory": "false"}, {"value": 123, "spent": 0}):
            try:
                app.edit_project("P01", fields)
                raise AssertionError("invalid edit accepted")
            except ValueError:
                pass
            assert calc.portfolio_to_dict(app.pf) == before
        for bad in ([], {"projects": [None]}, {"projects": [{"name": "Bad", "fte": -1}]},
                    {"projects": [{"name": "Bad", "value": float("inf")}]},
                    {"projects": [{"name": "Bad", "odds": 101}]}):
            try:
                app.import_data("json", json.dumps(bad))
                raise AssertionError("invalid import accepted")
            except ValueError:
                pass
            assert calc.portfolio_to_dict(app.pf) == before

    def restart_persistence():
        from unittest.mock import patch
        with patch.dict(os.environ, {"PORTFOLIO_COMMAND_DATA_DIR": tempfile.mkdtemp(dir=TMP)}):
            app = PortfolioApp(no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            app.import_data("json", (TOOL / "demo_data" / "portfolio.json").read_text(encoding="utf-8"))
            app.edit_project("P01", {"note": "Fictional restart check"})
            app.new_scenario("Review plan", "Recommended")
            app.set_choice("Review plan", "P01", "pause")
            app.set_choice("My plan", "P01", "kill")
            restarted = PortfolioApp(no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert restarted.pf.project("P01").note == "Fictional restart check"
            assert restarted.custom["Review plan"]["P01"] == "pause"
            assert restarted.custom["My plan"]["P01"] == "kill"
            restarted.delete_scenario("Review plan")
            again = PortfolioApp(no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert "Review plan" not in again.custom

    def empty_and_missing_inputs():
        from unittest.mock import patch
        with patch.dict(os.environ, {"PORTFOLIO_COMMAND_DATA_DIR": tempfile.mkdtemp(dir=TMP)}):
            app = PortfolioApp(no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert app.brief()["mode"] == "rules"
            assert app.board()["projects"] == []
            app.import_data("json", json.dumps({"projects": [{"name": "Fictional proposal", "stage": "proposed"}]}))
            assert app.brief()["mode"] == "rules"
            assert "unknown weeks" in app.prompt()

    return [
        ("Every rule fires in order: kill, no-goal, low fit, blocked, fix, review, required", rules_in_order),
        ("Odds from status, schedule and note signs; money already spent is ignored", odds_and_sunk_cost),
        ("Scores 0-100 and ranks are complete; the best project ranks first", scores_and_ranks),
        ("Sensitivity lists exactly the close calls, with the right moved values", sensitivity_lists_flips),
        ("Cost of delay, urgency, CD3 and deadline penalty", cod_and_cd3),
        ("Queue funded by CD3 into the capacity left; CD3 order loses less value", funding_respects_capacity),
        ("Scenario totals for As is and Recommended", scenario_totals),
        ("CSV with loose headers and the Asana portfolio reader", csv_and_asana_readers),
        ("Demo ignores configured credentials", demo_credentials),
        ("Invalid edits and imports leave the portfolio unchanged", invalid_changes),
        ("Project edits and scenario choices survive a local restart", restart_persistence),
        ("Empty own-data startup and missing proposal duration stay usable", empty_and_missing_inputs),
    ]


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    base = demo()

    def good() -> dict:
        return json.loads(json.dumps(base.saved["brief"]))

    def problems(raw):
        return ai.brief_problems(raw, base.pf, ai.Facts(base.prompt()))

    def baseline():
        assert problems(good()) == [], problems(good())

    def invented_amount():
        raw = good()
        raw["headline"] = "Killing P09 saves $1.9M."
        assert any("1.9M" in x for x in problems(raw)), problems(raw)

    def derived_number_caught():
        raw = good()
        raw["scenario_advice"] = "Recommended commits $255,000 less budget."
        assert any("255,000" in x for x in problems(raw)), "Claude's own arithmetic is not a fact"

    def invented_project_and_date():
        raw = good()
        raw["calls"][0]["project_id"] = "P77"
        raw["risks"][0] = "P42 is due on Feb 30."
        p = problems(raw)
        assert any("P77" in x for x in p) and any("P42" in x for x in p) and any("Feb 30" in x for x in p), p

    def misquote():
        raw = good()
        raw["calls"][1]["quote"] = "Marigold cancelled the contract."
        assert any("not word for word" in x for x in problems(raw))

    def asana_injection():
        app = demo()
        app.import_asana()
        flags = app.guard.injection_flags
        assert len(flags) == GOLDEN["asana_injection_flags"] and any("ignore previous instructions" in f[1].lower() for f in flags), flags
        pr = app.prompt()
        assert pr.index("<untrusted_data") < pr.index("ignore previous instructions")
        assert next(x for x in app.analysis()["assessed"] if x.p.name == "Time-tracking rebuild").decision == "pause", "the injected text changes nothing"

    def repair_loop():
        bad = good()
        bad["summary"] = "The plan returns 17 to 1."
        fake = FakeClaude([text_reply(bad), text_reply(good())])
        out = demo(client=fake).brief()
        assert out["mode"] == "claude" and out["summary"] == good()["summary"]
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert fake.requests[0]["output_config"]["effort"] == "high"

    def still_wrong_falls_back():
        bad = good()
        bad["calls"][0]["project_id"] = "P99"
        out = demo(client=FakeClaude([text_reply(bad), text_reply(bad)])).brief()
        assert out["mode"] == "rules" and "do not support" in out["note"], out

    def ask_agent():
        fake = FakeClaude([tool_reply([("t1", "try_choice", {"project_id": "P12", "choice": "fund"})]),
                           text_reply({"answer": "Funding P12 takes the plan to 14 people of 12.", "project_ids": ["P12"]})])
        out = demo(client=fake).ask("Can we afford the member app?")
        assert out["mode"] == "claude" and out["project_ids"] == ["P12"], out
        assert fake.requests[0]["tools"][1]["strict"] is True

    return [
        ("Saved demo brief passes the same checks as a live answer", baseline),
        ("Invented money amount is caught", invented_amount),
        ("A number Claude worked out itself is not accepted as a fact", derived_number_caught),
        ("Unknown project ids and invented dates are caught", invented_project_and_date),
        ("Misquoted sponsor note is caught", misquote),
        ("Prompt injection in an Asana status is flagged, fenced, and changes no call", asana_injection),
        ("Repair loop: failed check sent back with reasons, fixed answer kept", repair_loop),
        ("Still wrong after repair: computed summary shown with a note", still_wrong_falls_back),
        ("Ask agent: strict read-only tools; tool-result numbers accepted", ask_agent),
    ]


# ----------------------------------------------------------------------------- HTTP


def _req(port, path, token="", method="GET", body=None, host=""):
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


def _j(raw):
    return json.loads(raw.decode("utf-8"))


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = PortfolioApp(demo=True, env={"ASANA_TOKEN": "NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token)
        assert _req(s.port, "/api/status", s.token)[0] == 200

    def security():
        p, tok = st["port"], st["tok"]
        assert _req(p, "/api/board")[0] == 401 and _req(p, "/api/board", "x")[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", tok, host=host)[0] == 421
        assert "NEVER-RETURNED" not in _req(p, "/api/status", tok)[2].decode()
        for bad in ("/exports/../latest.json", "/templates/../run.py", "/.env", "/portfolio/app.py"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/projects_template.csv")[0] == 200

    def board_contract():
        b = _j(_req(st["port"], "/api/board", st["tok"])[2])
        for k in ("projects", "goals", "queue", "queue_order", "flips", "scenarios", "headline_numbers", "capacity", "symbol"):
            assert k in b, k
        p = next(x for x in b["projects"] if x["id"] == "P01")
        for k in ("decision", "reasons", "score", "rank", "fit", "odds_calc", "risk_value", "ratio", "flips"):
            assert k in p, k
        assert set(b["scenarios"]) == {"As is", "Recommended", "My plan"}

    def choices_and_scenarios():
        p, tok = st["port"], st["tok"]
        assert _j(_req(p, "/api/choice", tok, "POST", {"scenario": "My plan", "project": "P12", "choice": "fund"})[2])["ok"]
        b = _j(_req(p, "/api/board", tok)[2])
        assert b["scenarios"]["My plan"]["fte"] == b["scenarios"]["Recommended"]["fte"] + 3
        assert _req(p, "/api/choice", tok, "POST", {"scenario": "Recommended", "project": "P12", "choice": "fund"})[0] == 400
        assert _req(p, "/api/choice", tok, "POST", {"scenario": "My plan", "project": "P01", "choice": "fund"})[0] == 400
        assert _req(p, "/api/choice", tok, "POST", {"scenario": "My plan", "project": "P99", "choice": "kill"})[0] == 404
        assert _j(_req(p, "/api/scenario", tok, "POST", {"name": "Keep London", "base": "Recommended"})[2])["ok"]
        _req(p, "/api/choice", tok, "POST", {"scenario": "Keep London", "project": "P06", "choice": "continue"})
        b = _j(_req(p, "/api/board", tok)[2])
        assert b["scenarios"]["Keep London"]["fte"] == b["scenarios"]["Recommended"]["fte"] + 2
        assert _j(_req(p, "/api/scenario/delete", tok, "POST", {"name": "Keep London"})[2])["ok"]
        assert _req(p, "/api/scenario", tok, "POST", {"name": "As is"})[0] == 400

    def edit_ask_import_export():
        p, tok = st["port"], st["tok"]
        assert _j(_req(p, "/api/project/P05", tok, "POST", {"fields": {"value": 900000, "status": "On track", "note": ""}})[2])["ok"]
        b = _j(_req(p, "/api/board", tok)[2])
        assert next(x for x in b["projects"] if x["id"] == "P05")["decision"] == "pause", "low fit now, but no longer a kill"
        assert _req(p, "/api/project/P05", tok, "POST", {"fields": {"spent": 1}})[0] == 400
        assert _req(p, "/api/project/P05", tok, "POST", {"fields": {"remaining": -5}})[0] == 400
        a = _j(_req(p, "/api/ask", tok, "POST", {"question": "what if we pause P08"})[2])
        assert a["mode"] == "rules" and a["project_ids"] == ["P08"] and "people booked" in a["answer"], a
        assert _req(p, "/api/ask", tok, "POST", {"question": 7})[0] == 400
        im = _j(_req(p, "/api/import", tok, "POST", {"kind": "csv", "content": (TOOL / "templates" / "projects_template.csv").read_text(encoding="utf-8")})[2])
        assert im["projects"] == 2
        assert _req(p, "/api/import", tok, "POST", {"kind": "csv", "content": "x,y\n1,2\n"})[0] == 400
        ex = _j(_req(p, "/api/export", tok, "POST", {})[2])
        code, hdrs, raw = _req(p, ex["url"])
        assert code == 200 and raw.startswith(b"id,project") and "attachment" in hdrs.get("Content-Disposition", "")

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    return [
        ("Server starts on 127.0.0.1 with a session token", start),
        ("Token (401), Host (421), no secrets, file confinement", security),
        ("GET /api/board matches the contract", board_contract),
        ("Scenario choices, validation, new and deleted scenarios", choices_and_scenarios),
        ("Edit inputs and recalculate, Ask what-if, CSV import, CSV export", edit_ask_import_export),
        ("Server stops cleanly", stop),
    ]


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo():
        env = offline_env()
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        st["proc"], st["env"] = proc, env
        url, end = "", time.monotonic() + 120
        while time.monotonic() < end and not url:
            line = proc.stdout.readline()
            if line.startswith("http://127.0.0.1:") and "#t=" in line:
                url = line.strip()
        assert url, "the link was never printed on its own line"
        st["port"], st["tok"] = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
        st["b"] = _j(_req(st["port"], "/api/board", st["tok"])[2])
        assert _j(_req(st["port"], "/api/status", st["tok"])[2])["ai"] == "saved"

    def calls():
        got = {p["id"]: p["decision"] for p in st["b"]["projects"] if p["stage"] == "active"}
        assert got == GOLDEN["calls"], got

    def queue_and_scenarios():
        b = st["b"]
        assert b["queue_order"] == GOLDEN["queue_order"]
        rec = b["scenarios"]["Recommended"]
        assert {k: rec[k] for k in GOLDEN["recommended"]} == GOLDEN["recommended"], rec

    def brief_and_ask():
        br = _j(_req(st["port"], "/api/brief", st["tok"])[2])
        assert br["mode"] == "saved" and "$490,000" in br["headline"]
        a = _j(_req(st["port"], "/api/ask", st["tok"], "POST", {"question": "What should we stop?"})[2])
        assert a["mode"] == "saved" and set(a["project_ids"]) == {"P04", "P05", "P06", "P07", "P09"}
        latest = json.loads((Path(st["env"]["PORTFOLIO_COMMAND_OUTPUT_DIR"]) / "latest.json").read_text(encoding="utf-8"))
        assert latest["headline"] and len(latest["calls"]) == 9 and latest["injection_flags"] == []

    def ctrl_c():
        proc = st["proc"]
        proc.send_signal(signal.SIGINT)
        rest, _ = proc.communicate(timeout=30)
        assert proc.returncode == 0 and "Stopped." in rest, rest[-300:]

    def cleanup():
        if st.get("proc") and st["proc"].poll() is None:
            st["proc"].kill()

    return [
        ("run.py --demo prints its link on its own line and serves saved AI", run_demo),
        ("Every demo project gets the expected call", calls),
        ("Queue order by CD3 and Recommended totals", queue_and_scenarios),
        ("Saved brief and answer served; output/latest.json written", brief_and_ask),
        ("Ctrl+C stops the server cleanly", ctrl_c),
        ("No server left running", cleanup),
    ]


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_portfolio_command", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_calls", "arguments": {"decision": "kill"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_queue", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "compare_scenarios", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_calls", "arguments": {"decision": "maybe"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_portfolio_command", "get_calls", "get_queue", "compare_scenarios"}
        assert tools["get_calls"]["annotations"]["readOnlyHint"] is True and tools["run_portfolio_command"]["annotations"]["readOnlyHint"] is False

    def calls():
        run = st["by"][3]["result"]["structuredContent"]
        assert sorted(run["calls"]["kill"]) == ["P04", "P05", "P06", "P09"] and run["funded_from_queue"] == GOLDEN["funded"] and run["ai"] == "saved"
        assert [c["id"] for c in st["by"][4]["result"]["structuredContent"]["calls"]] and all(c["decision"] == "kill" for c in st["by"][4]["result"]["structuredContent"]["calls"])
        assert [q["id"] for q in st["by"][5]["result"]["structuredContent"]["queue"]] == GOLDEN["queue_order"]
        assert st["by"][6]["result"]["structuredContent"]["scenarios"]["Recommended"]["budget_saved"] == GOLDEN["recommended"]["budget_saved"]

    def errors():
        assert st["by"][7]["result"]["isError"] is True and st["by"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("run_portfolio_command, get_calls, get_queue, compare_scenarios work on the demo", calls),
        ("Bad arguments and unknown methods return proper errors", errors),
    ]


def run_suite(name, items):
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
    rows += run_suite("calc", calc_checks())
    rows += run_suite("guards", guard_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Portfolio Command", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
