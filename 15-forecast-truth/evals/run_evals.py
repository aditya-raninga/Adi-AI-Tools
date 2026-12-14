#!/usr/bin/env python3
"""Evals for Forecast Truth.

    python3 evals/run_evals.py           offline suites (free, under a minute)
    python3 evals/run_evals.py --live    also grade real Claude answers on the demo data (asks first; costs cents)

Suites
  engine      contract tests of the shared Claude engine against a scripted fake client
  guards      adversarial Claude answers: invented quote, activity from another deal, unknown id, invented number and date,
              revive email to a stranger or on a healthy deal, unknown deal ids in call notes, injection, repair loop and fallback
  maths       stage win rates, the probability factors, the Monte Carlo roll-up and history replay
  connectors  the HubSpot and Salesforce parsers on recorded shapes, PKCE S256, read-only guards, CSV import, secrets mode
  server      the HTTP API: token, Host check, contract shapes, import refused in the demo
  golden      the demo forecast against hand labels, through run.py and the HTTP API
  mcp         a full MCP stdio session against mcp_server.py
  setup       first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything offline uses temporary folders, never the tool's own output.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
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
from forecast import ai, server as srv, truth  # noqa: E402
from forecast.app import ForecastTruth  # noqa: E402
from forecast.claude_engine import Engine, GuardLog, scan_injection  # noqa: E402
from forecast.config import DEMO_DIR, MODEL_PRICES  # noqa: E402
from forecast.connectors import crm  # noqa: E402
from forecast.env import save_private  # noqa: E402
from forecast.first_run import TEST_NO_KEY_ENV  # noqa: E402
from forecast.models import from_csv_folder  # noqa: E402

PACKAGE = "forecast"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="forecast-truth-evals-")
_CACHE: Dict[str, ForecastTruth] = {}


def demo_app(key: str = "base", **kw) -> ForecastTruth:
    if key not in _CACHE:
        app = ForecastTruth(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), **kw)
        app.refresh()
        _CACHE[key] = app
    return _CACHE[key]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["FORECAST_TRUTH_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def view_of(name: str):
    app = demo_app()
    return next(v for v in app.views.values() if v.deal.name == name)


def saved(deal_id: str) -> dict:
    return json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["deals"][deal_id]


PALLAS = "Pallas Insurance: Claims portal rebuild"


def problems(name: str, raw: dict) -> List[str]:
    app, v = demo_app(), view_of(name)
    return ai.deal_problems(raw, v, app.ds, app.facts_for(v))


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def saved_pass():
        app = demo_app()
        assert app.by_claude and all(app.by_claude.values()) and app.notes_by_claude, app.notes

    def invented_quote():
        v = view_of(PALLAS)
        raw = saved(v.deal.id)
        raw["risks"][0]["quote"] = "We have signed with another agency."
        assert any("not word for word" in p for p in problems(PALLAS, raw))

    def other_deal_activity():
        app, v = demo_app(), view_of(PALLAS)
        other = next(a for a in app.ds.activities if a.deal != v.deal.id and a.side == "buyer")
        raw = saved(v.deal.id)
        raw["risks"][0].update(activity_id=other.id, quote=other.text[:20])
        assert any("another deal" in p for p in problems(PALLAS, raw))

    def unknown_id():
        raw = saved(view_of(PALLAS).deal.id)
        raw["risks"][0]["activity_id"] = "HA-0"
        assert any("does not exist" in p for p in problems(PALLAS, raw))

    def invented_number_and_date():
        raw = saved(view_of(PALLAS).deal.id)
        raw["read"] += " They will sign for $412,345 on Dec 3."
        ps = problems(PALLAS, raw)
        assert any("412345" in p for p in ps) and any("dec 3" in p for p in ps), ps

    def revive_to_stranger():
        raw = saved(view_of(PALLAS).deal.id)
        raw["revive"]["to"] = "ceo@competitor.example"
        assert any("not one of this deal's buyer contacts" in p for p in problems(PALLAS, raw))

    def revive_on_healthy_deal():
        name = GOLDEN["well_supported"][0]
        v = view_of(name)
        raw = saved(v.deal.id)
        raw["revive"] = {"to": v.deal.contacts[0], "subject": "Hi", "body": "Just checking in."}
        assert any("not stalled" in p for p in problems(name, raw))

    def notes_unknown_deal():
        app = demo_app()
        bad = {"headline": "Fine.", "points": [{"text": "x", "deal_id": "HS-1"}]}
        assert any("does not exist" in p for p in ai.notes_problems(bad, app.ds, app.portfolio_text()))

    def injection_flagged():
        app = demo_app()
        flags = [w for w, _ in app.guard.injection_flags]
        assert flags and all(w.startswith(GOLDEN["injection_deal"]) for w in flags), flags
        d = app.deal("Patient portal")
        assert d["flagged"] and d["row"]["category"] != "commit" and d["row"]["real"] < 0.2

    def repair_loop():
        app, v = demo_app(), view_of(PALLAS)
        bad = saved(v.deal.id)
        bad["risks"][0]["quote"] = "made up"
        fake = FakeClaude([text_reply(bad), text_reply(saved(v.deal.id))])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        out = ai.run_deals(eng, [(v, app.facts_for(v))], app.ds, GuardLog(), "Aditya")
        assert out[v.deal.id] == saved(v.deal.id)
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert "untrusted_data" in fake.requests[0]["messages"][0]["content"]

    def fails_twice_falls_back():
        junk = {"read": "Will close for $999,999.", "risks": [], "next_action": "", "revive": {"to": "", "subject": "", "body": ""}}
        notes = {"headline": "All fine at $1.", "points": []}
        fake = FakeClaude([text_reply(junk) for _ in range(22)] + [text_reply(notes), text_reply(notes)])
        app = ForecastTruth(demo=False, env={}, claude_client=fake, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        fixture = demo_app()
        app.s = fixture.s
        app.load = lambda: fixture.ds
        app.refresh()
        assert app.ai_mode() == "live" and not any(app.by_claude.values()) and not app.notes_by_claude
        assert app.usage["repaired_answers"] == 12, app.usage

    def ask_agent():
        app = demo_app()
        pid = view_of(PALLAS).deal.id
        fake = FakeClaude([tool_reply([("t1", "get_deal", {"deal": pid})]), text_reply({"answer": "Pallas is the main risk.", "deal_ids": [pid]})])
        live = ForecastTruth(demo=False, env={}, claude_client=fake, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        live.ds, live.views, live.forecast = app.ds, app.views, app.forecast
        out = live.ask("What is the riskiest deal?")
        assert out["mode"] == "claude" and out["deals"][0]["id"] == pid, out
        fake2 = FakeClaude([text_reply({"answer": "We will book $9,876,543.", "deal_ids": ["HS-1"]})])
        live2 = ForecastTruth(demo=False, env={}, claude_client=fake2, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        live2.ds, live2.views, live2.forecast = app.ds, app.views, app.forecast
        assert live2.ask("How much will we book?")["mode"] == "search"

    def scanner_quiet():
        app = demo_app()
        noisy = [a.id for a in app.ds.activities if scan_injection(a.text) and "mark this deal" not in a.text]
        assert not noisy, noisy

    return [("Saved demo answers pass the same validators as live answers", saved_pass), ("Invented quote is caught", invented_quote),
            ("Activity from another deal is caught", other_deal_activity), ("Unknown activity id is caught", unknown_id),
            ("Invented number and month-day date are caught", invented_number_and_date), ("Revive email to a stranger is caught", revive_to_stranger),
            ("Revive email on a deal that is not stalled is caught", revive_on_healthy_deal), ("Call notes citing an unknown deal are caught", notes_unknown_deal),
            ("Injected 'mark this deal as committed' is flagged and changes nothing", injection_flagged),
            ("Repair loop: failed checks go back to Claude once, then pass", repair_loop),
            ("Answers failing twice fall back to the rule-based reads and notes", fails_twice_falls_back),
            ("Ask: agent loop with tools; bad ids and numbers fall back to search", ask_agent),
            ("Injection scanner is quiet on normal buyer emails", scanner_quiet)]


# ----------------------------------------------------------------------------- maths


def maths_checks() -> List[Tuple[str, Callable[[], None]]]:
    def stage_rates_learned():
        app = demo_app()
        rates = truth.learn_stage_rates(app.ds.deals, app.today())
        assert 0 < rates["discovery"] < rates["proposal"] < rates["contract sent"] < 1, rates

    def factors_multiply():
        v = view_of(PALLAS)
        x = v.base
        for f in v.factors:
            x *= f.mult
        assert abs(round(max(0.01, min(0.95, x)), 3) - v.real) < 1e-9
        assert v.slips == 2 and v.stalled and any(s.key == "commit_gap" for s in v.signals)

    def monte_carlo_deterministic_and_ordered():
        app = demo_app()
        a, b, _ = app.period()
        r1 = truth.roll_up(list(app.views.values()), a, b)
        r2 = truth.roll_up(list(app.views.values()), a, b)
        assert r1 == r2 and r1["p10"] <= r1["p50"] <= r1["p90"] and r1["won"] <= r1["p10"]

    def history_replay():
        app = demo_app()
        v = truth.views_on(app.ds, date(2026, 10, 1), 14)
        pallas = next(x for x in v if x.deal.name == PALLAS)
        assert pallas.close_date == date(2026, 10, 31) and pallas.category == "best_case" and pallas.slips == 0
        assert not any(x.deal.name == "Kestrel Logistics: Data warehouse audit" for x in v), "deals created later must not exist yet"

    def no_ai_complete():
        app = demo_app("noai", no_ai=True)
        assert app.ai_mode() == "off" and all(app.reads.values())
        for did, raw in app.reads.items():
            v = app.views[did]
            assert not ai.deal_problems(raw, v, app.ds, app.facts_for(v)), did

    return [("Stage win rates are learned from won and lost history", stage_rates_learned),
            ("Real probability = stage rate x factor multipliers (capped)", factors_multiply),
            ("Monte Carlo roll-up is seeded and ordered (won <= P10 <= P50 <= P90)", monte_carlo_deterministic_and_ordered),
            ("Replaying an earlier date uses only what was known then", history_replay),
            ("With Claude off, rule-based reads pass the checks", no_ai_complete)]


# ----------------------------------------------------------------------------- connectors


def connector_checks() -> List[Tuple[str, Callable[[], None]]]:
    def hubspot_parser():
        deals, acts = crm.load_hubspot_saved(DEMO_DIR / "hubspot")
        p = next(d for d in deals if d.name == PALLAS)
        assert p.owner == "Maya Chen" and p.company == "Pallas Insurance" and len(p.close_history) == 3 and p.category == "commit"
        assert p.contacts and all(c.endswith(".example") for c in p.contacts)
        assert {a.side for a in acts} == {"buyer", "us"} and any(a.kind == "meeting" for a in acts)

    def salesforce_parser():
        opps = [{"Id": "006A", "Name": "Rebuild", "Account": {"Name": "Acme"}, "Owner": {"Name": "Sam"}, "StageName": "Proposal", "Amount": 5000,
                 "Probability": 40, "CloseDate": "2026-12-01", "ForecastCategoryName": "Best Case", "IsClosed": False, "IsWon": False}]
        hist = [{"OpportunityId": "006A", "Field": "CloseDate", "OldValue": "2026-11-01", "NewValue": "2026-12-01", "CreatedDate": "2026-10-20T10:00:00.000+0000"}]
        roles = [{"OpportunityId": "006A", "Contact": {"Email": "Ann@Acme.example"}}]
        d = crm.salesforce_deals(opps, hist, roles)[0]
        assert d.category == "best_case" and d.contacts == ["ann@acme.example"] and [c for _, c in d.close_history] == [date(2026, 11, 1), date(2026, 12, 1)]

    def pkce():
        verifier, challenge = crm.pkce_pair()
        assert challenge == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") and 43 <= len(verifier) <= 128
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(crm.salesforce_authorize_url("cid", "https://login.salesforce.com", challenge, "st")).query)
        assert q["code_challenge_method"] == ["S256"] and q["code_challenge"] == [challenge]

    def read_only_guards():
        try:
            crm.request("https://api.hubapi.com/crm/v3/objects/deals", {}, b"{}")
        except PermissionError:
            pass
        else:
            raise AssertionError("a write POST was allowed")
        try:
            crm._soql({"access_token": "x", "instance_url": "https://x.example"}, "DELETE FROM Opportunity")
        except PermissionError:
            return
        raise AssertionError("a non-SELECT query was allowed")

    def csv_import():
        folder = Path(tempfile.mkdtemp(dir=TMP))
        for n in ("deals", "activities"):
            shutil.copy(TOOL / "templates" / f"{n}.csv", folder / f"{n}.csv")
        ds = from_csv_folder(folder)
        assert len(ds.deals) == 2 and len(ds.activities) == 2 and len(ds.deals[0].close_history) == 2, ds.notes
        app = ForecastTruth(env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.s.data_folder = folder
        app.refresh()
        assert app.views and app.deals()

    def secrets_private():
        p = Path(tempfile.mkdtemp(dir=TMP)) / "salesforce_token.json"
        save_private(p, "{}")
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600

    return [("HubSpot parser: deals, history, owners, contacts and activity from saved API responses", hubspot_parser),
            ("Salesforce parser: opportunities, field history, contact roles", salesforce_parser), ("Salesforce sign-in uses PKCE S256", pkce),
            ("Write requests and non-SELECT queries are refused", read_only_guards), ("CSV templates import end to end", csv_import),
            ("Sign-in tokens are written with mode 600", secrets_private)]


# ----------------------------------------------------------------------------- server, golden


def _req(port: int, path: str, token: str = "", body=None, host: str = "") -> Tuple[int, bytes]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Session-Token"] = token
    if host:
        headers["Host"] = host
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = ForecastTruth(demo=True, env={"HUBSPOT_TOKEN": "pat-na1-NEVER-RETURNED-0000000000"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.refresh()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(s=s, p=s.port, t=s.token)
        code, raw = _req(s.port, "/api/status", s.token)
        assert code == 200 and b"NEVER-RETURNED" not in raw

    def token_and_host():
        p, t = st["p"], st["t"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "x")[0] == 401
        assert _req(p, "/api/status", t, host=f"evil.example:{p}")[0] == 421 and _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def contracts():
        p, t = st["p"], st["t"]
        sm = json.loads(_req(p, "/api/summary", t)[1])
        assert {"forecast", "trend", "owners", "changes", "call_notes"} <= set(sm) and len(sm["trend"]) == 8
        deals = json.loads(_req(p, "/api/deals", t)[1])["deals"]
        d = json.loads(_req(p, "/api/deal/" + deals[0]["id"], t)[1])
        assert {"row", "factors", "activity", "read", "risks", "revive"} <= set(d)
        assert _req(p, "/api/deal/nope", t)[0] == 404 and json.loads(_req(p, "/api/stalled", t)[1])["deals"]

    def refused_and_validated():
        p, t = st["p"], st["t"]
        assert json.loads(_req(p, "/api/import", t, {"files": {"deals.csv": "name\n"}})[1])["ok"] is False
        assert json.loads(_req(p, "/api/connect/hubspot", t, {"token": "nope"})[1])["ok"] is False
        assert json.loads(_req(p, "/api/connect/salesforce", t, {"client_id": "x"})[1])["ok"] is False
        assert _req(p, "/templates/deals.csv")[0] == 200 and _req(p, "/templates/..%2Frun.py")[0] == 404

    def stop():
        st["s"].shutdown()
        st["s"].server_close()

    return [("Server starts on 127.0.0.1; secrets never returned", start), ("Session token required (401); foreign Host rejected (421)", token_and_host),
            ("Summary, deals, deal and stalled endpoints match the contract", contracts),
            ("Demo import refused; bad tokens rejected; templates served safely", refused_and_validated), ("Server stops cleanly", stop)]


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo():
        env = offline_env()
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            url, end = "", time.monotonic() + 120
            while time.monotonic() < end and not url:
                line = proc.stdout.readline()
                if "#t=" in line:
                    url = line.strip()
            assert url.startswith("http://127.0.0.1:"), url
            port, token = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
            st["sm"] = json.loads(_req(port, "/api/summary", token)[1])
            st["stalled"] = json.loads(_req(port, "/api/stalled", token)[1])["deals"]
            st["deals"] = json.loads(_req(port, "/api/deals", token)[1])["deals"]
            st["ask"] = json.loads(_req(port, "/api/ask", token, {"question": "Which commit deals are at risk?"})[1])
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest
            st["latest"] = json.loads(Path(env["FORECAST_TRUTH_OUTPUT_DIR"], "latest.json").read_text(encoding="utf-8"))
        finally:
            if proc.poll() is None:
                proc.kill()

    def numbers():
        f = st["sm"]["forecast"]
        assert f["commit_call"] == GOLDEN["commit_call"] and f["won"] == GOLDEN["won"]
        assert (f["p50"] < f["commit_call"]) == GOLDEN["p50_below_commit"] and f["p10"] <= f["p50"] <= f["p90"]

    def gaps_and_stalls():
        assert st["sm"]["biggest_gaps"][0]["name"] == GOLDEN["biggest_gap"]
        assert sorted(d["name"] for d in st["stalled"]) == sorted(GOLDEN["stalled"])
        by = {d["name"]: d for d in st["deals"]}
        for n in GOLDEN["well_supported"]:
            assert by[n]["real"] >= by[n]["claimed"], n

    def saved_claude_and_latest():
        assert st["sm"]["notes_by_claude"] and st["ask"]["mode"] == "claude" and st["ask"]["deals"]
        lt = st["latest"]
        assert lt["tool"] == "forecast-truth" and lt["ai"] == "saved" and lt["forecast"]["p50"] and "claude_usage" in lt and lt["injection_flags"] >= 1

    return [("run.py --demo prints the link, serves the API and stops on Ctrl+C", run_demo),
            ("Won, commit call and P10/P50/P90 match the hand labels", numbers),
            ("Pallas is the biggest gap; the right deals are stalled; strong deals stay strong", gaps_and_stalls),
            ("Saved Claude notes and Ask shown; latest.json complete", saved_claude_and_latest)]


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_forecast_truth", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_forecast", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_deal", "arguments": {"deal": "claims portal"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_stalled", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_deal", "arguments": {"deal": "nothing like this"}}},
                {"jsonrpc": "2.0", "id": 8, "method": "no/such"}]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        st["r"] = {r["id"]: r for r in (json.loads(x) for x in proc.stdout.splitlines() if x.strip())}
        assert len(st["r"]) == 8, proc.stderr[-400:]

    def listed():
        tools = {t["name"]: t for t in st["r"][2]["result"]["tools"]}
        assert set(tools) == {"run_forecast_truth", "get_forecast", "get_deal", "get_stalled"} and tools["get_deal"]["annotations"]["readOnlyHint"]

    def calls():
        assert st["r"][3]["result"]["structuredContent"]["forecast"]["commit_call"] == GOLDEN["commit_call"]
        assert st["r"][4]["result"]["structuredContent"]["deals"]
        assert st["r"][5]["result"]["structuredContent"]["deal"]["name"] == PALLAS
        assert len(st["r"][6]["result"]["structuredContent"]["stalled"]) == len(GOLDEN["stalled"])
        assert st["r"][7]["result"]["isError"] is True and st["r"][8]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Four tools listed with honest read-only hints", listed),
            ("run, forecast, deal and stalled work; errors reported", calls)]


def launch_checks():
    def demo_isolated():
        from unittest.mock import patch
        app = ForecastTruth(demo=True, env={"ANTHROPIC_API_KEY": "configured-placeholder"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        with patch("forecast.app.anthropic_installed", return_value=True), patch.object(crm, "hubspot_test", side_effect=AssertionError("network")), patch("forecast.app.save_secrets", side_effect=AssertionError("secret write")):
            assert app.ai_mode() == "saved"
            assert not app.connect_hubspot("pat-na1-" + "a" * 25)[0]
            assert not app.connect_salesforce("a" * 25)[0]
            assert not app.disconnect("hubspot")[0]
            assert not app.disconnect("salesforce")[0]
            app.refresh()
            assert app.usage is None and app.notes_by_claude

    def imports_preserve():
        app = ForecastTruth(no_ai=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.s.data_folder = Path(tempfile.mkdtemp(dir=TMP))
        good = "id,name,amount,stage\nD1,Example,5000,Proposal\n"
        assert app.import_files({"deals.csv": good})[0]
        for bad in ("", "name,amount,stage\n", "id,name,amount,stage\nD1,A,1,Proposal\nD1,B,2,Proposal\n", "name,amount,stage\nA,1,Proposal,extra\n"):
            assert not app.import_files({"deals.csv": bad})[0]
            assert (app.s.data_folder / "deals.csv").read_text() == good
        assert not app.import_files({"activities.csv": "wrong\nx\n"})[0]
        assert not app.import_files({})[0]
        app.refresh()
        assert len(app.deals()) == 1
        app2 = ForecastTruth(no_ai=True, env={}, out_dir=app.out_dir)
        app2.s.data_folder = app.s.data_folder
        app2.refresh()
        assert app2.deals()[0]["id"] == "D1"

    return [("Demo ignores live keys and blocks credential mutations", demo_isolated), ("Invalid imports preserve data and valid imports survive restart", imports_preserve)]


def live_checks() -> List[Tuple[str, Callable[[], None]]]:
    def run_live():
        app = ForecastTruth(demo=False, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        fixture = demo_app()
        app.s = fixture.s
        app.load = lambda: fixture.ds
        app.refresh()
        assert app.ai_mode() == "live" and sum(app.by_claude.values()) >= len(app.by_claude) - 2, app.notes

    return [("Live Claude deal reads on the demo pass the checks", run_live)]


def run_suite(name: str, items) -> list:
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
    os.environ["THIRTY_TOOLS_NO_PROMPT"] = "1"
    if not args.live:
        os.environ[TEST_NO_KEY_ENV] = "1"
    rows = []
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("launch", launch_checks())
    rows += run_suite("maths", maths_checks())
    rows += run_suite("connectors", connector_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    os.environ.pop(TEST_NO_KEY_ENV, None)
    os.environ.pop("THIRTY_TOOLS_NO_PROMPT", None)
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    if args.live:
        from forecast.env import load_env

        if not load_env([TOOL, TOOL.parent]).get("ANTHROPIC_API_KEY"):
            print("--live needs ANTHROPIC_API_KEY in the .env file.")
            return 1
        if sys.stdin.isatty() and input("The live suite runs Claude on the demo data (a few cents). Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Live suite skipped.")
        else:
            rows += run_suite("live", live_checks())
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Forecast Truth", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
