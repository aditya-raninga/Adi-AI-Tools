#!/usr/bin/env python3
"""Evals for Capacity Guardian.

    python3 evals/run_evals.py           offline suites (free, under a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim, shared)
  model    the grid (capacity, holidays, time off, clashes), alerts, the min-cost-flow rebalance (optimal on a small case,
           respects roles, flexibility and the smallest move), applying moves to bookings, CSV import, the Float reader
  guards   adversarial Claude answers: invented numbers, dates, moves and people; prompt injection in Float notes; repair loop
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
from guardian import ai, model, rebalance as rb, server as srv, sources  # noqa: E402
from guardian.app import GuardianApp  # noqa: E402
from guardian.claude_engine import Engine  # noqa: E402
from guardian.config import FIXTURES, MODEL_PRICES  # noqa: E402
from guardian.first_run import TEST_NO_KEY_ENV  # noqa: E402

PACKAGE = "guardian"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="capacity-guardian-evals-")


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["CAPACITY_GUARDIAN_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    env["CAPACITY_GUARDIAN_DATA_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def demo(client=None, no_ai: bool = False) -> GuardianApp:
    return GuardianApp(demo=True, env={}, no_ai=no_ai, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=client)


def small_team(**kw) -> model.Team:
    d = {"people": [{"id": "a", "name": "Ann Lee", "role": "Dev", "weekly_hours": 40}, {"id": "b", "name": "Bo Kim", "role": "Dev", "weekly_hours": 40},
                    {"id": "c", "name": "Cy Ray", "role": "Design", "weekly_hours": 40, "skills": ["Dev"]}],
         "projects": [{"id": "p", "name": "P"}, {"id": "q", "name": "Q", "flexible": True}],
         "allocations": [{"id": "a1", "person": "a", "project": "p", "start": "2027-01-04", "end": "2027-01-08", "hours_per_day": 10},
                         {"id": "a2", "person": "b", "project": "p", "start": "2027-01-04", "end": "2027-01-08", "hours_per_day": 6}]}
    d.update(kw)
    return model.team_from_dict(d)


# ----------------------------------------------------------------------------- model


def model_checks() -> List[Tuple[str, Callable[[], None]]]:
    def capacity_holidays_time_off():
        t = small_team(holidays=["2027-01-06"], time_off=[{"id": "o1", "person": "b", "start": "2027-01-07", "end": "2027-01-07"}])
        g = model.build_grid(t, date(2027, 1, 5), 2)
        a, b = g.cells["a"][0], g.cells["b"][0]
        assert g.weeks[0] == date(2027, 1, 4) and a.capacity == 32 and a.booked == 40, (a.capacity, a.booked)  # holiday skipped in both
        assert b.capacity == 24 and b.booked == 24 and b.conflict_hours == 6 and "Leave" in b.off_reasons, b

    def alerts_found():
        t = small_team()
        g = model.build_grid(t, date(2027, 1, 4), 4)
        al = model.alerts(t, g, 100, 50)
        over = [x for x in al if x["kind"] == "overload"]
        assert len(over) == 1 and over[0]["person"] == "a" and over[0]["excess_hours"] == 10, al

    def flow_is_optimal_and_respects_roles():
        t = small_team()
        g = model.build_grid(t, date(2027, 1, 4), 2)
        moves, after = rb.rebalance(t, g, 100, 2)
        assert [(m["kind"], m["to"], m["hours"]) for m in moves] == [("reassign", "b", 10.0)], moves  # Bo is on P already: cheapest
        assert rb.overload_hours(after, 100) == 0
        t2 = small_team(allocations=[{"id": "a1", "person": "a", "project": "p", "start": "2027-01-04", "end": "2027-01-08", "hours_per_day": 10},
                                     {"id": "a2", "person": "b", "project": "q", "start": "2027-01-04", "end": "2027-01-08", "hours_per_day": 8}])
        moves, _ = rb.rebalance(t2, model.build_grid(t2, date(2027, 1, 4), 2), 100, 2)
        assert [(m["kind"], m["to"]) for m in moves] == [("reassign", "c")], moves  # Cy covers Dev as a second skill

    def delay_only_flexible_and_min_move():
        t = small_team(people=[{"id": "a", "name": "Ann Lee", "role": "Dev"}],
                       allocations=[{"id": "a1", "person": "a", "project": "q", "start": "2027-01-04", "end": "2027-01-08", "hours_per_day": 10}])
        moves, _ = rb.rebalance(t, model.build_grid(t, date(2027, 1, 4), 3), 100, 2)
        assert moves[0]["kind"] == "delay" and moves[0]["to_week"] == "2027-01-11", moves
        t.projects[1].flexible = False
        moves, _ = rb.rebalance(t, model.build_grid(t, date(2027, 1, 4), 3), 100, 2)
        assert [m["kind"] for m in moves] == ["help"], moves
        moves, _ = rb.rebalance(t, model.build_grid(t, date(2027, 1, 4), 3), 100, 12)
        assert moves == [], "an overload smaller than the smallest move is not worth a move"

    def applying_moves_changes_bookings():
        app = demo(no_ai=True)
        before = app.analysis()["before_over"]
        app.accept(["M1", "M2", "M3"])
        g = app.analysis()["grid"]
        mei = g.cells["mei-tanaka"][g.weeks.index(date(2026, 11, 16))]
        assert mei.by_project["harbor"] == 5 and app.analysis()["before_over"] < before, mei.by_project
        app.undo_last()
        assert app.analysis()["before_over"] == before

    def csv_import():
        t = small_team()
        n, notes = sources.import_csv(t, "people", (TOOL / "templates" / "people_template.csv").read_text(encoding="utf-8"))
        assert n == 2 and t.find_person("Alex Morgan").role == "Design"
        n, notes = sources.import_csv(t, "allocations", (TOOL / "templates" / "allocations_template.csv").read_text(encoding="utf-8"))
        assert n == 2 and any("New project" in x for x in notes) and model.check_team(t) == []
        n, notes = sources.import_csv(t, "time_off", "person,start,end\nNobody,2027-01-04,2027-01-05\n")
        assert n == 0 and "unknown person" in notes[0]
        try:
            sources.import_csv(t, "people", "who,what\nx,y\n")
            raise AssertionError("bad CSV accepted")
        except ValueError:
            pass

    def demo_ignores_configured_key():
        from unittest.mock import patch
        with patch("guardian.app.anthropic_installed", return_value=True), patch("guardian.app.Engine") as engine:
            app = GuardianApp(demo=True, env={"ANTHROPIC_API_KEY": "configured-test-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert app.ai_mode() == "saved" and app.engine is None
            app.brief()
            app.ask("Who is overloaded?")
            engine.assert_not_called()

    def applied_move_avoids_leave():
        t = small_team(time_off=[{"id": "o1", "person": "b", "start": "2027-01-06", "end": "2027-01-06"}])
        t.allocations = [a for a in t.allocations if a.person == "a"]
        before = model.build_grid(t, date(2027, 1, 4), 2)
        moves, preview = rb.rebalance(t, before, 100, 2)
        for m in moves:
            if m["kind"] == "reassign":
                model.apply_adjustment(t, m["person"], m["project"], model.pdate(m["week"]), -m["hours"])
                model.apply_adjustment(t, m["to"], m["project"], model.pdate(m["week"]), m["hours"])
        after = model.build_grid(t, date(2027, 1, 4), 2)
        assert after.cells["b"][0].conflict_hours == 0
        assert after.cells["b"][0].booked == preview.cells["b"][0].booked == 10

    def float_reader():
        fx = json.loads((FIXTURES / "float_api.json").read_text(encoding="utf-8"))
        t = sources.float_team(fx["people"], fx["projects"], fx["tasks"], fx["timeoffs"])
        demo_team = model.team_from_dict(json.loads((TOOL / "demo_data" / "team.json").read_text(encoding="utf-8")))
        assert len(t.people) == 14 and len(t.allocations) == len(demo_team.allocations) and len(t.time_off) == len(demo_team.time_off)
        arjun = t.find_person("Arjun Mehta")
        assert arjun.weekly_hours == 24 and t.project("kestrel-logistics") is None and t.project("tracking-portal").priority == "high"
        assert any(a.tentative for a in t.allocations) and model.check_team(t) == []

    return [
        ("Demo ignores configured live API keys", demo_ignores_configured_key),
        ("Applied rebalance avoids recipient leave and matches preview", applied_move_avoids_leave),
        ("Capacity skips holidays and time off; bookings on days off are counted as clashes", capacity_holidays_time_off),
        ("Overload alert with the right person and hours", alerts_found),
        ("Min-cost flow picks the cheapest receiver and uses second skills", flow_is_optimal_and_respects_roles),
        ("Delays only flexible work; smallest-move rule respected; otherwise outside help", delay_only_flexible_and_min_move),
        ("Accepting moves rewrites bookings; undo restores them", applying_moves_changes_bookings),
        ("CSV import of people, bookings and time off, with unknown names reported", csv_import),
        ("Float API shapes become the same team as the demo", float_reader),
    ]


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    base = demo()

    def good() -> dict:
        return json.loads(json.dumps(base.saved["brief"]))

    def problems(raw):
        return ai.brief_problems(raw, base.analysis()["moves"], ai.Facts(base.prompt()))

    def baseline():
        assert problems(good()) == [], problems(good())

    def invented_number():
        raw = good()
        raw["summary"] = "Tom is at 187% next week."
        assert any('"187"' in x for x in problems(raw))

    def invented_date():
        raw = good()
        raw["moves"][0]["message"] = "Hi Arjun, can you help on Feb 19?"
        assert any("Feb 19" in x for x in problems(raw))

    def invented_move():
        raw = good()
        raw["moves"][0]["move_id"] = "M99"
        raw["headline"] = "Apply M77 first."
        p = problems(raw)
        assert any("M99" in x for x in p) and any("M77" in x for x in p), p

    def ask_unknown_person():
        p = ai.ask_problems({"answer": "Ask Zed.", "people": ["Zed Quinn"]}, base.team, ai.Facts(base.prompt()))
        assert p == ["Zed Quinn is not on the team."], p

    def float_injection_flagged():
        app = demo()
        app.import_float()
        flags = app.guard.injection_flags
        assert len(flags) == GOLDEN["float_injection_flags"] and any("ignore previous instructions" in f[1].lower() for f in flags), flags
        prompt = app.prompt()
        assert prompt.index("<untrusted_data") < prompt.index("ignore previous instructions")

    def repair_loop():
        bad = good()
        bad["headline"] = "Everyone is at 250%."
        fake = FakeClaude([text_reply(bad), text_reply(good())])
        app = demo(client=fake)
        out = app.brief()
        assert out["mode"] == "claude" and out["headline"] == good()["headline"], out["headline"]
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"] and "250" in fake.requests[1]["messages"][2]["content"]

    def still_wrong_falls_back():
        bad = good()
        bad["moves"][0]["move_id"] = "M404"
        app = demo(client=FakeClaude([text_reply(bad), text_reply(bad)]))
        out = app.brief()
        assert out["mode"] == "rules" and "does not support" in out["note"], out

    def ask_agent_with_tools():
        fake = FakeClaude([tool_reply([("t1", "find_spare", {"role": "Development", "week": "2026-11-23"})]),
                           text_reply({"answer": "Jonah Reyes has 15 spare hours in the week of Nov 23.", "people": ["Jonah Reyes"]})])
        app = demo(client=fake)
        out = app.ask("Who can help Tom?")
        assert out["mode"] == "claude" and out["people"] == ["Jonah Reyes"], out
        assert fake.requests[0]["tools"][0]["strict"] is True and "<untrusted_data" in fake.requests[0]["messages"][0]["content"]

    return [
        ("Saved demo brief passes the same checks as a live answer", baseline),
        ("Invented percentage is caught", invented_number),
        ("Invented date in a draft message is caught", invented_date),
        ("Moves the optimiser did not choose are caught", invented_move),
        ("Ask: someone not on the team is caught", ask_unknown_person),
        ("Prompt injection in a Float booking note is flagged and fenced", float_injection_flagged),
        ("Repair loop: failed check sent back with reasons, fixed answer kept", repair_loop),
        ("Still wrong after repair: computed summary shown with a note", still_wrong_falls_back),
        ("Ask agent: strict read-only tools, result numbers accepted", ask_agent_with_tools),
    ]


# ----------------------------------------------------------------------------- server + golden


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
        app = GuardianApp(demo=True, env={"FLOAT_API_TOKEN": "NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token)
        assert _req(s.port, "/api/status", s.token)[0] == 200

    def token_and_host():
        p, tok = st["port"], st["tok"]
        assert _req(p, "/api/board")[0] == 401 and _req(p, "/api/board", "x")[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", tok, host=host)[0] == 421
        assert "NEVER-RETURNED" not in _req(p, "/api/status", tok)[2].decode()
        for bad in ("/exports/../latest.json", "/templates/../run.py", "/.env", "/guardian/app.py"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/people_template.csv")[0] == 200

    def board_contract():
        b = _j(_req(st["port"], "/api/board", st["tok"])[2])
        for k in ("weeks", "people", "projects", "allocations", "time_off", "alerts", "demand", "rebalance", "can_undo"):
            assert k in b, k
        c = b["people"][0]["cells"][0]
        for k in ("capacity", "booked", "pct", "by_project", "off", "conflict", "after_pct"):
            assert k in c, k

    def booking_edit_cycle():
        p, tok = st["port"], st["tok"]
        r = _j(_req(p, "/api/allocation", tok, "POST", {"person": "rosa-vidal", "project": "copperline", "start": "2026-12-07", "end": "2026-12-18",
                                                         "hours_per_day": 6, "tentative": True})[2])
        b = _j(_req(p, "/api/board", tok)[2])
        rosa = next(x for x in b["people"] if x["id"] == "rosa-vidal")
        assert rosa["cells"][4]["by_project"].get("copperline") == 30 and b["can_undo"]
        assert _req(p, "/api/allocation", tok, "POST", {"person": "nobody", "project": "kestrel", "start": "2026-12-07", "end": "2026-12-08", "hours_per_day": 4})[0] == 400
        assert _req(p, "/api/allocation", tok, "POST", {"person": "rosa-vidal", "project": "kestrel", "start": "2026-12-07", "end": "2026-12-08", "hours_per_day": 40})[0] == 400
        assert _j(_req(p, f"/api/allocation/{r['id']}/delete", tok, "POST", {})[2])["ok"]
        assert _req(p, "/api/allocation/zzz/delete", tok, "POST", {})[0] == 404
        assert _j(_req(p, "/api/timeoff", tok, "POST", {"person": "jonah-reyes", "start": "2026-11-23", "end": "2026-11-24"})[2])["ok"]
        assert _j(_req(p, "/api/undo", tok, "POST", {})[2])["ok"]

    def accept_ask_import_export():
        p, tok = st["port"], st["tok"]
        assert _j(_req(p, "/api/accept", tok, "POST", {"moves": ["M1"]})[2])["applied"] == 1
        assert _req(p, "/api/accept", tok, "POST", {"moves": ["M999"]})[0] == 400
        _req(p, "/api/undo", tok, "POST", {})
        a = _j(_req(p, "/api/ask", tok, "POST", {"question": "Who has development capacity the week of Nov 23?"})[2])
        assert a["mode"] == "saved" and "Jonah Reyes" in a["people"]
        a = _j(_req(p, "/api/ask", tok, "POST", {"question": "who has QA room the week of Nov 30?"})[2])
        assert a["mode"] == "rules" and a["people"][0] in ("Owen Price", "Nadia Rahman", "Lena Fischer"), a
        im = _j(_req(p, "/api/import", tok, "POST", {"kind": "time_off", "content": "person,start,end,reason\nKai Brennan,2026-12-07,2026-12-11,Leave\n"})[2])
        assert im["added"] == 1
        assert _req(p, "/api/import", tok, "POST", {"kind": "nope", "content": "x"})[0] == 400
        ex = _j(_req(p, "/api/export", tok, "POST", {})[2])
        code, hdrs, raw = _req(p, ex["url"])
        assert code == 200 and raw.startswith(b"person,role,project") and "attachment" in hdrs.get("Content-Disposition", "")

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    return [
        ("Server starts on 127.0.0.1 with a session token", start),
        ("Token (401), Host (421), no secrets, file confinement", token_and_host),
        ("GET /api/board matches the contract", board_contract),
        ("Booking add, validation, delete, time off, undo", booking_edit_cycle),
        ("Accept moves, Ask (saved + computed), CSV import, CSV export", accept_ask_import_export),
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

    def team_and_alerts():
        b = st["b"]
        assert len(b["people"]) == GOLDEN["people"] and len(b["projects"]) == GOLDEN["projects"]
        names = {p["id"]: p["name"] for p in b["people"]}
        over = [names[a["person"]] for a in b["alerts"] if a["kind"] == "overload"]
        assert over == GOLDEN["overloaded"], over
        tom = next(p for p in b["people"] if p["name"] == "Tom Ellery")
        i = [w["start"] for w in b["weeks"]].index(GOLDEN["tom_peak_week"])
        assert tom["cells"][i]["pct"] == GOLDEN["tom_peak_pct"], tom["cells"][i]

    def rebalance_numbers():
        r = st["b"]["rebalance"]
        assert (r["before_over"], r["after_over"], len(r["moves"])) == (GOLDEN["over_before"], GOLDEN["over_after"], GOLDEN["moves"]), r["before_over"]
        assert sum(1 for m in r["moves"] if m["kind"] == "help") == GOLDEN["help_moves"]
        first = {k: r["moves"][0][k] for k in GOLDEN["first_move"]}
        assert first == GOLDEN["first_move"], first

    def brief_and_latest():
        b = _j(_req(st["port"], "/api/brief", st["tok"])[2])
        assert b["mode"] == "saved" and "157" in b["headline"]
        latest = json.loads((Path(st["env"]["CAPACITY_GUARDIAN_OUTPUT_DIR"]) / "latest.json").read_text(encoding="utf-8"))
        assert latest["overload_hours_after"] == GOLDEN["over_after"] and latest["headline"] and latest["injection_flags"] == []

    def apply_all_clears_overloads():
        ids = [m["id"] for m in st["b"]["rebalance"]["moves"] if m["kind"] != "help"]
        _req(st["port"], "/api/accept", st["tok"], "POST", {"moves": ids})
        b = _j(_req(st["port"], "/api/board", st["tok"])[2])
        assert b["rebalance"]["before_over"] <= GOLDEN["over_after"] + 0.5, b["rebalance"]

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
        ("Demo team: the expected six people are over capacity; Tom peaks at 141%", team_and_alerts),
        ("Rebalance: 157 hours over the limit down to 21, 18 moves, first move as expected", rebalance_numbers),
        ("Saved brief served; output/latest.json written", brief_and_latest),
        ("Applying every move leaves only the outside-help hours", apply_all_clears_overloads),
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
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_capacity_guardian", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_alerts", "arguments": {"kind": "overload"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_person", "arguments": {"name": "tom"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_rebalance_moves", "arguments": {"person": "Sam"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_person", "arguments": {"name": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_capacity_guardian", "get_alerts", "get_person", "get_rebalance_moves"}
        assert tools["get_alerts"]["annotations"]["readOnlyHint"] is True and tools["run_capacity_guardian"]["annotations"]["readOnlyHint"] is False

    def calls():
        run = st["by"][3]["result"]["structuredContent"]
        assert run["overload_hours_before"] == GOLDEN["over_before"] and run["ai"] == "saved" and len(run["overloaded_people"]) == 6
        assert len(st["by"][4]["result"]["structuredContent"]["alerts"]) == 6
        tom = st["by"][5]["result"]["structuredContent"]
        assert tom["name"] == "Tom Ellery" and max(w["utilisation_pct"] for w in tom["weeks"]) == GOLDEN["tom_peak_pct"]
        assert all("Sam" in (m["person_name"] + m["to_name"]) for m in st["by"][6]["result"]["structuredContent"]["moves"])

    def errors():
        assert st["by"][7]["result"]["isError"] is True and st["by"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("run_capacity_guardian, get_alerts, get_person, get_rebalance_moves work on the demo", calls),
        ("Unknown people and methods return proper errors", errors),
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
    rows += run_suite("model", model_checks())
    rows += run_suite("guards", guard_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Capacity Guardian", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
