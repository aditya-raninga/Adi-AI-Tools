#!/usr/bin/env python3
"""Evals for Engineering Flow.

    python3 evals/run_evals.py           offline suites (free, under a minute)
    python3 evals/run_evals.py --live    also grade a real Claude flow review on the demo data (asks first; costs cents)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   adversarial Claude answers: invented numbers, records, metrics and dates, prompt injection, the repair loop
  metrics  the DORA and flow maths on small hand-made data, the GitHub and Jira normalisers, CSV import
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
from flow import insights, server as srv  # noqa: E402
from flow.app import App  # noqa: E402
from flow.claude_engine import Engine, GuardLog  # noqa: E402
from flow.config import MODEL_PRICES  # noqa: E402
from flow.connectors import files, github, jira  # noqa: E402
from flow.first_run import TEST_NO_KEY_ENV  # noqa: E402
from flow.metrics import band_cfr, band_deploys, band_lead, band_mttr, compute  # noqa: E402
from flow.models import PR, Dataset, Deploy, Incident, Issue, link_deploys  # noqa: E402

PACKAGE = "flow"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="flow-evals-")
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


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def r_ds():
        a = demo_app()
        return a.metrics("", 12), a.ds

    def with_detail(text: str, **over) -> dict:
        x = json.loads(json.dumps(saved()["explain"]))
        x["findings"][0]["detail"] = text
        x["findings"][0].update(over)
        return x

    def baseline():
        r, ds = r_ds()
        assert insights.explain_problems(saved()["explain"], r, ds) == []

    def invented_number():
        r, ds = r_ds()
        p = insights.explain_problems(with_detail("Pickup takes 97.3 hours and costs 48,000 dollars."), r, ds)
        assert any('"97.3"' in x for x in p) and any('"48000"' in x for x in p), p

    def inflated_band_number():
        r, ds = r_ds()
        p = insights.explain_problems(with_detail(f"Lead time is a median {r['dora']['lead_time']['median_days'] + 5.3} days."), r, ds)
        assert p, "an inflated lead time must fail"

    def invented_records():
        r, ds = r_ds()
        p = insights.explain_problems(with_detail("See marigold-shop#9999 and KES-99999.", evidence=["INC-copperline-app-1"]), r, ds)
        assert any("marigold-shop#9999" in x for x in p) and any("KES-99999" in x for x in p) and any("INC-copperline-app-1" in x for x in p), p

    def unknown_metric():
        r, ds = r_ds()
        p = insights.explain_problems(with_detail("Morale is low.", metric="happiness"), r, ds)
        assert any("happiness" in x for x in p), p

    def invented_date():
        r, ds = r_ds()
        p = insights.explain_problems(with_detail("Pickup got worse after 3 February."), r, ds)
        assert any("Feb 3" in x for x in p), p

    def injection_flagged_and_wrapped():
        a = demo_app()
        assert "copperline-app#1031" in [w for w, _ in a.guard.injection_flags]
        text = insights.titles_text(a.metrics("", 12), a.ds)
        assert text.startswith("<untrusted_data") and text.rstrip().endswith("</untrusted_data>")

    def repair_loop():
        r, ds = r_ds()
        bad, good = with_detail("Pickup takes 97.3 hours."), saved()["explain"]
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        out, ok = insights.run_review(Engine("t", "claude-sonnet-5-5", MODEL_PRICES, client=fake), r, ds, GuardLog())
        assert ok and out["findings"] == good["findings"]
        assert "97.3" in fake.requests[1]["messages"][2]["content"] and fake.requests[0]["output_config"]["effort"] == "high"

    def still_bad_dropped():
        r, ds = r_ds()
        bad = with_detail("Pickup takes 97.3 hours.")
        fake = FakeClaude([text_reply(bad), text_reply(bad)])
        out, ok = insights.run_review(Engine("t", "claude-sonnet-5-5", MODEL_PRICES, client=fake), r, ds, GuardLog())
        assert ok and len(out["findings"]) == len(bad["findings"]) - 1

    def ask_agent():
        a = App(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=FakeClaude([
            tool_reply([("t1", "get_dora", {}), ("t2", "get_record", {"record_id": "copperline-app#1031"})]),
            text_reply({"answer": "Median time to restore is 4.3 hours.", "evidence": ["copperline-app#1031"]})]))
        a.load()
        out = a.ask("How fast do we recover?")
        assert out["mode"] == "claude" and out["numbers_verified"] == out["numbers_checked"] == 1, out
        res = a._client.requests[1]["messages"][-1]["content"]
        assert any("<untrusted_data" in x["content"] for x in res), "record titles from tools must be wrapped"

    def ask_bad_falls_back():
        a = App(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), client=FakeClaude([
            text_reply({"answer": "Lead time is 77.7 days.", "evidence": []}), text_reply({"answer": "Lead time is 77.7 days.", "evidence": []})]))
        a.load()
        out = a.ask("Lead time?")
        assert out["mode"] == "search" and "failed the checks" in out["note"]

    return [
        ("The saved demo review passes every check", baseline),
        ("Invented numbers are caught", invented_number),
        ("An inflated DORA figure is caught", inflated_band_number),
        ("Invented PRs, issues and incidents are caught", invented_records),
        ("A metric that does not exist is caught", unknown_metric),
        ("Invented dates are caught", invented_date),
        ("Prompt injection in a PR title is flagged and wrapped as untrusted", injection_flagged_and_wrapped),
        ("Repair loop: a bad number goes back once and the fix is used", repair_loop),
        ("Findings still failing after repair are dropped, the rest kept", still_bad_dropped),
        ("Ask: agent looks up metrics; numbers verified; titles wrapped", ask_agent),
        ("Ask: invented numbers fall back to computed metrics", ask_bad_falls_back),
    ]


# ----------------------------------------------------------------------------- metrics


def tiny() -> Tuple[Dataset, datetime]:
    t = datetime(2026, 10, 1, 9, tzinfo=timezone.utc)
    hh = lambda x: t + timedelta(hours=x)  # noqa: E731
    ds = Dataset()
    ds.prs = [PR("web#1", "web", 1, "a", "sam", "A", hh(10), first_commit=hh(0), first_review=hh(14), merged=hh(20), size=50),
              PR("web#2", "web", 2, "b", "jo", "A", hh(30), first_commit=hh(24), first_review=hh(40), merged=hh(50), size=1200),
              PR("web#3", "web", 3, "c", "jo", "A", hh(60), first_commit=hh(55))]
    ds.deploys = [Deploy("d1", "web", "A", hh(26)), Deploy("d2", "web", "A", hh(60)), Deploy("d3", "web", "A", hh(90), ok=False)]
    ds.incidents = [Incident("INC-1", "web", "A", "down", hh(62), resolved=hh(65))]
    ds.issues = [Issue("W-1", "x", "A", "Feature", "Sam", hh(0), "Done", [(hh(0), "Ready"), (hh(10), "In Progress"), (hh(30), "Waiting for Review"), (hh(40), "Done")]),
                 Issue("W-2", "y", "A", "Bug", "Sam", hh(0), "In Progress", [(hh(0), "Ready"), (hh(20), "In Progress")])]
    link_deploys(ds)
    return ds, hh(24 * 7)


def metric_checks() -> List[Tuple[str, Callable[[], None]]]:
    act, wait = ["In Progress"], ["Ready", "Waiting for Review"]

    def linking():
        ds, _ = tiny()
        p = {x.id: x for x in ds.prs}
        assert p["web#1"].deploy_id == "d1" and p["web#2"].deploy_id == "d2" and p["web#3"].deploy_id == ""
        assert ds.deploys[1].incident == "INC-1" and ds.incidents[0].deploy_id == "d2"

    def dora_maths():
        ds, now = tiny()
        r = compute(ds, now, 4, "", act, wait)
        d = r["dora"]
        assert d["deploy_frequency"]["deploys"] == 2 and d["deploy_frequency"]["per_week"] == 0.5
        assert d["change_failure_rate"]["failed"] == 2 and d["change_failure_rate"]["deploys"] == 3 and d["change_failure_rate"]["rate"] == 66.7
        assert d["lead_time"]["median_hours"] == 31.0, d["lead_time"]  # (26-0 + 60-24) / 2
        assert d["time_to_restore"]["median_hours"] == 3.0

    def bands():
        assert band_deploys(8) == "Elite" and band_deploys(1) == "High" and band_deploys(0.3) == "Medium" and band_deploys(0.1) == "Low"
        assert band_lead(5) == "Elite" and band_lead(100) == "High" and band_lead(400) == "Medium" and band_lead(900) == "Low"
        assert band_cfr(5) == "Elite" and band_cfr(12) == "Medium" and band_cfr(30) == "Low"
        assert band_mttr(0.5) == "Elite" and band_mttr(5) == "High" and band_mttr(200) == "Low"

    def cycle_stages():
        ds, now = tiny()
        c = compute(ds, now, 4, "", act, wait)["cycle"]["overall"]
        assert c["coding"] == 8.0 and c["pickup"] == 7.0 and c["review"] == 8.0 and c["deploy"] == 8.0, c

    def waits_wip_alloc():
        ds, now = tiny()
        r = compute(ds, now, 4, "", act, wait, wip_limit=0)
        assert r["waits"]["flow_efficiency"] == 66.7, r["waits"]
        assert r["wip"]["items"] == 1 and r["wip"]["over_limit"] == ["Sam"]
        assert r["allocation"]["overall"]["Feature"] == 100.0 and r["allocation"]["overall"]["issues"] == 1

    def github_normaliser():
        raw = {"pulls": [{"number": 7, "title": "KES-12 thing", "user": {"login": "sam"}, "created_at": "2026-10-01T10:00:00Z", "merged_at": "2026-10-02T10:00:00Z",
                          "head": {"ref": "x"}, "additions": 10, "deletions": 5}],
               "commits": {"7": [{"commit": {"author": {"date": "2026-10-01T08:00:00Z"}}}]},
               "reviews": {"7": [{"user": {"login": "jo"}, "state": "APPROVED", "submitted_at": "2026-10-01T12:00:00Z"}]},
               "deployments": [{"id": 1, "environment": "production", "created_at": "2026-10-02T12:00:00Z"}, {"id": 2, "environment": "staging", "created_at": "2026-10-02T12:00:00Z"}],
               "statuses": {"1": [{"state": "success", "created_at": "2026-10-02T12:05:00Z"}]},
               "incidents": [{"number": 3, "title": "down", "created_at": "2026-10-02T13:00:00Z", "closed_at": "2026-10-02T14:00:00Z", "labels": [{"name": "incident"}, {"name": "sev2"}]}]}
        prs, deps, incs = github.normalise_repo("web", "A", raw)
        assert prs[0].id == "web#7" and prs[0].size == 15 and prs[0].jira_key == "KES-12" and prs[0].reviewers == ["jo"]
        assert len(deps) == 1 and deps[0].ok and incs[0].severity == "sev2"

    def jira_category():
        assert jira.category_of("Story", []) == "Feature" and jira.category_of("Bug", []) == "Bug"
        assert jira.category_of("Story", ["tech-debt"]) == "Tech debt" and jira.category_of("Task", ["ktlo"]) == "KTLO"

    def csv_import():
        ds = Dataset()
        files.import_csv("issues", (TOOL / "templates" / "issues_template.csv").read_text(encoding="utf-8"), ds)
        files.import_csv("pull_requests", (TOOL / "templates" / "pull_requests_template.csv").read_text(encoding="utf-8"), ds)
        files.import_csv("deployments", (TOOL / "templates" / "deployments_template.csv").read_text(encoding="utf-8"), ds)
        assert len(ds.issues) == 1 and len(ds.issues[0].history) == 3 and len(ds.prs) == 1 and len(ds.deploys) == 2 and len(ds.incidents) == 1
        try:
            files.import_csv("issues", "a,b\n1,2\n", Dataset())
        except ValueError as exc:
            assert "key" in str(exc)
        else:
            raise AssertionError("missing columns must be reported")

    def deterministic():
        before = {p.name: p.read_bytes() for p in (TOOL / "demo_data").iterdir() if p.is_file()}
        proc = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], capture_output=True, text=True, timeout=180)
        assert proc.returncode == 0, proc.stderr[-500:]
        assert before == {p.name: p.read_bytes() for p in (TOOL / "demo_data").iterdir() if p.is_file()}

    return [
        ("PRs ship with the next deploy; incidents attach to the deploy before them", linking),
        ("DORA maths: frequency, lead time, change failure rate, time to restore", dora_maths),
        ("DORA bands at their thresholds", bands),
        ("PR cycle stages: coding, pickup, review, deploy", cycle_stages),
        ("Flow efficiency, WIP limit and allocation", waits_wip_alloc),
        ("GitHub normaliser: PRs, reviews, production deploys only, incidents", github_normaliser),
        ("Jira investment categories from type and labels", jira_category),
        ("CSV templates import; missing columns reported", csv_import),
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
        app = App(demo=True, env={"GITHUB_TOKEN": "ghp-secret-value", "JIRA_API_TOKEN": "jira-secret-value"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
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
        assert b"secret-value" not in raw and _j(raw)["github"]["token_saved"] is False

    def shapes():
        p, t = st["port"], st["tok"]
        m = _j(_req(p, "/api/metrics?team=Squad%20Beacon&weeks=4", t)[2])
        assert m["window"]["team"] == "Squad Beacon" and m["window"]["weeks"] == 4 and all(x["team"] == "Squad Beacon" for x in m["prs"])
        assert _j(_req(p, "/api/pr/marigold-shop%231005", t)[2])["steps"]
        assert _req(p, "/api/pr/nope%231", t)[0] == 404
        assert _req(p, "/api/ask", t, "POST", {"question": 3})[0] == 400
        assert _j(_req(p, "/api/connect/github", t, "POST", {"fields": {"owner": "x", "token": "y"}})[2])["ok"] is False
        assert _j(_req(p, "/api/import/issues", t, "POST", {"csv": "key,status,entered_at\n"})[2])["ok"] is False
        assert _req(p, "/api/import/other", t, "POST", {"csv": ""})[0] == 400

    def confinement():
        p = st["port"]
        for bad in ("/templates/../run.py", "/templates/%2e%2e/run.py", "/flow/app.py", "/.env", "/demo_data/github.json"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/issues_template.csv")[0] == 200
        assert "script-src 'self'" in _req(p, "/")[1].get("Content-Security-Policy", "")
        assert _req(p, "/api/import/issues", st["tok"], "POST", {"csv": "x" * (srv.MAX_BODY + 10)})[0] == 413

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    return [
        ("Server starts on 127.0.0.1 with a long session token", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Secrets are write-only: status never returns tokens", secrets),
        ("Metrics filters, PR detail, errors; demo refuses connect and import", shapes),
        ("Only the page and templates are served; CSP; body limit", confinement),
        ("Server stops cleanly", stop),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo():
        out = Path(tempfile.mkdtemp(dir=TMP))
        env = offline_env()
        env["FLOW_OUTPUT_DIR"] = str(out)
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
            st["m"] = _j(_req(port, "/api/metrics", token)[2])
            st["review"] = _j(_req(port, "/api/review", token)[2])
            st["ask"] = _j(_req(port, "/api/ask", token, "POST", {"question": "Which team has the most production incidents?"})[2])
            st["latest"] = json.loads((out / "latest.json").read_text(encoding="utf-8"))
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest
        finally:
            if proc.poll() is None:
                proc.kill()

    def dora_figures():
        d, g = st["m"]["dora"], GOLDEN["dora"]
        got = (d["deploy_frequency"]["per_week"], d["lead_time"]["median_days"], d["change_failure_rate"]["rate"], d["time_to_restore"]["median_hours"])
        assert got == (g["per_week"], g["lead_days"], g["cfr"], g["mttr_hours"]), got
        assert {k: d[k]["band"] for k in d} == g["bands"]
        assert st["m"]["counts"] == GOLDEN["counts"] and st["m"]["waits"]["flow_efficiency"] == GOLDEN["flow_efficiency"]

    def planted():
        m = st["m"]
        by = {t["team"]: t for t in m["cycle"]["by_team"]}
        assert max(by, key=lambda k: by[k]["pickup"]) == GOLDEN["slowest_pickup_team"]
        assert max(by, key=lambda k: by[k]["deploy"]) == GOLDEN["slowest_deploy_team"]
        al = {t["team"]: t for t in m["allocation"]["by_team"]}
        assert min(al, key=lambda k: al[k]["Feature"]) == GOLDEN["ktlo_heavy_team"]
        assert m["wip"]["over_limit"] == GOLDEN["over_wip"]
        xl = next(b for b in m["pr_size"] if b["bucket"] == "XL")
        s = next(b for b in m["pr_size"] if b["bucket"] == "S")
        assert xl["median_review_hours"] > 1.5 * s["median_review_hours"]

    def saved_verified():
        x = st["review"]
        assert x["mode"] == "saved" and x["numbers_checked"] >= 15 and x["numbers_verified"] == x["numbers_checked"]
        assert any(f["where"] == "copperline-app#1031" for f in x["injection_flags"])
        assert st["ask"]["mode"] == "claude" and st["ask"]["saved"] and st["ask"]["numbers_verified"] == st["ask"]["numbers_checked"]

    def latest():
        d = st["latest"]
        assert d["dora"]["lead_time"]["median_days"] == GOLDEN["dora"]["lead_days"] and d["review"]["findings"] and d["injection_flags"] >= 1 and "claude_usage" in d

    def no_ai():
        a = App(demo=True, env={}, no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.load()
        x = a.review("Squad Atlas", 4)
        assert x["mode"] == "rules" and x["findings"] and x["numbers_verified"] == x["numbers_checked"]

    return [
        ("run.py --demo prints its link on its own line, serves the demo and stops on Ctrl+C", run_demo),
        ("DORA figures, bands and counts match the hand-checked values", dora_figures),
        ("Planted patterns surface: Beacon pickup, Atlas deploy wait, Cobalt KTLO, WIP, PR size", planted),
        ("Saved review and Ask: every number verified; injection flagged", saved_verified),
        ("output/latest.json carries DORA, the review, usage and flags", latest),
        ("--no-ai gives a rule-based review, fully verified, for any team and window", no_ai),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_engineering_flow", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_dora", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_cycle_and_waits", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_allocation_and_wip", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "run_engineering_flow", "arguments": {"team": "beacon", "weeks": 4}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "run_engineering_flow", "arguments": {"team": "nobody"}}},
            {"jsonrpc": "2.0", "id": 9, "method": "no/such/method"},
        ]
        env = offline_env()
        env["FLOW_OUTPUT_DIR"] = str(Path(tempfile.mkdtemp(dir=TMP)))
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=env)
        replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 9, proc.stderr[-400:]

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_engineering_flow", "get_dora", "get_cycle_and_waits", "get_allocation_and_wip"}
        assert tools["get_dora"]["annotations"]["readOnlyHint"] is True and tools["run_engineering_flow"]["annotations"]["readOnlyHint"] is False

    def calls():
        run = st["by"][3]["result"]["structuredContent"]
        assert run["dora"]["lead_time"]["median_days"] == GOLDEN["dora"]["lead_days"] and run["findings"] and run["explained_by"] == "saved"
        assert st["by"][4]["result"]["structuredContent"]["dora"]["change_failure_rate"]["rate"] == GOLDEN["dora"]["cfr"]
        assert st["by"][5]["result"]["structuredContent"]["waits"]["flow_efficiency"] == GOLDEN["flow_efficiency"]
        assert st["by"][6]["result"]["structuredContent"]["wip"]["over_limit"] == GOLDEN["over_wip"]
        assert st["by"][7]["result"]["structuredContent"]["window"]["team"] == "Squad Beacon"

    def errors():
        assert st["by"][8]["result"]["isError"] is True and st["by"][9]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four tools; read-only hints are honest", handshake),
        ("run_engineering_flow and the three read tools work on the demo", calls),
        ("Unknown teams and methods return proper errors", errors),
    ]


def launch_checks() -> List[Tuple[str, Callable[[], None]]]:
    def demo_isolation():
        from unittest.mock import patch
        with patch('flow.app.load_env', side_effect=AssertionError('Demo read credentials')), patch('flow.app.anthropic_installed', return_value=True):
            a = App(demo=True, env={'ANTHROPIC_API_KEY': 'test-only', 'GITHUB_TOKEN': 'test-only'}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
            a.load()
            assert a.env == {} and a.ai_mode() == 'saved'
            assert a.review()['mode'] == 'saved'
            assert a._engine is None
            assert not a.connect('github', {'token': 'x'})[0]

    def filtered_answers():
        a = demo_app()
        q = saved()['ask'][0]['question']
        assert a.ask(q).get('saved') is True
        for team, weeks in [('Squad Beacon', 12), ('', 4), ('Squad Atlas', 8)]:
            answer = a.ask(q, team, weeks)
            assert not answer.get('saved') and answer['mode'] == 'search', answer
            assert answer['answer'] == insights.search_answer(q, a.metrics(team, weeks))['answer']

    def short_wait_precision():
        ds, now = tiny()
        t = now - timedelta(hours=2)
        ds.issues = [Issue('W-9', 'short', 'A', 'Feature', 'Sam', t, 'Done', [(t, 'In Progress'), (t + timedelta(minutes=10), 'Waiting for Review'), (t + timedelta(minutes=30), 'Done')])]
        r = compute(ds, now, 4, active=['In Progress'], wait=['Waiting for Review'])
        assert r['waits']['flow_efficiency'] == 33.3, r['waits']

    def weekly_totals():
        ds, now = tiny()
        r = compute(ds, now, 4)
        assert sum(w['healthy'] + w['failed'] for w in r['weekly']) == len(ds.deploys)
        assert all(w['healthy'] + w['failed'] == w['total_deploys'] for w in r['weekly'])
        empty = compute(Dataset(), now, 4)['dora']
        assert empty['time_to_restore']['band'] == empty['lead_time']['band'] == empty['change_failure_rate']['band'] == 'Unknown'

    def rejected_import_preserves_data():
        from unittest.mock import patch
        root = Path(tempfile.mkdtemp(dir=TMP))
        a = App(no_ai=True, env={}, out_dir=root / 'out')
        a.my_data = root / 'data'
        with patch('flow.app.TOOL_DIR', root):
            valid = (TOOL / 'templates/issues_template.csv').read_text()
            assert a.import_csv('issues', valid)[0]
            a.review()
            assert 'review' in json.loads((a.out_dir / 'latest.json').read_text())
            assert a.import_csv('issues', valid)[0]
            assert 'review' not in json.loads((a.out_dir / 'latest.json').read_text()), 'Reload must not export an old review alongside new metrics'
            before = (a.my_data / 'issues.csv').read_bytes()
            for text in ['key,status,entered_at\n', 'key,status,entered_at\nX-1,Done,garbage\n', 'key,status,entered_at\nX-1,Done,2026-10-01,extra\n', 'key,status,entered_at\nX-1,Done,2026-10-01\nX-1,Done,2026-10-01\n']:
                assert not a.import_csv('issues', text)[0]
                assert (a.my_data / 'issues.csv').read_bytes() == before
            b = App(no_ai=True, env={}, out_dir=root / 'out2')
            b.my_data = a.my_data
            b.load()
            assert len(b.ds.issues) == 1
            target = root / 'outside.csv'
            target.write_text('do not overwrite')
            (a.my_data / 'deployments.csv').symlink_to(target)
            assert not a.import_csv('deployments', (TOOL / 'templates/deployments_template.csv').read_text())[0]
            assert target.read_text() == 'do not overwrite'

    return [('Demo ignores configured keys and never creates a live engine', demo_isolation),
            ('Saved Ask answers never override selected team/window', filtered_answers),
            ('Sub-hour active and waiting durations retain precision', short_wait_precision),
            ('Weekly deployment groups do not overlap; absent data has no quality band', weekly_totals),
            ('Invalid imports preserve files; CSV survives restart; symlinks refused', rejected_import_preserves_data)]


def live_checks() -> List[Tuple[str, Callable[[], None]]]:
    def run_live():
        from flow.env import load_env

        from flow.app import load_demo
        from flow.config import DEMO_NOW
        a = App(env=load_env([TOOL, TOOL.parent]), out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.ds, a.now = load_demo(), DEMO_NOW
        insights.scan_all(a.ds, a.guard)
        x = a.review()
        assert x["mode"] == "claude", x.get("note")
        assert x["numbers_verified"] == x["numbers_checked"] and x["findings"]

    return [("Live flow review on the demo: verified findings", run_live)]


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
    rows += run_suite("metrics", metric_checks())
    rows += run_suite("release", launch_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    if args.live:
        from flow.env import load_env

        if not load_env([TOOL, TOOL.parent]).get("ANTHROPIC_API_KEY"):
            print("--live needs ANTHROPIC_API_KEY in the .env file.")
            return 1
        if sys.stdin.isatty() and input("The live suite runs Claude on the demo data (a few cents). Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Live suite skipped.")
        else:
            rows += run_suite("live", live_checks())
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Engineering Flow", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
