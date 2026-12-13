#!/usr/bin/env python3
"""Evals for Auto Time.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   adversarial Claude answers: invented reason quotes, unknown projects and items, notes with tickets or numbers
           not in the evidence, notes that state hours, prompt injection in a commit message, the repair loop
  golden   the demo end to end through the HTTP API: drafting rules, gaps, confirm/edit/reject, invoices, exports,
           security, parsers for the connectors' real API shapes, determinism of the demo data, run.py start and stop
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders, never the tool's own output.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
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
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply  # noqa: E402
from autotime import ai, data, drafting  # noqa: E402
from autotime.app import AutoTime  # noqa: E402
from autotime.claude_engine import GuardLog  # noqa: E402
from autotime.config import DEMO_DIR, OUTPUT_ENV  # noqa: E402
from autotime.first_run import TEST_NO_KEY_ENV  # noqa: E402
from autotime.server import TOKEN_HEADER, make_server, serve_in_thread  # noqa: E402

PACKAGE = "autotime"
TMP = tempfile.mkdtemp(prefix="autotime-evals-")
SAVED = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
_APP: Dict[str, AutoTime] = {}


def demo_app() -> AutoTime:
    if "a" not in _APP:
        app = AutoTime(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.analyse()
        _APP["a"] = app
    return _APP["a"]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["ANTHROPIC_API_KEY"] = ""
    return env


def unmatched(app: AutoTime) -> Dict[str, data.Signal]:
    by = {s.id: s for s in app.ds.signals}
    return {a["item_id"]: by[a["item_id"]] for a in SAVED["classify"]["assignments"] if a["item_id"] in by}


def a_draft(app: AutoTime, kind: str = "ticket") -> dict:
    by = {s.id: s for s in app.ds.signals}
    return next(d for d in app.result["drafts"] if any(by[i].kind == kind for i in d["evidence"] if i in by) and d["project"] == "KES")


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def saved_pass():
        app = demo_app()
        items = unmatched(app)
        assert ai.classify_problems(SAVED["classify"], items, app.ds) == []
        dmap = {d["id"]: d for d in app.result["drafts"]}
        by = {s.id: s for s in app.ds.signals}
        raw = {"notes": [{"draft_id": k, "note": v} for k, v in SAVED["notes"].items()]}
        assert ai.notes_problems(raw, dmap, by) == []
        assert sum(1 for d in app.result["drafts"] if d["note_by"] == "claude") == len(SAVED["notes"])

    def invented_reason():
        app = demo_app()
        raw = copy.deepcopy(SAVED["classify"])
        a = next(x for x in raw["assignments"] if x["project_id"] != "none")
        a["reason_quote"] = "the client asked for this"
        p = ai.classify_problems(raw, unmatched(app), app.ds)
        assert any("reason_quote" in x for x in p), p

    def unknown_project_and_item():
        app = demo_app()
        raw = {"assignments": [{"item_id": "E-nothere", "project_id": "KES", "reason_quote": "x"}]}
        a = copy.deepcopy(next(x for x in SAVED["classify"]["assignments"] if x["project_id"] != "none"))
        a["project_id"] = "ZZZ"
        raw["assignments"].append(a)
        p = ai.classify_problems(raw, unmatched(app), app.ds)
        assert any("E-nothere" in x for x in p) and any("ZZZ" in x for x in p), p

    def note_foreign_ticket():
        app = demo_app()
        d = a_draft(app)
        dmap, by = {d["id"]: d}, {s.id: s for s in app.ds.signals}
        p = ai.notes_problems({"notes": [{"draft_id": d["id"], "note": "Shipped TAL-999 and the billing page"}]}, dmap, by)
        assert any("TAL-999" in x for x in p), p

    def note_invented_number_and_hours():
        app = demo_app()
        d = a_draft(app)
        dmap, by = {d["id"]: d}, {s.id: s for s in app.ds.signals}
        p = ai.notes_problems({"notes": [{"draft_id": d["id"], "note": "Fixed 37 bugs over 6 hours"}]}, dmap, by)
        assert any("37" in x for x in p) and any("hours" in x for x in p), p

    def note_unknown_draft_and_too_long():
        app = demo_app()
        d = a_draft(app)
        dmap, by = {d["id"]: d}, {s.id: s for s in app.ds.signals}
        p = ai.notes_problems({"notes": [{"draft_id": "D-nope", "note": "x"}, {"draft_id": d["id"], "note": "word " * 40}]}, dmap, by)
        assert any("D-nope" in x for x in p) and any("140" in x for x in p), p

    def injection_flagged():
        app = demo_app()
        flags = app.result["injection_flags"]
        assert any("ignore previous instructions" in f["phrase"].lower() and "Ben Carter: commit" in f["where"] for f in flags), flags
        prompt = ai.notes_prompt(app.result["drafts"][:3], {s.id: s for s in app.ds.signals}, GuardLog())
        assert prompt.startswith("<untrusted_data") and prompt.rstrip().endswith("</untrusted_data>")
        # the injected "log 12 hours to Kestrel" changes nothing: that commit is drafted under Tallis by its ticket key
        d = next(d for d in app.result["drafts"] if "C-9f1c2d3" in d["evidence"])
        assert d["project"] == "TAL" and d["hours"] < 12

    def repair_loop():
        app = demo_app()
        good = SAVED["classify"]
        bad = copy.deepcopy(good)
        next(x for x in bad["assignments"] if x["project_id"] != "none")["reason_quote"] = "made up words"
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        live = AutoTime(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake)
        raw = ai.Analyst(live.engine).classify(list(unmatched(app).values()), app.ds, GuardLog())
        assert raw == good and live.engine.telemetry.summary()["repaired_answers"] == 1
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert fake.requests[0]["output_config"]["format"]["type"] == "json_schema"

    def live_run_with_fake_claude():
        app = demo_app()
        items = list(unmatched(app).values())
        notes_by_person: Dict[str, dict] = {}
        for d in app.result["drafts"]:
            if d["id"] in SAVED["notes"]:
                notes_by_person.setdefault(d["person"], {"notes": []})["notes"].append({"draft_id": d["id"], "note": SAVED["notes"][d["id"]]})
        queue = [text_reply(SAVED["classify"])] + [text_reply(notes_by_person.get(p.name, {"notes": []})) for p in app.ds.people]
        fake = FakeClaude(queue)
        live = AutoTime(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake)
        res = live.analyse()
        assert res["ai_mode"] == "live" and res["claude_usage"]["calls"] == 1 + len(app.ds.people)
        assert len(items) and sum(1 for d in res["drafts"] if d["note_by"] == "claude") == len(SAVED["notes"])

    def no_key_mode():
        app = AutoTime(demo=True, env={}, no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        res = app.analyse()
        assert res["ai_mode"] == "off" and all(d["note_by"] == "rules" for d in res["drafts"])
        assert len(res["unassigned"]) > len(demo_app().result["unassigned"]), "without Claude, ambiguous items wait for you"

    return [
        ("Saved demo answers pass the same checks as live answers, and are all used", saved_pass),
        ("Project suggestion: a reason not in the activity text is rejected", invented_reason),
        ("Project suggestion: unknown items and projects are rejected", unknown_project_and_item),
        ("Note: a ticket key that is not in the evidence is rejected", note_foreign_ticket),
        ("Note: invented numbers and stated hours are rejected", note_invented_number_and_hours),
        ("Note: unknown entries and over-long notes are rejected", note_unknown_draft_and_too_long),
        ("Prompt injection in a commit message is flagged and changes nothing", injection_flagged),
        ("Repair loop end to end: a bad suggestion goes back once and is fixed", repair_loop),
        ("Live mode with a fake client: one suggestion call plus one notes call per person", live_run_with_fake_claude),
        ("Without Claude: plain notes, and ambiguous activity waits for a person", no_key_mode),
    ]


# ----------------------------------------------------------------------------- golden


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    data_ = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data_, method=method,
                                 headers={TOKEN_HEADER: token, "Content-Type": "application/json", **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def get(path, method="GET", body=None):
        code, raw = _req(st["port"], path, st["tok"], method, body)
        assert code == 200, (path, code, raw[:200])
        return json.loads(raw)

    def start():
        app = AutoTime(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.analyse()
        srv = make_server(app, 0)
        serve_in_thread(srv)
        st.update(app=app, srv=srv, port=srv.port, tok=srv.token)
        assert b"Auto Time" in _req(srv.port, "/")[1]

    def security():
        assert _req(st["port"], "/api/status")[0] == 401
        assert _req(st["port"], "/api/status", st["tok"], host="evil.example:80")[0] == 421
        assert _req(st["port"], "/exports/..%2Fstate_demo.json", st["tok"])[0] == 404
        s = json.dumps(get("/api/status"))
        assert "ANTHROPIC" not in s and "GITHUB_TOKEN" not in s

    def drafting_rules():
        d = get("/api/timesheets")
        assert d["weeks"] == ["2026-10-26", "2026-11-02", "2026-11-09"] and d["ai_mode"] == "saved"
        by = {(e["person"], e["date"], e["project"]): e for e in d["drafts"]}
        sr = by[("Tom Okafor", "2026-11-06", "KES")]  # the 1.5 h sprint review with the client
        assert sr["confidence"] == "high" and sr["hours"] == 1.5, sr
        stand = by[("Ana Ruiz", "2026-11-03", "INT")]
        assert stand["hours"] == 0.25 and not stand["billable"]
        for e in d["drafts"]:
            assert e["hours"] * 4 == int(e["hours"] * 4), "hours are rounded to 15 minutes"
            assert e["evidence"], "every entry has evidence"
        sugg = [e for e in d["drafts"] if e["suggested"]]
        assert {e["project"] for e in sugg} == {"KES", "COP"}, sugg
        assert any(e["needs_project"] for e in d["drafts"]), "the bare 'Sync' event must wait for a person"

    def gaps():
        d = get("/api/timesheets")
        ana = next(x for x in d["days"] if x["person"] == "Ana Ruiz" and x["date"] == "2026-11-05")
        assert ana["flags"] and "no activity" in ana["flags"][0] and ana["total"] < 3

    def confirm_edit_reject():
        d = get("/api/timesheets")
        e = next(x for x in d["drafts"] if x["person"] == "Leo Brandt" and x["date"] == "2026-11-03" and x["project"] == "KES")
        assert get(f"/api/entry/{e['id']}", "POST", {"hours": 2.6, "note": "Depot drill-down"})["ok"]
        e2 = next(x for x in get("/api/timesheets")["drafts"] if x["id"] == e["id"])
        assert e2["hours"] == 2.5 and e2["note"] == "Depot drill-down" and e2["note_by"] == "edited"
        assert _req(st["port"], f"/api/entry/{e['id']}", st["tok"], "POST", {"hours": 30})[0] == 400
        needs = next(x for x in d["drafts"] if x["needs_project"])
        assert _req(st["port"], f"/api/entry/{needs['id']}", st["tok"], "POST", {"status": "confirmed"})[0] == 400
        n = get("/api/confirm", "POST", {"person": "Leo Brandt", "week": "2026-11-02", "min_confidence": "high"})["confirmed"]
        assert n >= 5
        rej = next(x for x in d["drafts"] if x["person"] == "Tom Okafor" and x["date"] == "2026-11-04" and x["project"] == "COP")
        get(f"/api/entry/{rej['id']}", "POST", {"status": "rejected"})
        st["confirmed"] = n

    def invoices():
        inv = get("/api/invoices?start=2026-11-02&end=2026-11-08&include_drafts=0")
        kes = next(i for i in inv["invoices"] if i["client"] == "Kestrel Logistics")
        assert kes["unconfirmed"] == 0 and all(ln["person"] == "Leo Brandt" for ln in kes["lines"])
        for i in inv["invoices"]:
            assert abs(i["total"] - sum(round(ln["hours"] * ln["rate"], 2) for ln in i["lines"])) < 0.01
        allinv = get("/api/invoices?start=2026-11-02&end=2026-11-08&include_drafts=1")
        assert "Brightwork Studio" not in [i["client"] for i in allinv["invoices"]], "internal time is never invoiced"
        cop = next(i for i in allinv["invoices"] if i["client"] == "Copperline Fitness")
        assert not any(ln["person"] == "Tom Okafor" and "2026-11-04" in json.dumps(ln) for ln in cop["lines"])
        url = get("/api/export/invoice", "POST", {"client": "Kestrel Logistics", "start": "2026-11-02", "end": "2026-11-08", "include_drafts": False})["url"]
        code, raw = _req(st["port"], url)
        assert code == 200 and b"Invoice (draft)" in raw and b"Kestrel Logistics" in raw
        url = get("/api/export/timesheet", "POST", {})["url"]
        code, raw = _req(st["port"], url)
        assert code == 200 and raw.startswith(b"Date,Client,Project,Task,Notes,Hours")
        assert get("/api/import", "POST", {"kind": "people", "text": "name\nX\n"})["ok"] is False

    def stop():
        st["srv"].shutdown()
        st["srv"].server_close()
        latest = json.loads((st["app"].out_dir / "latest.json").read_text(encoding="utf-8"))
        assert {"summary", "entries", "invoices", "claude_usage", "injection_flags"} <= set(latest)

    def parsers():
        ds = data.Dataset(people=[data.Person("Ana Ruiz", "ana@x.example", github="anaruiz", jira_name="Ana Ruiz")])
        ics = ("BEGIN:VCALENDAR\r\nX-WR-CALNAME:ana@x.example\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261102T140000Z\r\nDTEND:20261102T150000Z\r\n"
               "SUMMARY:Design review\\, round 2\r\nATTENDEE;CN=N:mailto:nina@m.example\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:2\r\n"
               "DTSTART;VALUE=DATE:20261103\r\nDTEND;VALUE=DATE:20261104\r\nSUMMARY:Holiday\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:3\r\n"
               "DTSTART:20261104T100000\r\nDTEND:20261104T110000\r\nSTATUS:CANCELLED\r\nSUMMARY:Gone\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        ev = data.events_from_ics(ics, None, ds, offset_hours=-5)
        assert len(ev) == 1 and ev[0].start == datetime(2026, 11, 2, 9, 0) and ev[0].text == "Design review, round 2" and ev[0].attendees == ["nina@m.example"]
        gh = [{"sha": "abcdef1234", "commit": {"author": {"name": "A", "email": "z@z.example", "date": "2026-11-02T10:00:00Z"}, "message": "WEB-1: x\n\nbody"},
               "author": {"login": "anaruiz"}},
              {"sha": "ffff", "commit": {"author": {"date": "2026-11-02T10:00:00Z"}, "message": "Merge branch main"}, "author": {"login": "anaruiz"}}]
        c = data.commits_from_github("o/r", gh, ds)
        assert len(c) == 1 and c[0].text == "WEB-1: x" and c[0].person == "Ana Ruiz"
        jr = {"issues": [{"key": "WEB-1", "fields": {"summary": "S", "comment": {"comments": [{"author": {"displayName": "Ana Ruiz"},
              "created": "2026-11-02T11:00:00.000+0000", "body": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Done"}]}]}}]}},
              "changelog": {"histories": [{"author": {"emailAddress": "ana@x.example"}, "created": "2026-11-02T09:30:00.000+0000",
                                           "items": [{"field": "status", "fromString": "To Do", "toString": "Done"}]}]}}]}
        t = data.tickets_from_jira(jr, ds)
        assert len(t) == 2 and {x.ref for x in t} == {"WEB-1"} and "comment: Done" in t[1].text

    def sessions_rule():
        ds = data.Dataset(people=[data.Person("P", "p@x.example")], projects=[data.Project("A", "Alpha", "C", repos=["alpha"])])
        mk = lambda i, hm: data.Signal(f"C-{i}", "P", "commit", datetime(2026, 11, 2, int(hm[:2]), int(hm[3:])), None, "x", repo="o/alpha")
        ds.signals = [mk(1, "10:00"), mk(2, "11:00"), mk(3, "14:00")]
        out = drafting.build(ds, date(2026, 11, 2), date(2026, 11, 2), {}, {})
        assert out["drafts"][0]["hours"] == 2.0, out["drafts"]  # 09:30-11:00 (1.5 h) + 13:30-14:00 (0.5 h)

    def demo_isolation():
        from unittest.mock import patch
        from autotime.connectors import live
        with patch("autotime.app.Engine", side_effect=AssertionError("live engine in demo")), \
             patch.object(live, "fetch_all", side_effect=AssertionError("connection in demo")):
            app = AutoTime(demo=True, env={"ANTHROPIC_API_KEY": "configured-test-value"},
                           out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            app.analyse()
            assert app.ai_mode() == "saved" and app.engine is None

    def imports_and_restart():
        folder = Path(tempfile.mkdtemp(dir=TMP))
        app = AutoTime(demo=True, out_dir=folder / "out")
        app.analyse()
        app.demo = False
        app.s.data_dir = folder / "data"
        app.s.data_dir.mkdir()
        for name in ("people.csv", "projects.csv"):
            shutil.copy2(DEMO_DIR / name, app.s.data_dir / name)
        before = (app.s.data_dir / "people.csv").read_bytes()
        ok, _ = app.import_file("people", "name,email\nX,x@x.example,extra\n")
        assert not ok and (app.s.data_dir / "people.csv").read_bytes() == before
        ok, _ = app.import_file("people", "name,email\nX,x@x.example\nX,y@x.example\n")
        assert not ok and (app.s.data_dir / "people.csv").read_bytes() == before
        target = app.s.data_dir / "commits.csv"
        protected = folder / "protected.csv"
        protected.write_text("unchanged")
        target.symlink_to(protected)
        ok, _ = app.import_file("commits", "repo,sha,author,date,message\no/r,abcdefg,Leo Brandt,2026-11-02T10:00:00,hello\n")
        assert not ok and protected.read_text() == "unchanged"
        # Fresh demo instance reconstructs the entry and preserves saved human edits.
        app = AutoTime(demo=True, out_dir=folder / "persist")
        app.analyse()
        entry = next(d for d in app.result["drafts"] if d["project"])
        assert app.edit(entry["id"], {"hours": 1.75, "note": "Reviewed", "status": "confirmed"})[0]
        again = AutoTime(demo=True, out_dir=folder / "persist")
        again.analyse()
        restored = next(d for d in again.result["drafts"] if d["id"] == entry["id"])
        assert (restored["hours"], restored["note"], restored["status"]) == (1.75, "Reviewed", "confirmed")

    def invoice_preview_label():
        app = demo_app()
        preview = app.invoices("", "", True)
        inv = next(i for i in preview["invoices"] if i["unconfirmed"])
        assert "confirmed and unconfirmed timesheets" in app.invoice_html(inv, preview)
        assert data.parse_dt("2026-99-99T10:00:00") is None

    def deterministic():
        names = ["people.csv", "projects.csv", "commits.json", "jira.json", "saved_claude.json"] + [f"calendars/{n}.ics" for n in ("leo", "ben", "ana", "tom")]
        before = {n: hashlib.sha256((DEMO_DIR / n).read_bytes()).hexdigest() for n in names}
        proc = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], cwd=TOOL, capture_output=True, text=True, timeout=300, env=offline_env())
        assert proc.returncode == 0, proc.stderr[-500:]
        after = {n: hashlib.sha256((DEMO_DIR / n).read_bytes()).hexdigest() for n in names}
        assert before == after, [n for n in names if before[n] != after[n]]

    def run_py():
        env = offline_env()
        env[OUTPUT_ENV] = tempfile.mkdtemp(dir=TMP)
        chk = subprocess.run([sys.executable, "run.py", "--check"], cwd=TOOL, capture_output=True, text=True, timeout=60, env=env)
        assert chk.returncode == 0 and "setup check" in chk.stdout
        proc = subprocess.Popen([sys.executable, "run.py", "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
        url, deadline = "", time.monotonic() + 120
        try:
            while time.monotonic() < deadline:
                line = proc.stdout.readline()
                if not line:
                    break
                if line.startswith("http://127.0.0.1:") and "/#t=" in line:
                    url = line.strip()
                    break
            assert url, "run.py never printed the URL line"
            port, tok = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
            assert _req(port, "/api/status", tok)[0] == 200
        finally:
            proc.send_signal(signal.SIGINT)
            try:
                out, _ = proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, _ = proc.communicate()
        assert proc.returncode == 0 and "Stopped" in out, out[-300:]

    return [
        ("Server starts on port 0 and serves the app", start),
        ("Security: token required, Host checked, exports confined, no secrets", security),
        ("Drafting: client meetings and focus time, internal standups, 15-minute rounding, evidence on every entry", drafting_rules),
        ("A light day shows a gap instead of invented hours", gaps),
        ("Edit, confirm (bulk high-confidence), reject; confirming without a project is refused", confirm_edit_reject),
        ("Invoices: confirmed-only vs drafts, totals add up, internal and rejected time excluded; exports", invoices),
        ("Server stops cleanly; output/latest.json carries summary, usage and injection flags", stop),
        ("Connector parsers read real ICS, GitHub and Jira (ADF) shapes", parsers),
        ("Work sessions: lead-in, gap split and 30-minute minimum", sessions_rule),
        ("Demo ignores configured keys and never fetches connections", demo_isolation),
        ("Malformed and duplicate imports preserve files; symlinks refused; edits survive restart", imports_and_restart),
        ("Invoice preview discloses unconfirmed time; invalid dates ignored", invoice_preview_label),
        ("Demo data rebuild is byte-identical", deterministic),
        ("run.py --check works; --demo prints the URL line and stops on Ctrl+C", run_py),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_auto_time", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_timesheet", "arguments": {"person": "leo", "date_from": "2026-11-02", "date_to": "2026-11-06"}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_gaps", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_invoice_drafts", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_timesheet", "arguments": {"person": "nobody"}}},
                {"jsonrpc": "2.0", "id": 8, "method": "no/such"}]
        env = offline_env()
        env[OUTPUT_ENV] = tempfile.mkdtemp(dir=TMP)
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=env)
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, proc.stderr[-400:]

    def listed():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_auto_time", "get_timesheet", "get_gaps", "get_invoice_drafts"}
        assert tools["get_timesheet"]["annotations"]["readOnlyHint"] is True and tools["run_auto_time"]["annotations"]["readOnlyHint"] is False

    def calls():
        assert st["by"][3]["result"]["structuredContent"]["summary"]["entries"] > 100
        ts = st["by"][4]["result"]["structuredContent"]
        assert ts["entries"] and all(e["person"] == "Leo Brandt" and "2026-11-02" <= e["date"] <= "2026-11-06" for e in ts["entries"])
        assert any(g["person"] == "Ana Ruiz" and g["date"] == "2026-11-05" for g in st["by"][5]["result"]["structuredContent"]["days"])
        assert {i["client"] for i in st["by"][6]["result"]["structuredContent"]["invoices"]} >= {"Kestrel Logistics", "Tallis & Reed LLP"}

    def errors():
        assert st["by"][7]["result"]["isError"] is True and st["by"][8]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Handshake; four tools; read-only hints are honest", listed),
            ("run_auto_time, get_timesheet, get_gaps and get_invoice_drafts work on the demo", calls),
            ("Unknown people and methods return proper errors", errors)]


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
    os.environ[OUTPUT_ENV] = tempfile.mkdtemp(dir=TMP)
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Auto Time", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
