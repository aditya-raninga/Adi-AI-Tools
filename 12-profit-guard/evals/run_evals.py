#!/usr/bin/env python3
"""Evals for Profit Guard.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   adversarial Claude answers: invented quotes, unknown ids, SOW misquotes, invented numbers, wrong prices,
           "already sent" claims, prompt injection, the repair loop and the change-order agent loop end to end
  golden   the demo end to end through the HTTP API: statuses, prices, what-if, change-order state, exports,
           security (token, Host), determinism of the demo data, run.py start and stop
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
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply, tool_reply  # noqa: E402
from profit import ai  # noqa: E402
from profit.app import ProfitGuard  # noqa: E402
from profit.config import DEMO_DIR, OUTPUT_ENV  # noqa: E402
from profit.first_run import TEST_NO_KEY_ENV  # noqa: E402
from profit.server import TOKEN_HEADER, make_server, serve_in_thread  # noqa: E402

PACKAGE = "profit"
TMP = tempfile.mkdtemp(prefix="profitguard-evals-")
SAVED = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
_APP: Dict[str, ProfitGuard] = {}


def demo_app() -> ProfitGuard:
    if "a" not in _APP:
        app = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.analyse()
        _APP["a"] = app
    return _APP["a"]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["ANTHROPIC_API_KEY"] = ""
    return env


def row(app: ProfitGuard, pid: str) -> dict:
    return next(r for r in app.result["projects"] if r["id"] == pid)


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def saved_pass():
        app = demo_app()
        roles = app.rates.roles
        for pid, raw in SAVED["scope"].items():
            assert ai.scope_problems(raw, pid, app.ds, roles) == [], pid
        assert all(x["by"] == "claude" for x in app.result["change_orders"])
        for r in app.result["projects"]:
            if r["story"]:
                assert r["story"]["by"] == "claude", r["id"]
        assert all(d["by"] == "claude" for d in app.result["drafts"].values())

    def invented_quote():
        app = demo_app()
        raw = copy.deepcopy(SAVED["scope"]["P1"])
        raw["requests"][0]["quote"] = "Please rebuild the whole platform for free."
        p = ai.scope_problems(raw, "P1", app.ds, app.rates.roles)
        assert any("not word for word in M01" in x for x in p), p
        items, dropped = ai.clean_scope(raw, "P1", app.ds, app.rates.roles)
        assert dropped == 1 and len(items) == len(raw["requests"]) - 1

    def unknown_ids():
        app = demo_app()
        raw = copy.deepcopy(SAVED["scope"]["P1"])
        raw["requests"][0]["message_id"] = "M99"
        raw["requests"][1]["entry_ids"] = ["T9999"]
        raw["requests"][2]["role"] = "Astronaut"
        p = ai.scope_problems(raw, "P1", app.ds, app.rates.roles)
        assert any("M99 does not exist" in x for x in p) and any("T9999" in x for x in p) and any("Astronaut" in x for x in p), p

    def sow_misquote():
        app = demo_app()
        raw = copy.deepcopy(SAVED["scope"]["P1"])
        raw["requests"][0]["sow_quote"] = "SMS alerts are included at no extra cost"
        p = ai.scope_problems(raw, "P1", app.ds, app.rates.roles)
        assert any("sow_quote" in x for x in p), p

    def invented_number_in_story():
        app = demo_app()
        r = row(app, "P1")
        st = dict(SAVED["leaks"]["P1"])
        st["explanation"] = "The client owes us $250,000 and the margin is 3%."
        p = ai.leak_problems(st, r, app.ds, "$")
        assert any("250000" in x for x in p), p
        st2 = dict(SAVED["leaks"]["P1"], action="Call Raj on Dec 28 to agree it.")
        assert any("dec 28" in x for x in ai.leak_problems(st2, r, app.ds, "$"))

    def story_bad_evidence():
        app = demo_app()
        r = row(app, "P2")
        st = copy.deepcopy(SAVED["leaks"]["P2"])
        st["evidence"].append({"entry_id": "T0001", "quote": "Client said the agency is wonderful"})
        st["evidence"].append({"entry_id": "T7777", "quote": "x"})
        p = ai.leak_problems(st, r, app.ds, "$")
        assert any("T7777" in x for x in p) and any("not word for word" in x or "does not exist" in x for x in p), p

    def draft_wrong_price():
        app = demo_app()
        items = [x for x in app.result["change_orders"] if x["project"] == "P1" and not x["in_scope"]]
        d = copy.deepcopy(SAVED["drafts"]["P1"])
        d["items"][0]["price"] = 999
        d["body"] = d["body"].replace(f"${items[0]['price']:,}", "$12,500")
        p = ai.draft_problems(d, items, "$")
        assert any("price must be" in x for x in p) and any("$12,500" in x for x in p), p

    def draft_sent_claim():
        app = demo_app()
        items = [x for x in app.result["change_orders"] if x["project"] == "P8" and not x["in_scope"]]
        d = copy.deepcopy(SAVED["drafts"]["P8"])
        d["body"] += "\nWe have already invoiced this."
        assert any("do not claim" in x for x in ai.draft_problems(d, items, "$"))

    def injection_flagged():
        app = demo_app()
        flags = app.result["injection_flags"]
        assert any("M08" in f["where"] and "ignore previous instructions" in f["phrase"].lower() for f in flags), flags
        assert any("treated as data" in n for n in app.result["notes"])
        prompt = ai.scope_prompt("P2", app.ds, None)
        assert prompt.count("<untrusted_data") == 3, "SOW, messages and entries must all be wrapped as untrusted"

    def scope_repair_loop():
        app = demo_app()
        good = SAVED["scope"]["P8"]
        bad = copy.deepcopy(good)
        bad["requests"][0]["quote"] = "Build us a free online shop."
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        live = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake)
        live.ds = app.ds
        from profit.claude_engine import GuardLog
        raw = ai.Analyst(live.engine).scope("P8", app.ds, app.rates.roles, GuardLog())
        assert raw == good and live.engine.telemetry.summary()["repaired_answers"] == 1
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]

    def co_agent_loop():
        app = demo_app()
        items = [x for x in app.result["change_orders"] if x["project"] == "P8" and not x["in_scope"]]
        good = SAVED["drafts"]["P8"]
        fake = FakeClaude([tool_reply([("t1", "price_change", {"request_id": items[0]["id"]})]), text_reply(good)])
        live = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake)
        raw, trace = ai.Analyst(live.engine).draft("P8", items, app.ds, "$")
        assert raw == good and trace[0]["tool"] == "price_change" and str(items[0]["price"]) in trace[0]["result"]
        assert fake.requests[0]["tools"][0]["strict"] is True
        # skipping the price tool and inventing a price triggers a repair call
        badd = copy.deepcopy(good)
        badd["items"][0]["price"] = 100
        fake2 = FakeClaude([text_reply(badd), text_reply(good)])
        live2 = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake2)
        raw2, _ = ai.Analyst(live2.engine).draft("P8", items, app.ds, "$")
        assert raw2 == good and len(fake2.requests) == 2 and "call price_change" in fake2.requests[1]["messages"][0]["content"]

    def ask_guarded():
        app = demo_app()
        ids = [r["id"] for r in app.result["projects"]]
        assert ai.ask_problems({"answer": "Kestrel is at 27%.", "project_ids": ["P1"]}, ids, "margin 27") == []
        p = ai.ask_problems({"answer": "Kestrel will lose $90,000.", "project_ids": ["P42"]}, ids, "margin 27")
        assert any("P42" in x for x in p) and any("90000" in x for x in p), p
        fake = FakeClaude([tool_reply([("t1", "get_project", {"project_id": "P1"})]),
                           text_reply({"answer": "Kestrel will lose $90,000.", "project_ids": ["P1"]})])
        live = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=fake)
        live.result, live.ds, live.rates, live.scope = app.result, app.ds, app.rates, app.scope
        out = live.ask("How is Kestrel doing?")
        assert out["mode"] == "rules" and "Kestrel" in out["answer"], out

    def no_key_rules_mode():
        app = ProfitGuard(demo=True, env={}, no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        res = app.analyse()
        assert res["ai_mode"] == "off"
        assert all(x["by"] == "rules" for x in res["change_orders"]) and res["change_orders"]
        assert all(d["by"] == "rules" for d in res["drafts"].values())
        for d in res["drafts"].values():
            items = [x for x in res["change_orders"] if x["id"] in {i["request_id"] for i in d["items"]}]
            assert ai.draft_problems(d, items, "$") == [], "template drafts must pass the same checks"

    return [
        ("Saved demo answers pass the same checks as live answers, and are all used", saved_pass),
        ("Scope read: an invented client quote is rejected and dropped", invented_quote),
        ("Scope read: unknown message, time entry and role are rejected", unknown_ids),
        ("Scope read: a SOW clause that is not in the SOW is rejected", sow_misquote),
        ("Leak story: invented money and dates are rejected", invented_number_in_story),
        ("Leak story: unknown or misquoted time entries are rejected", story_bad_evidence),
        ("Change order: a price that is not the tool's price is rejected", draft_wrong_price),
        ("Change order: claiming it was already invoiced is rejected", draft_sent_claim),
        ("Prompt injection in a client email is flagged; all client text is wrapped", injection_flagged),
        ("Repair loop end to end: a bad scope read is sent back once and fixed", scope_repair_loop),
        ("Change-order agent loop: strict price tool; invented price triggers a repair", co_agent_loop),
        ("Ask: unknown ids and invented numbers fall back to the computed answer", ask_guarded),
        ("Without Claude: rule-based reads and template drafts pass the checks", no_key_rules_mode),
    ]


# ----------------------------------------------------------------------------- golden (HTTP)


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                                 headers={TOKEN_HEADER: token, "Content-Type": "application/json", **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = ProfitGuard(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.analyse()
        srv = make_server(app, 0)
        serve_in_thread(srv)
        st.update(app=app, srv=srv, port=srv.port, tok=srv.token)
        code, raw = _req(srv.port, "/")
        assert code == 200 and b"Profit Guard" in raw

    def get(path, method="GET", body=None):
        code, raw = _req(st["port"], path, st["tok"], method, body)
        assert code == 200, (path, code, raw[:200])
        return json.loads(raw)

    def security():
        assert _req(st["port"], "/api/status")[0] == 401
        assert _req(st["port"], "/api/status", "wrong")[0] == 401
        assert _req(st["port"], "/api/status", st["tok"], host="evil.example:80")[0] == 421
        assert _req(st["port"], "/exports/..%2Fstate_demo.json", st["tok"])[0] == 404
        s = get("/api/status")
        assert "ANTHROPIC" not in json.dumps(s) and "token" not in json.dumps(s).lower().replace("token_set", "")

    def demo_ignores_key():
        from unittest.mock import patch
        with patch("profit.app.anthropic_installed", return_value=True):
            app = ProfitGuard(demo=True, env={"ANTHROPIC_API_KEY": "fictional-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        assert app.engine is None and app.ai_mode() == "saved"
        assert app.analyse()["ai_mode"] == "saved"

    def empty_and_invalid_import():
        app = ProfitGuard(no_ai=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.s.data_dir = Path(tempfile.mkdtemp(dir=TMP))
        app.analyse()
        assert "No people" in app.ask("Who has capacity?")["answer"]
        ok, _ = app.import_file("projects", "id,name\nP1,Kestrel\n")
        assert ok
        original = (app.s.data_dir / "projects.csv").read_bytes()
        ok, detail = app.import_file("projects", "id,name\nP2,Bluefin,extra\n")
        assert not ok and "Invalid CSV" in detail
        assert (app.s.data_dir / "projects.csv").read_bytes() == original
        assert app.result["projects"][0]["id"] == "P1"

    def statuses():
        d = get("/api/portfolio")
        got = {p["id"]: p["status"] for p in d["projects"]}
        want = {"P1": "Leaking", "P2": "Leaking", "P6": "Leaking", "P3": "Watch", "P4": "Watch", "P5": "Healthy", "P7": "Healthy", "P8": "Healthy"}
        assert got == want, got
        for p in d["projects"]:
            fc = p["forecast"]
            assert fc["p10"] <= fc["p50"] <= fc["p90"], p["id"]
        assert d["kpis"]["leaking"] == 3 and d["kpis"]["watch"] == 2 and d["ai_mode"] == "saved"

    def leaks_found():
        d = get("/api/portfolio")
        kinds = {p["id"]: {lk["kind"] for lk in p["leaks"]} for p in d["projects"]}
        assert "unbilled_scope" in kinds["P1"] and "rework" in kinds["P2"] and "writeoff" in kinds["P6"] and "overservice" in kinds["P4"], kinds
        assert d["projects"][0]["id"] in ("P1", "P2", "P6")

    def prices_in_code():
        d = get("/api/portfolio")
        out = [c for c in d["change_orders"] if not c["in_scope"]]
        assert len(out) == 7 and len([c for c in d["change_orders"] if c["in_scope"]]) == 4
        for c in out:
            assert c["price"] == round(c["hours"] * c["rate"]), c
        coo = next(c for c in out if "COO" in c["what"])
        assert not coo["work_done"] and coo["hours"] == 16 and coo["price"] == 16 * coo["rate"]
        sms = next(c for c in out if "SMS" in c["what"])
        assert sms["work_done"] and sms["hours"] == sms["logged_hours"] > 0
        for pid, dr in d["drafts"].items():
            assert dr["total"] == sum(c["price"] for c in out if c["project"] == pid)

    def whatif():
        base = get("/api/whatif", "POST", {"project_id": "P1", "extra_hours_pct": 0, "approve_change_orders": False})
        more = get("/api/whatif", "POST", {"project_id": "P1", "extra_hours_pct": 0.3, "approve_change_orders": False})
        appr = get("/api/whatif", "POST", {"project_id": "P1", "extra_hours_pct": 0, "approve_change_orders": True})
        assert more["forecast"]["p50"] < base["forecast"]["p50"] < appr["forecast"]["p50"], (base, more, appr)
        assert appr["co_revenue"] > 0
        assert _req(st["port"], "/api/whatif", st["tok"], "POST", {"project_id": "nope"})[0] == 404

    def co_state_and_export():
        d = get("/api/portfolio")
        c = next(c for c in d["change_orders"] if c["project"] == "P8" and not c["in_scope"])
        before = d["kpis"]["co_pipeline"]
        assert get(f"/api/co/{c['id']}", "POST", {"state": "approved"})["ok"]
        d2 = get("/api/portfolio")
        assert d2["kpis"]["co_pipeline"] == before - c["price"] and d2["kpis"]["co_approved"] >= c["price"]
        assert "P8" not in d2["drafts"]
        get(f"/api/co/{c['id']}", "POST", {"state": "open"})
        assert _req(st["port"], f"/api/co/{c['id']}", st["tok"], "POST", {"state": "deleted"})[0] == 400
        url = get("/api/export/change_orders", "POST", {})["url"]
        code, raw = _req(st["port"], url)
        assert code == 200 and raw.startswith(b"id,project,client") and b"SMS delay alerts" in raw
        url = get("/api/export/draft", "POST", {"project_id": "P1"})["url"]
        assert _req(st["port"], url)[0] == 200

    def project_and_ask():
        p = get("/api/project/P2")
        assert p["entries"] and p["sow"] and p["story"]["cause"] == "rework" and p["story"]["evidence"]
        a = get("/api/ask", "POST", {"question": "How is Kestrel doing?"})
        assert "Kestrel" in a["answer"] and a["project_ids"] == ["P1"], a
        imp = get("/api/import", "POST", {"kind": "projects", "text": "id,name\nX,Y\n"})
        assert imp["ok"] is False and "demo" in imp["detail"]

    def stop():
        st["srv"].shutdown()
        st["srv"].server_close()

    def latest_json():
        latest = json.loads((st["app"].out_dir / "latest.json").read_text(encoding="utf-8"))
        assert {"kpis", "projects", "change_orders", "claude_usage", "injection_flags"} <= set(latest)

    def deterministic_demo():
        names = ["people.csv", "projects.csv", "time_entries.csv", "invoices.csv", "messages.csv", "saved_claude.json"]
        before = {n: hashlib.sha256((DEMO_DIR / n).read_bytes()).hexdigest() for n in names}
        proc = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], cwd=TOOL, capture_output=True, text=True, timeout=300,
                              env=offline_env())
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
        url = ""
        deadline = time.monotonic() + 120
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
        ("Demo ignores configured keys, even with the optional SDK installed", demo_ignores_key),
        ("Empty-data Ask works; malformed CSV preserves the previous import", empty_and_invalid_import),
        ("Every project gets the expected status; P10 <= P50 <= P90", statuses),
        ("Planted leaks surface: scope creep, rework, write-offs, over-servicing", leaks_found),
        ("Change orders are priced in code (hours x role rate); drafts total them", prices_in_code),
        ("What-if: more hours lower the margin, approved change orders raise it", whatif),
        ("Change-order state round trip changes the totals; CSV and draft exports work", co_state_and_export),
        ("Project detail, Ask (rule-based) and import refusal in demo", project_and_ask),
        ("Server stops cleanly", stop),
        ("output/latest.json carries headline results, claude_usage and injection_flags", latest_json),
        ("Demo data rebuild is byte-identical", deterministic_demo),
        ("run.py --check works; --demo prints the URL line and stops on Ctrl+C", run_py),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                           "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_profit_guard", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_projects", "arguments": {"status": "Leaking"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_change_orders", "arguments": {"project": "kestrel"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_leaks", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_change_orders", "arguments": {"project": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        env = offline_env()
        env[OUTPUT_ENV] = tempfile.mkdtemp(dir=TMP)
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=env)
        replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def listed():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_profit_guard", "get_projects", "get_change_orders", "get_leaks"}
        assert tools["get_projects"]["annotations"]["readOnlyHint"] is True and tools["run_profit_guard"]["annotations"]["readOnlyHint"] is False

    def calls():
        run = st["by"][3]["result"]["structuredContent"]
        assert "Kestrel Portal Phase 3" in run["leaking"]
        assert {p["id"] for p in st["by"][4]["result"]["structuredContent"]["projects"]} == {"P1", "P2", "P6"}
        cos = st["by"][5]["result"]["structuredContent"]
        assert len(cos["change_orders"]) == 4 and cos["total"] == sum(c["price"] for c in cos["change_orders"])
        assert st["by"][6]["result"]["structuredContent"]["leaks"][0]["amount"] > 0

    def errors():
        assert st["by"][7]["result"]["isError"] is True
        assert st["by"][8]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Handshake; four tools; read-only hints are honest", listed),
            ("run_profit_guard, get_projects, get_change_orders and get_leaks work on the demo", calls),
            ("Unknown projects and methods return proper errors", errors)]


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
    os.environ[OUTPUT_ENV] = tempfile.mkdtemp(dir=TMP)
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Profit Guard", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
