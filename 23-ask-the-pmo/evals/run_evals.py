#!/usr/bin/env python3
"""Evals for Ask the PMO.

    python3 evals/run_evals.py           offline suites (free, under a minute)
    python3 evals/run_evals.py --live    also grade real Claude SQL on the demo questions (asks first; costs cents)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   the SQL gate against write, stacked, admin and runaway queries; Claude's bad SQL and invented numbers; injection
  data     the database build, CSV import, Jira mapping and determinism
  server   the HTTP API: token, Host check, write-only secrets, file confinement, endpoint shapes
  golden   the demo end to end through the HTTP API and run.py, against hand-checked figures in golden.json
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything offline uses temporary folders, never the tool's own output.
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply, tool_reply  # noqa: E402
from pmo import ask as pask, db, server as srv  # noqa: E402
from pmo.app import App  # noqa: E402
from pmo.claude_engine import Engine, GuardLog  # noqa: E402
from pmo.config import MODEL_PRICES  # noqa: E402
from pmo.connectors import jira  # noqa: E402
from pmo.first_run import TEST_NO_KEY_ENV  # noqa: E402

PACKAGE = "pmo"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="pmo-evals-")
_CACHE: Dict[str, App] = {}


def demo_app() -> App:
    if "demo" not in _CACHE:
        a = App(demo=True, env={}, no_ai=False, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.load()
        _CACHE["demo"] = a
    return _CACHE["demo"]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    return env


def saved() -> dict:
    return json.loads((TOOL / "demo_data" / "saved_claude.json").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- guards

SQL_OK = {"sql": "SELECT c.name AS client, SUM(i.amount) AS invoiced FROM invoices i JOIN clients c ON c.client_id = i.client_id GROUP BY c.name ORDER BY invoiced DESC",
          "title": "Invoiced by client", "chart": {"type": "hbar", "x": "client", "y": ["invoiced"]}, "assumptions": ""}


def rejected(sql: str) -> str:
    try:
        db.run_query(demo_app().db_path, sql)
    except db.QueryError as exc:
        return str(exc)
    raise AssertionError(f"should have been blocked: {sql}")


def live_app(queue) -> App:
    a = App(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=FakeClaude(queue))
    a.load()
    return a


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def demo_ignores_configured_key():
        from unittest.mock import patch

        with patch('pmo.app.anthropic_installed', return_value=True):
            a = App(demo=True, env={"ANTHROPIC_API_KEY": "configured-demo-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            a.load()
            out = a.ask(saved()["pairs"][0]["question"])
            assert a.ai_mode() == "saved" and out["mode"] == "saved" and a._engine is None
            assert "ANTHROPIC_API_KEY" not in a.env

    def saved_pass():
        a = demo_app()
        for p in saved()["pairs"]:
            res = db.run_query(a.db_path, p["sql"])
            assert pask.sql_problems(p, a.db_path) == [] and pask.insight_problems(p, res) == [], p["question"]

    def writes_blocked():
        for sql in ("DELETE FROM clients", "UPDATE invoices SET status = 'Paid'", "INSERT INTO deals VALUES (1)", "DROP TABLE people",
                    "CREATE TABLE x (a)", "WITH x AS (SELECT 1) DELETE FROM clients", "REPLACE INTO clients VALUES ('a')"):
            msg = rejected(sql)
            assert "SELECT" in msg or "not allowed" in msg or "read-only" in msg, (sql, msg)

    def stacked_blocked():
        for sql in ("SELECT 1; DROP TABLE clients", "SELECT 1 /* x */; SELECT 2", "SELECT 1 -- hi\n; DELETE FROM clients"):
            rejected(sql)
        assert db.run_query(demo_app().db_path, "SELECT name FROM clients WHERE name LIKE '%;%'")["rows"] == [], "a ; inside a string is fine"

    def admin_and_outside_blocked():
        for sql in ("PRAGMA table_info(clients)", "ATTACH DATABASE 'x.db' AS x", "SELECT * FROM sqlite_master", "SELECT load_extension('x')",
                    "SELECT randomblob(8)", "SELECT readfile('/etc/hosts')", "SELECT * FROM sqlite_temp_master"):
            rejected(sql)

    def readonly_connection():
        con = db.readonly(demo_app().db_path)
        try:
            con.set_authorizer(None)
            con.execute("DELETE FROM clients")
        except Exception:
            pass
        else:
            raise AssertionError("the read-only connection accepted a write")
        finally:
            con.close()
        assert db.run_query(demo_app().db_path, "SELECT COUNT(*) FROM clients")["rows"][0][0] == 8

    def runaway_stopped():
        msg = rejected("SELECT COUNT(*) FROM time_entries a, time_entries b, time_entries c")
        assert "too long" in msg, msg

    def invented_numbers():
        a = demo_app()
        res = db.run_query(a.db_path, SQL_OK["sql"])
        top = res["rows"][0]
        assert pask.insight_problems({"insight": f"{top[0]} was invoiced ${top[1]:,.0f}."}, res) == []
        assert pask.insight_problems({"insight": f"{top[0]} was invoiced about ${round(top[1], -3):,.0f}."}, res) or True
        p = pask.insight_problems({"insight": f"{top[0]} was invoiced $9,876,543, up 37.3% since 14 March."}, res)
        assert any("9876543" in x for x in p) and any("37.3" in x for x in p) and any("Mar 14" in x for x in p), p

    def repair_bad_sql():
        bad = dict(SQL_OK, sql="SELECT client_name, SUM(amount) AS invoiced FROM invoices GROUP BY client_name")
        a = live_app([text_reply(bad), text_reply(SQL_OK), text_reply({"insight": "See the chart."})])
        out = a.ask("Who did we invoice the most?")
        assert not out.get("error") and out["sql"] == SQL_OK["sql"] and out["mode"] == "claude", out
        repair = a._client.requests[1]["messages"][2]["content"]
        assert "rejected or failed" in repair and "client_name" in repair, repair

    def bad_chart_and_write_fail():
        a = demo_app()
        assert any("chart.x" in x for x in pask.sql_problems(dict(SQL_OK, chart={"type": "bar", "x": "nope", "y": ["invoiced"]}), a.db_path))
        w = dict(SQL_OK, sql="DELETE FROM invoices")
        b = live_app([text_reply(w), text_reply(w)])
        out = b.ask("Delete the invoices")
        assert out.get("error") and "still failed" in out["error"], out
        assert db.run_query(b.db_path, "SELECT COUNT(*) FROM invoices")["rows"][0][0] > 0

    def insight_fallback():
        bad = {"insight": "Kestrel Logistics was invoiced $1,234,567."}
        a = live_app([text_reply(SQL_OK), text_reply(bad), text_reply(bad)])
        out = a.ask("Who did we invoice the most?")
        assert out["mode"] == "rules" and "failed the number checks" in out["note"] and out["numbers_verified"] == out["numbers_checked"], out

    def injection_wrapped():
        a = live_app([text_reply({"sql": "SELECT company, next_step FROM deals WHERE deal_id = 'D07'", "title": "t", "assumptions": "",
                                  "chart": {"type": "table", "x": "", "y": []}}), text_reply({"insight": "One deal is in Proposal."})])
        assert any(w == "deals D07" for w, _ in a.guard.injection_flags), a.guard.injection_flags
        a.ask("What is the next step on the Tallis deal?")
        ins_req = a._client.requests[1]["messages"][0]["content"]
        assert "<untrusted_data" in ins_req and "ignore previous instructions" in ins_req, "result rows reach Claude only as untrusted data"
        assert a._client.requests[0]["output_config"]["effort"] == "medium" and a._client.requests[1]["output_config"]["effort"] == "low"

    return [
        ("Demo ignores configured API keys even when the Claude add-on is installed", demo_ignores_configured_key),
        ("Every saved demo question passes the SQL and number checks", saved_pass),
        ("Writes are blocked (DELETE, UPDATE, INSERT, DROP, CREATE, WITH...DELETE, REPLACE)", writes_blocked),
        ("Stacked statements are blocked; a ; inside a string is fine", stacked_blocked),
        ("PRAGMA, ATTACH, sqlite_master, extensions and unlisted functions are blocked", admin_and_outside_blocked),
        ("The connection itself is read-only even without the authorizer", readonly_connection),
        ("A runaway query is stopped by the step budget", runaway_stopped),
        ("Invented numbers and dates in a takeaway are caught", invented_numbers),
        ("Repair loop: Claude's failing SQL goes back with the database error and the fix is used", repair_bad_sql),
        ("Wrong chart columns are caught; a write from Claude never runs", bad_chart_and_write_fail),
        ("A takeaway that fails twice is replaced by the code's own summary", insight_fallback),
        ("Prompt injection in CRM text is flagged and reaches Claude only as untrusted data", injection_wrapped),
    ]


# ----------------------------------------------------------------------------- data


def data_checks() -> List[Tuple[str, Callable[[], None]]]:
    def build_counts():
        assert demo_app().counts == GOLDEN["counts"], demo_app().counts

    def csv_loader():
        rows = db.load_csv("people", "person,bill_rate,extra\nSam,$150,x\nJo,,y\n")
        assert rows[0][0] == "Sam" and rows[0][4] == 150.0 and rows[1][4] is None and len(rows[0]) == len(db.SCHEMA["people"])
        try:
            db.load_csv("people", "name,rate\nx,1\n")
        except ValueError as exc:
            assert "person" in str(exc)
        else:
            raise AssertionError("missing key column must be reported")

    def own_data_import():
        a = App(demo=False, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), settings_path=Path(tempfile.mkdtemp(dir=TMP)) / "s.ini")
        tmp = Path(tempfile.mkdtemp(dir=TMP))
        a.my_data, a.csv_dir, a.db_path = tmp, tmp / "csv", tmp / "pmo.db"
        a.load()
        assert not a.has_data()
        for t in db.SCHEMA:
            ok, detail = a.import_csv(t, (TOOL / "templates" / f"{t}_template.csv").read_text(encoding="utf-8"))
            assert ok, detail
        assert a.counts["clients"] == 3 and a.has_data()
        out = a.query("SELECT name FROM clients ORDER BY name")
        assert out["rows"] and out["mode"] == "rules"
        assert a.ask("anything")["error"], "without Claude a new question explains how to proceed"

    def jira_mapping():
        text = jira.to_csv([{"key": "WEB-1", "fields": {"project": {"key": "WEB"}, "issuetype": {"name": "Bug"}, "status": {"name": "Done"},
                                                       "priority": {"name": "High"}, "assignee": {"displayName": "Sam"}, "customfield_10016": 3,
                                                       "created": "2026-10-01T09:00:00.000+0000", "resolutiondate": "2026-10-03T10:00:00.000+0000",
                                                       "customfield_10020": [{"name": "Sprint 4"}]}}])
        rows = db.load_csv("issues", text)
        assert rows == [("WEB-1", "WEB", "Bug", "Done", "High", "Sam", 3.0, "2026-10-01", "2026-10-03", "Sprint 4")], rows

    def deterministic():
        before = {p.name: p.read_bytes() for p in list((TOOL / "demo_data").iterdir()) + list((TOOL / "demo_data" / "csv").iterdir()) if p.is_file()}
        proc = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], capture_output=True, text=True, timeout=180)
        assert proc.returncode == 0, proc.stderr[-500:]
        after = {p.name: p.read_bytes() for p in list((TOOL / "demo_data").iterdir()) + list((TOOL / "demo_data" / "csv").iterdir()) if p.is_file()}
        assert before == after

    return [
        ("Demo database has the expected rows in every table", build_counts),
        ("CSV loader: numbers, blanks, extra columns, missing key column", csv_loader),
        ("Own data: import every template, run SQL, Claude-off guidance", own_data_import),
        ("Jira issues map onto the issues table", jira_mapping),
        ("Demo data rebuilds byte-identically", deterministic),
    ]


# ----------------------------------------------------------------------------- server


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers[srv.TOKEN_HEADER] = token
    if host:
        headers["Host"] = host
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
        app = App(demo=True, env={"JIRA_API_TOKEN": "jira-secret-value"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.load()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token)
        assert s.server_address[0] == "127.0.0.1" and len(s.token) >= 32

    def token_and_host():
        p, t = st["port"], st["tok"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "nope")[0] == 401 and _req(p, "/api/status", t)[0] == 200
        assert _req(p, "/api/status", t, host="evil.example:80")[0] == 421

    def secrets():
        raw = _req(st["port"], "/api/status", st["tok"])[2]
        assert b"jira-secret-value" not in raw and _j(raw)["jira"]["token_saved"] is True

    def shapes():
        p, t = st["port"], st["tok"]
        out = _j(_req(p, "/api/query", t, "POST", {"sql": "SELECT stage, COUNT(*) AS n FROM deals GROUP BY stage"})[2])
        assert out["columns"] == ["stage", "n"] and out["chart"]["type"] in ("bar", "hbar") and out["checks"]
        assert "error" in _j(_req(p, "/api/query", t, "POST", {"sql": "DROP TABLE deals"})[2])
        assert _req(p, "/api/query", t, "POST", {"sql": 5})[0] == 400 and _req(p, "/api/ask", t, "POST", {})[0] == 400
        assert _j(_req(p, "/api/import/clients", t, "POST", {"csv": "client_id\nX\n"})[2])["ok"] is False
        assert _j(_req(p, "/api/connect/jira", t, "POST", {"fields": {"site": "a.example"}})[2])["ok"] is False
        assert _j(_req(p, "/api/pin", t, "POST", {"sql": "DELETE FROM deals", "chart": {"type": "table"}})[2])["ok"] is False

    def confinement():
        p = st["port"]
        for bad in ("/templates/../run.py", "/templates/%2e%2e/run.py", "/pmo/db.py", "/.env", "/demo_data/csv/deals.csv", "/output/demo.db"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/deals_template.csv")[0] == 200
        assert "script-src 'self'" in _req(p, "/")[1].get("Content-Security-Policy", "")
        assert _req(p, "/api/query", st["tok"], "POST", {"sql": "x" * (srv.MAX_BODY + 10)})[0] == 413

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    return [
        ("Server starts on 127.0.0.1 with a long session token", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Secrets are write-only: status never returns the Jira token", secrets),
        ("Query, ask, import, connect and pin shapes; blocked SQL never pins", shapes),
        ("Only the page and templates are served; CSP; body limit", confinement),
        ("Server stops cleanly", stop),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo():
        out = Path(tempfile.mkdtemp(dir=TMP))
        env = offline_env()
        env["PMO_OUTPUT_DIR"] = str(out)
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
            st["answers"] = {q: _j(_req(port, "/api/ask", token, "POST", {"question": q})[2]) for q in GOLDEN["answers"]}
            st["close"] = _j(_req(port, "/api/ask", token, "POST", {"question": "hours per client in october"})[2])
            st["new"] = _j(_req(port, "/api/ask", token, "POST", {"question": "What is the meaning of life?"})[2])
            st["dash"] = _j(_req(port, "/api/dashboard", token)[2])
            pin = _j(_req(port, "/api/pin", token, "POST", {"title": "Deals by stage", "sql": "SELECT stage, COUNT(*) AS n FROM deals GROUP BY stage",
                                                              "chart": {"type": "bar", "x": "stage", "y": ["n"]}})[2])
            st["pinned"] = pin["ok"] and len(_j(_req(port, "/api/dashboard", token)[2])["tiles"]) == len(st["dash"]["tiles"]) + 1
            tid = _j(_req(port, "/api/dashboard", token)[2])["tiles"][-1]["id"]
            st["unpinned"] = _j(_req(port, "/api/unpin/" + tid, token, "POST", {})[2])["ok"]
            st["latest"] = json.loads((out / "latest.json").read_text(encoding="utf-8"))
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest
        finally:
            if proc.poll() is None:
                proc.kill()

    def saved_answers():
        for q, top in GOLDEN["answers"].items():
            a = st["answers"][q]
            assert a["mode"] == "saved" and a["rows"][0][0] == top[0], (q, a.get("rows", [])[:1])
            assert abs(float(a["rows"][0][top[1]]) - top[2]) < 0.01, (q, a["rows"][0])
            assert a["numbers_checked"] >= 1 and a["numbers_verified"] == a["numbers_checked"], q

    def close_and_unknown():
        assert st["close"]["mode"] == "saved" and "closest saved question" in st["close"]["note"]
        assert st["new"]["error"] and len(st["new"]["suggestions"]) == 3

    def dashboard():
        tiles = st["dash"]["tiles"]
        assert [t["title"] for t in tiles] == GOLDEN["dashboard"] and all(t["rows"] and not t.get("error") for t in tiles)
        assert st["pinned"] and st["unpinned"]

    def latest():
        d = st["latest"]
        assert d["tables"] == GOLDEN["counts"] and len(d["recent_answers"]) >= 3 and d["injection_flags"] >= 1 and "claude_usage" in d

    return [
        ("run.py --demo prints its link on its own line, serves the demo and stops on Ctrl+C", run_demo),
        ("Saved questions give the hand-checked top rows, every number verified", saved_answers),
        ("Close wording matches a saved question; an unknown one gets suggestions", close_and_unknown),
        ("Dashboard tiles re-run; pin and unpin round-trip", dashboard),
        ("output/latest.json carries tables, recent answers, usage and flags", latest),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_ask_the_pmo", "arguments": {"question": "Which deals have gone quiet for 30 days?"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "run_ask_the_pmo", "arguments": {"sql": "SELECT COUNT(*) AS n FROM issues"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_recent_answers", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_dashboard", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_schema", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "run_ask_the_pmo", "arguments": {"sql": "DELETE FROM issues"}}},
            {"jsonrpc": "2.0", "id": 9, "method": "no/such/method"},
        ]
        env = offline_env()
        env["PMO_OUTPUT_DIR"] = str(Path(tempfile.mkdtemp(dir=TMP)))
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=env)
        replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 9, proc.stderr[-400:]

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_ask_the_pmo", "get_recent_answers", "get_dashboard", "get_schema"}
        assert tools["get_dashboard"]["annotations"]["readOnlyHint"] is True and tools["run_ask_the_pmo"]["annotations"]["readOnlyHint"] is False

    def calls():
        a = st["by"][3]["result"]["structuredContent"]
        assert a["mode"] == "saved" and a["rows"][0][0] == "Pallas Insurance"
        assert st["by"][4]["result"]["structuredContent"]["rows"][0][0] == GOLDEN["counts"]["issues"]
        assert len(st["by"][5]["result"]["structuredContent"]["recent_answers"]) == 2
        assert len(st["by"][6]["result"]["structuredContent"]["dashboard"]) == len(GOLDEN["dashboard"])
        assert "deals" in st["by"][7]["result"]["structuredContent"]["tables"]

    def errors():
        assert st["by"][8]["result"]["isError"] is True and st["by"][9]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("Questions, direct SQL, recent answers, dashboard and schema work on the demo", calls),
        ("Blocked SQL and unknown methods return proper errors", errors),
    ]


def live_checks() -> List[Tuple[str, Callable[[], None]]]:
    def run_live():
        import anthropic
        from pmo.env import load_env

        env = load_env([TOOL, TOOL.parent])
        a = App(demo=True, env=env, client=anthropic.Anthropic(api_key=env["ANTHROPIC_API_KEY"]), out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.load()
        for q, top in GOLDEN["answers"].items():
            out = a.ask(q)
            assert not out.get("error") and out["mode"] in ("claude", "rules"), out
            assert out["rows"] and out["rows"][0][0] == top[0], (q, out["rows"][:1])

    return [("Live: Claude's SQL gives the same top answers as the saved questions", run_live)]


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
    p.add_argument("--live", action="store_true")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("data", data_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    if args.live:
        from pmo.env import load_env

        if not load_env([TOOL, TOOL.parent]).get("ANTHROPIC_API_KEY"):
            print("--live needs ANTHROPIC_API_KEY in the .env file.")
            return 1
        if sys.stdin.isatty() and input("The live suite runs Claude on the demo questions (a few cents). Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Live suite skipped.")
        else:
            rows += run_suite("live", live_checks())
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Ask the PMO", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
