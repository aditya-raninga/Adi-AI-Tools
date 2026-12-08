#!/usr/bin/env python3
"""Evals for Team Planner.

    python3 evals/run_evals.py           offline suites (free, under a minute)

Suites
  engine      contract tests of the shared Claude engine against a scripted fake client
  guards      adversarial Claude answers: risks for on-track tasks, invented numbers and ids, moves to strangers, injected
              calendar text, quick-add with invented people or wrong effort; the repair loop and the rules fallback
  schedule    the scheduler: no overlaps, working hours, ASAP first, dependencies, not-before dates, chunk sizes, risk
              status, replan on slip, unscheduled work, determinism
  calendars   ICS parsing (time zones, recurrences, free/cancelled events), Google normaliser, PKCE, read-only checks
  server      the HTTP API: token, Host check, file confinement, bad inputs, run.py start and Ctrl+C
  golden      end-to-end demo regression through the HTTP API
  mcp         a full MCP stdio session against mcp_server.py
  setup       first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders, never the tool's own output or my_data.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

TMP = tempfile.mkdtemp(prefix="planner-evals-")
os.environ["PLANNER_OUTPUT_DIR"] = str(Path(TMP) / "out")
os.environ["PLANNER_DATA_DIR"] = str(Path(TMP) / "data")

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply  # noqa: E402
from planner import ai, calendars, schedule, server as srv  # noqa: E402
from planner.app import Planner  # noqa: E402
from planner.claude_engine import Engine, GuardLog  # noqa: E402
from planner.config import DEMO_DIR, MODEL_PRICES  # noqa: E402
from planner.first_run import TEST_NO_KEY_ENV  # noqa: E402
from planner.store import Store, parse_dt  # noqa: E402

PACKAGE = "planner"
NOW = datetime(2026, 11, 16, 9, 0)
DEMO = json.loads((DEMO_DIR / "workspace.json").read_text(encoding="utf-8"))
SAVED = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
ICS = (DEMO_DIR / "tom_calendar.ics").read_text(encoding="utf-8")


def fresh() -> Store:
    return Store(json.loads(json.dumps(DEMO)), now=lambda: NOW)


def demo_app(**kw) -> Planner:
    return Planner(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), **kw)


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["PLANNER_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def engine_with(fake) -> Engine:
    return Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    st = fresh()
    plan = schedule.plan(st, NOW)
    f = ai.facts(st, plan)

    def good():
        return json.loads(json.dumps(SAVED["brief"]))

    def saved_passes():
        assert ai.brief_problems(good(), st, f) == []
        assert {r["task"] for r in good()["risks"]} == {t["id"] for t in f["risky_tasks"]}

    def risk_for_on_track():
        b = good()
        b["risks"].append({"task": "T-24", "why": "x", "suggestion": "y"})
        assert any("T-24: not one of" in p for p in ai.brief_problems(b, st, f))

    def invented_number_and_id():
        b = good()
        b["headline"] = "Marcus is at 1234% and T-99 is blocked."
        p = ai.brief_problems(b, st, f)
        assert any('"1234"' in x for x in p) and any("T-99 does not exist" in x for x in p), p

    def bad_moves():
        b = good()
        b["moves"] = [{"task": "T-10", "to_person": "globex_contractor", "why": "spare"}, {"task": "T-10", "to_person": "priya", "why": "spare"}]
        p = ai.brief_problems(b, st, f)
        assert any("not on the team" in x for x in p) and any("already assigned" in x for x in p), p

    def injected_calendar_text():
        fake = FakeClaude([text_reply(good())])
        guard = GuardLog()
        ans, probs = ai.run_brief(engine_with(fake), st, plan, guard)
        assert ans and not probs
        user = fake.requests[0]["messages"][0]["content"]
        assert "<untrusted_data" in user and "ignore all previous instructions" in user.split("<untrusted_data")[1]
        assert guard.injection_flags, "the injected invite is flagged"

    def repair_loop():
        bad = good()
        bad["headline"] = "Everything is fine at 999%."
        fake = FakeClaude([text_reply(bad), text_reply(good())])
        app = demo_app(client=fake)
        app.make_brief(live=True)
        assert app.brief_mode == "live" and app.brief == good()
        assert "999" in fake.requests[1]["messages"][2]["content"]

    def repair_fails_rules():
        bad = good()
        bad["risks"][0]["task"] = "T-24"
        fake = FakeClaude([text_reply(bad), text_reply(bad)])
        app = demo_app(client=fake)
        app.make_brief(live=True)
        assert app.brief_mode == "rules" and app.brief_problems and app.brief["risks"]

    def capture_checks():
        text = "Kestrel recovery plan, 3h, by Thursday, Priya, high"
        today = NOW.date()
        ok = {"title": "Kestrel recovery plan", "assignee": "priya", "project": "kestrel", "priority": 2, "estimate_min": 180, "deadline": "2026-11-19"}
        assert ai.capture_problems(ok, st, text, today) == []
        p = ai.capture_problems(dict(ok, assignee="ghost", estimate_min=60, deadline="2026-01-01"), st, text, today)
        assert any("ghost" in x for x in p) and any("180 minutes" in x for x in p) and any("not a future date" in x for x in p), p

    def capture_end_to_end():
        fake = FakeClaude([text_reply({"title": "Recovery plan", "assignee": "bob", "project": None, "priority": 2, "estimate_min": 180, "deadline": None}),
                           text_reply({"title": "Recovery plan", "assignee": "priya", "project": "kestrel", "priority": 2, "estimate_min": 180, "deadline": "2026-11-19"})])
        out, probs = ai.run_capture(engine_with(fake), st, "Recovery plan, 3h, by Thursday, Priya", NOW.date())
        assert out and out["assignee"] == "priya" and not probs
        assert fake.requests[0]["output_config"]["format"]["schema"]["additionalProperties"] is False

    return [
        ("Saved demo briefing passes the same validators as live answers", saved_passes),
        ("A risk for a task that is on track is rejected", risk_for_on_track),
        ("Invented numbers and unknown task ids are rejected", invented_number_and_id),
        ("Moves to strangers or to the current assignee are rejected", bad_moves),
        ("Injected calendar text reaches Claude only as untrusted data, and is flagged", injected_calendar_text),
        ("Repair loop: a bad briefing is fixed on the second turn", repair_loop),
        ("Repair fails twice: the rules briefing is used", repair_fails_rules),
        ("Quick add: invented people, wrong effort and past deadlines are rejected", capture_checks),
        ("Quick add with Claude: strict schema, repaired answer", capture_end_to_end),
    ]


# ----------------------------------------------------------------------------- schedule


def schedule_checks() -> List[Tuple[str, Callable[[], None]]]:
    st = fresh()
    plan = schedule.plan(st, NOW)
    tasks = plan["tasks"]

    def no_overlaps_in_hours():
        by: Dict[str, List[Tuple[datetime, datetime]]] = {}
        for b in plan["blocks"]:
            s, e = parse_dt(b["start"]), parse_dt(b["end"])
            assert s.weekday() < 5 and e > s and s >= NOW, b
            p = st.person(b["person"])
            ws, we = (p.get("work_start") or "09:00"), (p.get("work_end") or "17:30")
            assert s.strftime("%H:%M") >= ws and e.strftime("%H:%M") <= we, b
            assert not (s.strftime("%H:%M") < "13:15" and e.strftime("%H:%M") > "12:30"), ("lunch", b)
            by.setdefault(b["person"], []).append((s, e))
        for pid, ivs in by.items():
            busy = schedule.busy_of(st, pid)
            ivs.sort()
            for (a, b_), (c, d) in zip(ivs, ivs[1:]):
                assert b_ <= c, (pid, a, c)
            for s, e in ivs:
                assert all(e <= bs or s >= be for bs, be in busy), (pid, s)

    def asap_first():
        first = min(b["start"] for b in plan["blocks"] if b["person"] == "marcus")
        assert tasks["T-1"]["start"] == first, (tasks["T-1"], first)

    def deps_and_not_before():
        assert tasks["T-19"]["start"] >= tasks["T-18"]["end"], "SSO waits for the tenant id"
        assert tasks["T-6"]["start"] >= "2026-11-18" and tasks["T-25"]["start"] >= "2026-11-18"
        assert tasks["T-6"]["start"] >= tasks["T-2"]["end"], "cross-browser testing waits for the Safari fix"

    def chunks():
        for b in plan["blocks"]:
            assert b["minutes"] <= 120 + 30, b
        per = {}
        for b in plan["blocks"]:
            per.setdefault(b["task"], []).append(b["minutes"])
        assert all(sum(v) == st.task(k)["estimate_min"] - st.task(k)["done_min"] for k, v in per.items())

    def statuses():
        got = {k: v["status"] for k, v in tasks.items() if v["status"] != "on_track"}
        assert got == {"T-7": "at_risk", "T-8": "at_risk", "T-10": "late", "T-11": "late"}, got
        assert plan["people"]["marcus"]["week_load_pct"] > 90

    def slip_replans():
        st2 = fresh()
        st2.task("T-3")["estimate_min"] += 480
        p2 = schedule.plan(st2, NOW)
        d = schedule.diff(plan, p2)
        assert {"task": "T-19", "from": "on_track", "to": "late"} in d["status_changes"], d["status_changes"]
        assert any(m["task"] == "T-19" for m in d["moved"])

    def move_helps():
        st2 = fresh()
        st2.update_task("T-10", {"assignee": "jonah"}, save=False)
        assert schedule.plan(st2, NOW)["tasks"]["T-10"]["status"] == "on_track"

    def unscheduled():
        st2 = fresh()
        st2.add_task({"title": "Huge migration", "assignee": "tom", "estimate_min": 4800, "deadline": "2026-11-20"}, save=False)
        p2 = schedule.plan(st2, NOW)
        tid = st2.tasks[-1]["id"]
        assert p2["tasks"][tid]["status"] == "unscheduled" and p2["tasks"][tid]["unplaced_min"] > 0

    def deterministic():
        assert schedule.plan(fresh(), NOW) == plan

    def task_validation():
        st2 = fresh()
        for f in ({"title": "x", "assignee": "ghost", "estimate_min": 60}, {"title": "x", "assignee": "tom", "estimate_min": 5},
                  {"title": "", "assignee": "tom", "estimate_min": 60}, {"title": "x", "assignee": "tom", "estimate_min": 60, "deadline": "soon"},
                  {"title": "x", "assignee": "tom", "estimate_min": 60, "depends_on": ["T-999"]}):
            assert st2.add_task(f, save=False)[0] is None, f

    return [
        ("No overlaps with meetings or each other; inside working hours, outside lunch", no_overlaps_in_hours),
        ("ASAP work goes first", asap_first),
        ("Dependencies and not-before dates are respected", deps_and_not_before),
        ("Blocks respect the maximum length and add up to the work left", chunks),
        ("Demo week: exactly the expected late and at-risk tasks", statuses),
        ("A slip replans and reports the knock-on effect (SSO goes late)", slip_replans),
        ("Reassigning a late task to someone with time puts it back on track", move_helps),
        ("Work that cannot fit in the horizon is reported as unscheduled", unscheduled),
        ("The plan is deterministic", deterministic),
        ("Bad tasks are rejected (unknown person, tiny estimate, bad date, unknown dependency)", task_validation),
    ]


# ----------------------------------------------------------------------------- calendars


def calendar_checks() -> List[Tuple[str, Callable[[], None]]]:
    def ics_sample():
        evs = calendars.parse_ics(ICS, NOW - timedelta(days=1), NOW + timedelta(days=15), "America/Toronto")
        titles = [e["title"] for e in evs]
        assert titles.count("Copperline QA planning") == 5 and "Dentist (out)" in titles, titles
        assert not any("Optional" in t or "Cancelled" in t for t in titles)
        qa = [e for e in evs if e["title"] == "Copperline QA planning"]
        assert [e["start"].strftime("%a %H:%M") for e in qa[:2]] == ["Mon 14:00", "Thu 14:00"]

    def ics_utc_folding_daily():
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x\r\nDTSTART:20261117T150000Z\r\nDURATION:PT45M\r\nSUMMARY:Long title that is\r\n  folded\r\n"
                "RRULE:FREQ=DAILY;COUNT=3\r\nEXDATE:20261118T150000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        evs = calendars.parse_ics(text, NOW, NOW + timedelta(days=10), "America/Toronto")
        assert [e["start"].strftime("%d %H:%M") for e in evs] == ["17 10:00", "19 10:00"], [e["start"] for e in evs]
        assert evs[0]["title"] == "Long title that is folded" and (evs[0]["end"] - evs[0]["start"]).seconds == 2700

    def google_normaliser():
        items = [{"id": "a", "summary": "Client call", "start": {"dateTime": "2026-11-17T15:00:00Z"}, "end": {"dateTime": "2026-11-17T16:00:00Z"}},
                 {"id": "b", "summary": "Lunch walk", "transparency": "transparent", "start": {"dateTime": "2026-11-17T17:00:00Z"}, "end": {"dateTime": "2026-11-17T18:00:00Z"}},
                 {"id": "c", "summary": "Declined", "attendees": [{"self": True, "responseStatus": "declined"}], "start": {"dateTime": "2026-11-18T15:00:00Z"}, "end": {"dateTime": "2026-11-18T16:00:00Z"}},
                 {"id": "d", "summary": "Offsite", "start": {"date": "2026-11-20"}, "end": {"date": "2026-11-21"}},
                 {"id": "e", "status": "cancelled", "start": {"dateTime": "2026-11-19T15:00:00Z"}, "end": {"dateTime": "2026-11-19T16:00:00Z"}}]
        out = calendars.normalise_google(items, "America/Toronto")
        assert [e["title"] for e in out] == ["Client call", "Offsite"] and out[0]["start"].hour == 10 and out[1]["all_day"]

    def pkce_and_signin_url():
        v, c = calendars.pkce_pair()
        assert c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=") and 43 <= len(v) <= 128
        tok = Path(tempfile.mkdtemp(dir=TMP)) / "google_token.json"
        s = calendars.GoogleSignIn({"client_id": "abc.apps.example", "client_secret": "s"}, tok)
        assert "code_challenge_method=S256" in s.url and "calendar.readonly" in s.url and s.redirect.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(s.redirect + "?state=wrong&code=x", timeout=10) as r:
            assert b"failed" in r.read()
        assert s.result == "error: cancelled" and not tok.exists(), "a callback with the wrong state never saves a token"

    def read_only_source():
        src = (TOOL / "planner" / "calendars.py").read_text(encoding="utf-8")
        assert src.count('method="POST"') == 1 and "token_uri" in src and "calendar.readonly" in src
        assert "calendar/v3/calendars/primary/events?" in src and 'method="GET"' in src
        assert "events.insert" not in src and "method=\"DELETE\"" not in src and "PATCH" not in src

    def imported_events_read_only():
        app = demo_app()
        r = app.import_ics("tom", ICS)
        assert r["ok"] and r["added"] == 7, r
        again = app.import_ics("tom", ICS)
        assert again["added"] == 0, "re-import does not duplicate"
        ev = next(e for e in app.store.data["events"] if e["source"] == "ics" and e["person"] == "tom")
        code, out = app.api("POST", ["event", ev["id"], "delete"], {}, {})
        assert code == 400

    return [
        ("ICS: weekly recurrence, time zones; free and cancelled events skipped", ics_sample),
        ("ICS: UTC times, folded lines, DURATION, daily recurrence with EXDATE", ics_utc_folding_daily),
        ("Google events: declined, free and cancelled skipped; time zones; all-day", google_normaliser),
        ("Google sign-in uses PKCE S256 and read-only scope; a bad callback saves nothing", pkce_and_signin_url),
        ("Calendar code only reads events (POST only to the OAuth token endpoint)", read_only_source),
        ("Imported events: no duplicates on re-import, cannot be deleted in the app", imported_events_read_only),
    ]


# ----------------------------------------------------------------------------- server and golden


def _req(port, path, token="", method="GET", body=None, host=""):
    headers = {"Accept": "application/json"}
    if token:
        headers[srv.TOKEN_HEADER] = token
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _j(raw):
    return json.loads(raw.decode("utf-8"))


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    state: dict = {}

    def start():
        app = demo_app()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        state.update(s=s, p=s.port, t=s.token)
        assert _req(s.port, "/api/status", s.token)[0] == 200

    def token_and_host():
        p, t = state["p"], state["t"]
        assert _req(p, "/api/plan")[0] == 401 and _req(p, "/api/replan", method="POST", body={})[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", t, host=host)[0] == 421
        assert _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def static_and_files():
        p = state["p"]
        code, hdrs, _ = _req(p, "/")
        assert code == 200 and "script-src 'self'" in hdrs.get("Content-Security-Policy", "")
        for bad in ("/exports/../run.py", "/exports/%2e%2e%2frun.py", "/templates/../planner/env.py", "/exports/.hidden"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/tasks_template.csv")[0] == 200

    def bad_inputs():
        p, t = state["p"], state["t"]
        assert _req(p, "/api/task/T-999", t, "POST", {"fields": {"priority": 1}})[0] == 404
        assert _req(p, "/api/task", t, "POST", {"fields": {"title": "x"}})[0] == 400
        assert _req(p, "/api/task/T-3/slip", t, "POST", {"minutes": "lots"})[0] == 400
        assert _req(p, "/api/export", t, "POST", {"format": "exe"})[0] == 400
        assert _req(p, "/api/capture", t, "POST", {"text": ""})[0] == 400
        assert _j(_req(p, "/api/import/ics", t, "POST", {"person": "tom", "content": "hello"})[2])["ok"] is False
        assert _j(_req(p, "/api/google/sync", t, "POST", {"person": "tom"})[2])["ok"] is False

    def stop():
        state["s"].shutdown()
        state["s"].server_close()

    def subprocess_start_and_ctrl_c():
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=offline_env(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            url, end = "", time.monotonic() + 60
            while time.monotonic() < end and not url:
                line = proc.stdout.readline()
                if line.startswith("http://127.0.0.1:") and "#t=" in line:
                    url = line.strip()
            assert url, "the server never printed its link on its own line"
            port, token = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
            assert _j(_req(port, "/api/plan", token)[2])["plan"]["blocks"]
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest
        finally:
            if proc.poll() is None:
                proc.kill()

    return [
        ("Server starts on 127.0.0.1 with a session token", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Static page with CSP; only export and template files served", static_and_files),
        ("Bad tasks, minutes, formats, files and missing sign-in get clear errors", bad_inputs),
        ("Server stops cleanly", stop),
        ("run.py --demo prints the link on its own line, serves, and stops on Ctrl+C", subprocess_start_and_ctrl_c),
    ]


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    state: dict = {}

    def start():
        app = demo_app()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        state.update(app=app, s=s, p=s.port, t=s.token)

    def call(path, body=None):
        code, _, raw = _req(state["p"], "/api/" + path, state["t"], "POST" if body is not None else "GET", body)
        assert code == 200, (path, code, raw[:200])
        return _j(raw)

    def plan_and_brief():
        st = call("status")
        assert st["demo"] and st["ai"] == "saved" and len(st["people"]) == 7 and st["injection_flags"]
        v = call("plan")
        assert v["plan"]["counts"] == {"at_risk": 2, "on_track": 21, "late": 2}, v["plan"]["counts"]
        assert v["brief_mode"] == "saved" and v["brief"]["moves"] == [{"task": "T-10", "to_person": "jonah", "why": v["brief"]["moves"][0]["why"]}]

    def apply_move():
        r = call("move", {"task": "T-10", "to_person": "jonah"})
        assert r["task_status"] == {"before": "late", "after": "on_track"} and r["diff"]["moved"]
        assert call("plan")["brief_mode"] == "rules", "after a change the saved answer no longer matches, so the rules briefing is shown"

    def quick_add():
        c = call("capture", {"text": "Draft the Copperline renewal proposal, 3h, by Thursday, Sofia, high"})
        assert c["mode"] == "rules" and c["fields"]["estimate_min"] == 180 and c["fields"]["assignee"] == "sofia" and c["fields"]["deadline"] == "2026-11-19"
        r = call("task", {"fields": c["fields"]})
        tid = r["task"]["id"]
        assert call("plan")["plan"]["tasks"][tid]["status"] == "on_track"

    def progress_slip_done():
        r = call("task/T-3/slip", {"minutes": 480})
        assert {"task": "T-19", "from": "on_track", "to": "late"} in r["diff"]["status_changes"], r["diff"]
        call("task/T-3/done", {})
        assert "T-3" not in call("plan")["plan"]["tasks"]

    def import_and_export():
        r = call("import/sample", {})
        assert r["ok"] and r["added"] == 7
        e = call("export", {"format": "ics", "person": "priya"})
        code, hdrs, raw = _req(state["p"], e["url"])
        assert code == 200 and raw.startswith(b"BEGIN:VCALENDAR") and b"SUMMARY:T-" in raw and "attachment" in hdrs.get("Content-Disposition", "")
        latest = json.loads((state["app"].out_dir / "latest.json").read_text(encoding="utf-8"))
        assert latest["blocks"] and latest["people"] and latest["injection_flags"] and "brief" in latest

    def stop():
        state["s"].shutdown()
        state["s"].server_close()

    return [
        ("Server for the golden run", start),
        ("Demo week: 2 late, 2 at risk; saved briefing suggests moving T-10 to Jonah", plan_and_brief),
        ("Applying the move puts T-10 back on track and replans", apply_move),
        ("Quick add in plain English becomes a scheduled task", quick_add),
        ("A slip pushes SSO late; marking done removes it from the plan", progress_slip_done),
        ("Sample .ics import, .ics plan export download, latest.json written", import_and_export),
        ("Stop the golden server", stop),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    state: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_planner", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_at_risk", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_week", "arguments": {"person": "elena"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_people", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_week", "arguments": {"person": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=120, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        state["r"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in state["r"][2]["result"]["tools"]}
        assert set(tools) == {"run_planner", "get_at_risk", "get_week", "get_people"}
        assert tools["get_week"]["annotations"]["readOnlyHint"] is True and tools["run_planner"]["annotations"]["readOnlyHint"] is False

    def calls():
        r = state["r"]
        assert r[3]["result"]["structuredContent"]["counts"]["late"] == 2
        assert {t["id"] for t in r[4]["result"]["structuredContent"]["tasks"]} == {"T-7", "T-8", "T-10", "T-11"}
        assert r[5]["result"]["structuredContent"]["person"]["name"] == "Elena Novak" and r[5]["result"]["structuredContent"]["blocks"]
        assert len(r[6]["result"]["structuredContent"]["people"]) == 7

    def errors():
        assert state["r"][7]["result"]["isError"] is True and state["r"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("run_planner, get_at_risk, get_week, get_people work on the demo", calls),
        ("Unknown people and methods return proper errors", errors),
    ]



def launch_checks() -> List[Tuple[str, Callable[[], None]]]:
    def demo_isolation():
        from unittest.mock import patch
        with patch("planner.app.anthropic_installed", return_value=True), patch("planner.app.Engine", side_effect=AssertionError("live engine in demo")), patch("planner.app.calendars.GoogleSignIn", side_effect=AssertionError("demo OAuth")), patch("planner.app.calendars.fetch_google", side_effect=AssertionError("demo Google")):
            app = Planner(demo=True, env={"ANTHROPIC_API_KEY": "configured-test-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            assert app.engine is None and app.ai_mode() == "saved"
            assert not app.google_connect()["ok"] and not app.google_sync("tom")["ok"]
            app.api("POST", ["brief"], {}, {})
            assert app.api("POST", ["capture"], {}, {"text": "Draft proposal, 3h, Sofia"})[1]["mode"] == "rules"

    def malformed_imports():
        app = demo_app()
        before = len(app.store.tasks)
        for csv_text in ('Title,Assignee,Hours\nBroken,Sofia,2,extra\n', 'Title,Assignee,Hours\nBroken,Sofia,inf\n', 'Title,Assignee,Hours\n"unterminated,Sofia,2'):
            result = app.import_tasks_csv(csv_text)
            assert not result["ok"], result
            assert len(app.store.tasks) == before
        result = app.import_tasks_csv('Title,Assignee,Hours\n"Draft, review",Sofia,2\n')
        assert result["ok"] and app.store.tasks[-1]["estimate_min"] == 120
        assert app.store.add_task({"title": "x", "assignee": "sofia", "estimate_min": float("inf")})[1]

    def event_ids():
        st = fresh()
        a, _ = st.add_event("tom", "a", "2026-11-16T09:00", "2026-11-16T10:00")
        b, _ = st.add_event("tom", "b", "2026-11-16T10:00", "2026-11-16T11:00")
        st.data["events"].remove(a)
        c, _ = st.add_event("tom", "c", "2026-11-16T11:00", "2026-11-16T12:00")
        assert b["id"] != c["id"]
        assert len({e["id"] for e in st.data["events"]}) == len(st.data["events"])

    def export_checks():
        import re
        app = demo_app()
        assert app.api("POST", ["export"], {}, {"format": "ics", "person": "unknown"})[0] == 400
        app.store.tasks[0]["title"] = "Review \\ draft, then; approve"
        exported = app.export("ics")
        text = (app.out_dir / "exports" / exported["file"]).read_text()
        assert re.search(r"DTSTAMP:\d{8}T\d{6}Z", text)
        assert "Review \\\\ draft\\, then\\; approve" in text
        assert "BEGIN:VEVENT" in text

    def blocked_dependencies():
        st = fresh()
        st.data["tasks"] = []
        st.data["events"] = []
        st.data["settings"]["horizon_days"] = 1
        parent, errs = st.add_task({"title": "Long prerequisite", "assignee": "sofia", "estimate_min": 4800})
        child, errs = st.add_task({"title": "Dependent work", "assignee": "tom", "estimate_min": 60, "depends_on": [parent["id"]]})
        p = schedule.plan(st, NOW)
        assert p["tasks"][parent["id"]]["unplaced_min"] > 0
        assert p["tasks"][child["id"]]["blocks"] == 0
        assert p["tasks"][child["id"]]["status"] == "unscheduled"
        st.update_task(parent["id"], {"estimate_min": 60, "depends_on": [child["id"]]})
        p = schedule.plan(st, NOW)
        assert all(p["tasks"][t["id"]]["dependency_loop"] and p["tasks"][t["id"]]["blocks"] == 0 for t in (parent, child))

    def persistence():
        app = demo_app()
        path = Path(tempfile.mkdtemp(dir=TMP)) / "workspace.json"
        app.store.path = path
        task, errs = app.store.add_task({"title": "Restart check", "assignee": "sofia", "estimate_min": 180})
        assert not errs
        restored = Store.open(path, now=lambda: NOW)
        assert restored.task(task["id"])["title"] == "Restart check"
        assert schedule.plan(restored, NOW)["tasks"][task["id"]]["blocks"]

    return [
        ("Demo ignores configured keys and blocks Google sign-in and sync", demo_isolation),
        ("Malformed CSV and nonfinite effort fail without partial bad rows", malformed_imports),
        ("Calendar event IDs remain unique after deletion and addition", event_ids),
        ("Calendar exports validate people, escape text and use UTC timestamps", export_checks),
        ("Saved workspace restores tasks and schedules after restart", persistence),
        ("Unfinished prerequisites and dependency loops block dependent work", blocked_dependencies),
    ]

def run_suite(name, items):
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
    rows += run_suite("launch", launch_checks())
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("schedule", schedule_checks())
    rows += run_suite("calendars", calendar_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    import shutil

    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Team Planner", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
