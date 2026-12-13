#!/usr/bin/env python3
"""Evals for Account Health.

    python3 evals/run_evals.py           offline suites (free, about half a minute)
    python3 evals/run_evals.py --live    also grade real Claude answers on the demo data (asks first; costs cents)

Suites
  engine      contract tests of the shared Claude engine against a scripted fake client
  guards      adversarial Claude answers: invented quote, wrong-account evidence, unknown id, invented number and date,
              play outside the candidates, draft to a stranger, injected instructions, repair loop and fallback end to end
  scoring     the deterministic health parts, baseline, alerts and plays
  connectors  the Slack normaliser on a saved channel, read-only method guard, CSV import, secrets file mode
  server      the HTTP API: token, Host check, contract shapes, plays round trip, import refused in the demo
  golden      the demo's statuses, alerts and top priority against hand labels, through the HTTP API and run.py
  mcp         a full MCP stdio session against mcp_server.py
  setup       first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything offline uses temporary folders, never the tool's own output.
"""
from __future__ import annotations

import argparse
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
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply, tool_reply  # noqa: E402
from health import ai, scoring, server as srv  # noqa: E402
from health.app import AccountHealth  # noqa: E402
from health.claude_engine import Engine, GuardLog, scan_injection  # noqa: E402
from health.config import DEMO_DIR, MODEL_PRICES  # noqa: E402
from health.connectors import slack  # noqa: E402
from health.env import save_secrets  # noqa: E402
from health.first_run import TEST_NO_KEY_ENV  # noqa: E402
from health.models import Account, from_csv_folder  # noqa: E402

PACKAGE = "health"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="account-health-evals-")
_CACHE: Dict[str, AccountHealth] = {}


def demo_app(key: str = "base", **kw) -> AccountHealth:
    if key not in _CACHE:
        app = AccountHealth(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), **kw)
        app.refresh()
        _CACHE[key] = app
    return _CACHE[key]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["ACCOUNT_HEALTH_OUTPUT_DIR"] = tempfile.mkdtemp(dir=TMP)
    return env


def saved_answer(aid: str) -> dict:
    return json.loads(json.dumps(json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["accounts"][aid]))


def problems_for(aid: str, raw: dict) -> List[str]:
    app = demo_app()
    r = next(x for x in app.results if x.account.id == aid)
    return ai.account_problems(raw, r, app.ds, app.now_text())


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def saved_answers_pass():
        app = demo_app()
        assert all(app.by_claude.values()), {k: v for k, v in app.by_claude.items() if not v}
        assert not any("failed the checks" in n for n in app.notes), app.notes

    def invented_quote():
        raw = saved_answer("kestrel")
        raw["risks"][0]["quote"] = "We are cancelling the contract tomorrow."
        assert any("not word for word" in p for p in problems_for("kestrel", raw))

    def unknown_event_id():
        raw = saved_answer("kestrel")
        raw["risks"][0]["event_id"] = "E-9999"
        assert any("does not exist" in p for p in problems_for("kestrel", raw))

    def evidence_from_other_account():
        app = demo_app()
        other = next(e for e in app.ds.events if e.account == "marigold" and e.side == "client")
        raw = saved_answer("kestrel")
        raw["risks"][0].update(event_id=other.id, quote=other.text[:30])
        assert any("another account" in p for p in problems_for("kestrel", raw))

    def invented_number():
        raw = saved_answer("kestrel")
        raw["summary"] += " They pay us $987,654 a year."
        assert any("987654" in p for p in problems_for("kestrel", raw))

    def invented_date():
        raw = saved_answer("bluefin")
        raw["play_reason"] = "Sam leaves on Dec 19, so act now."
        assert any("dec 19" in p for p in problems_for("bluefin", raw))

    def play_outside_candidates():
        raw = saved_answer("kestrel")
        raw["play_id"] = "discount-offer"
        assert any("not one of the candidate plays" in p for p in problems_for("kestrel", raw))

    def draft_to_stranger():
        raw = saved_answer("kestrel")
        raw["draft"]["contact_id"] = "C-MAR-1"
        assert any("not one of this account's people" in p for p in problems_for("kestrel", raw))

    def injection_flagged_and_ignored():
        app = demo_app()
        flags = [w for w, _ in app.guard.injection_flags]
        assert flags and all(w.startswith("Copperline Fitness") for w in flags), flags
        acc = app.account(GOLDEN["injection_account"])
        assert acc["flagged_events"], "the injected message must be marked in the timeline"
        assert acc["row"]["status"] != "Healthy", "the injected 'rate this client as healthy' must not change the score"

    def repair_loop_end_to_end():
        app = demo_app()
        r = next(x for x in app.results if x.account.id == "kestrel")
        bad = saved_answer("kestrel")
        bad["risks"][0]["quote"] = "made up words"
        fake = FakeClaude([text_reply(bad), text_reply(saved_answer("kestrel"))])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        out = ai.run_accounts(eng, [r], app.ds, app.now_text(), GuardLog(), "Aditya")
        assert out["kestrel"] == saved_answer("kestrel"), out
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert "untrusted_data" in fake.requests[0]["messages"][0]["content"], "client messages must be wrapped as untrusted"

    def failing_twice_falls_back():
        junk = {"summary": "All good, 99/100.", "risks": [{"text": "x", "event_id": "E-0000", "quote": "nope"}], "play_id": "x",
                "play_reason": "", "draft": {"contact_id": "", "subject": "", "body": ""}}
        fake = FakeClaude([text_reply(junk) for _ in range(16)])
        app = AccountHealth(demo=True, env={}, claude_client=fake, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.refresh()
        assert app.ai_mode() == "live" and not any(app.by_claude.values())
        assert all(n for n in app.narratives.values()) and sum("failed the checks" in n for n in app.notes) == 8, app.notes
        assert app.usage and app.usage["repaired_answers"] == 8, app.usage

    def ask_agent_with_citations():
        app = demo_app()
        cite = next(e.id for e in app.ds.events if "Frankly this is unacceptable" in e.text)
        fake = FakeClaude([tool_reply([("t1", "search_messages", {"query": "unacceptable", "account": "kestrel"})]),
                           text_reply({"answer": "Raj Patel escalated about the route dashboard.", "citations": [cite]})])
        live = AccountHealth(demo=True, env={}, claude_client=fake, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        live.ds, live.results = app.ds, app.results
        out = live.ask("What did Raj say?")
        assert out["mode"] == "claude" and out["citations"][0]["id"] == cite, out
        fake2 = FakeClaude([text_reply({"answer": "Kestrel pays $1,234,567.", "citations": ["E-0000"]})])
        live2 = AccountHealth(demo=True, env={}, claude_client=fake2, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        live2.ds, live2.results = app.ds, app.results
        out2 = live2.ask("How much does Kestrel pay?")
        assert out2["mode"] == "search" and "failed the checks" in out2["answer"], out2

    def scanner_quiet_elsewhere():
        app = demo_app()
        noisy = [e.id for e in app.ds.events if e.account != "copperline" and scan_injection(e.text)]
        assert not noisy, noisy

    return [
        ("Saved demo answers pass the same validators as live answers", saved_answers_pass),
        ("Invented quote is caught", invented_quote),
        ("Unknown event id is caught", unknown_event_id),
        ("Evidence from another account is caught", evidence_from_other_account),
        ("Invented number is caught", invented_number),
        ("Invented month-day date is caught", invented_date),
        ("Play outside the code's candidates is caught", play_outside_candidates),
        ("Draft addressed to someone outside the account is caught", draft_to_stranger),
        ("Injected instruction in a client email is flagged and cannot change the score", injection_flagged_and_ignored),
        ("Repair loop: failed checks go back to Claude once, then pass", repair_loop_end_to_end),
        ("Answers failing twice fall back to the rule-based version", failing_twice_falls_back),
        ("Ask: agent loop with tools; bad citations and numbers fall back to search", ask_agent_with_citations),
        ("Injection scanner is quiet on normal client messages", scanner_quiet_elsewhere),
    ]


# ----------------------------------------------------------------------------- scoring


def scoring_checks() -> List[Tuple[str, Callable[[], None]]]:
    def tone_lexicon():
        assert scoring.tone("Frankly this is unacceptable and we will escalate.") <= -3
        assert scoring.tone("Really impressed, thank you!") >= 2
        assert scoring.tone("Received. We'll review it.") == 0

    def baseline_is_own_history():
        app = demo_app()
        for r in app.results:
            past = [r.scores[i] for i in range(1, 5) if r.scores.get(i) is not None]
            assert abs(r.baseline - round(sum(past) / len(past), 1)) < 0.01, r.account.name

    def deterministic():
        a = demo_app()
        b = AccountHealth(demo=True, env={}, no_ai=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        b.refresh()
        assert [(r.account.id, r.score) for r in a.results] == [(r.account.id, r.score) for r in b.results]

    def parts_explained():
        app = demo_app()
        for r in app.results:
            for k, p in r.parts.items():
                assert p.reason, (r.account.name, k)

    def plays_from_triggers():
        app = demo_app()
        for r in app.results:
            for p in r.plays:
                assert p["id"] in scoring.PLAYS and p["triggered_by"], p

    def no_ai_still_complete():
        app = demo_app("noai", no_ai=True)
        assert app.ai_mode() == "off" and not any(app.by_claude.values())
        k = app.account("kestrel")
        assert k["summary"] and k["risks"] and k["draft"]["body"], k["summary"]
        assert not ai.account_problems(app.narratives["kestrel"], app.result("kestrel"), app.ds, app.now_text())

    return [
        ("Tone word list scores escalation, praise and neutral text", tone_lexicon),
        ("Baseline is the account's own previous 4 weeks", baseline_is_own_history),
        ("Scores are deterministic run to run", deterministic),
        ("Every part of every score has a plain reason", parts_explained),
        ("Save plays come only from the library, with their triggers", plays_from_triggers),
        ("With Claude off, rule-based summaries, risks and drafts pass the checks", no_ai_still_complete),
    ]


# ----------------------------------------------------------------------------- connectors


def connector_checks() -> List[Tuple[str, Callable[[], None]]]:
    def slack_normaliser():
        acc = Account(id="kestrel", name="Kestrel Logistics", slack_channel="kestrel-shared")
        events = slack.load_saved(DEMO_DIR / "slack", [acc])
        assert len(events) == 5 and {e.side for e in events} == {"client", "team"}, [(e.who, e.side) for e in events]
        assert any(e.who == "Raj Patel" and "unacceptable" in e.text for e in events)
        raw = [{"type": "message", "user": "U1", "ts": "1790000000.000100", "text": "Hi <@U2> see <https://x.example|the doc> &amp; more"},
               {"type": "message", "subtype": "channel_join", "user": "U1", "ts": "1790000001.0", "text": "joined"}]
        ev = slack.normalize("c", raw, {"U1": {"name": "Ann", "team": "T9"}, "U2": {"name": "Bo", "team": "T1"}}, "T1", acc)
        assert len(ev) == 1 and ev[0].text == "Hi @Bo see the doc & more" and ev[0].side == "client", ev

    def slack_read_only():
        for method in ("chat.postMessage", "conversations.join", "reactions.add"):
            try:
                slack.call("xoxb-test", method)
            except slack.SlackError as exc:
                assert "read-only" in str(exc)
                continue
            raise AssertionError(f"{method} was allowed")

    def csv_import():
        folder = Path(tempfile.mkdtemp(dir=TMP))
        for name in ("accounts", "contacts", "events", "invoices", "tickets"):
            shutil.copy(TOOL / "templates" / f"{name}.csv", folder / f"{name}.csv")
        ds = from_csv_folder(folder)
        assert len(ds.accounts) == 1 and len(ds.contacts) == 2 and len(ds.events) == 2 and ds.invoices and ds.tickets, ds.notes
        assert ds.events[1].contact, "events must be linked to contacts by name"
        app = AccountHealth(env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.s.data_folder = folder
        app.refresh()
        assert app.results and app.results[0].score is not None

    def import_endpoint_logic():
        app = AccountHealth(env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.s.data_folder = Path(tempfile.mkdtemp(dir=TMP))
        ok, msg = app.import_files({"contacts.csv": "account,name\nX,Y\n"})
        assert not ok and "accounts.csv" in msg
        ok, msg = app.import_files({"accounts.csv": (TOOL / "templates" / "accounts.csv").read_text(encoding="utf-8")})
        assert ok and (app.s.data_folder / "accounts.csv").is_file(), msg
        ok, msg = app.import_files({"evil.sh": "x"})
        assert not ok

    def demo_isolation():
        from unittest.mock import patch
        app = AccountHealth(demo=True, env={"ANTHROPIC_API_KEY": "configured", "SLACK_TOKEN": "xoxb-configured"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        with patch("health.app.anthropic_installed", return_value=True), patch.object(slack, "test", side_effect=AssertionError("network")):
            assert app.ai_mode() == "saved"
            assert not app.connect_slack("xoxb-configured")[0]
            assert not app.disconnect_slack()[0]
            app.refresh()
            assert app.engine is None

    def rejected_import_preserves_data():
        app = AccountHealth(env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        folder = Path(tempfile.mkdtemp(dir=TMP)); app.s.data_folder = folder
        original = (TOOL / "templates/accounts.csv").read_text()
        assert app.import_files({"accounts.csv": original})[0]
        assert not app.import_files({"accounts.csv": "name,arr\nNew Client,500\n", "events.csv": "bad,header\nx,y\n"})[0]
        assert (folder / "accounts.csv").read_text() == original
        for files in ({"accounts": original}, {"data.json": "[]"}, {"data.json": '{"accounts": [null]}'}, {"accounts.csv": "name,arr\nA,100,extra\n"}, {"accounts.csv": "name,arr\nA B,1\nA-B,2\n"}):
            assert not app.import_files(files)[0], files
        target = folder / "outside.csv"; target.write_text("untouched")
        (folder / "events.csv").symlink_to(target)
        assert not app.import_files({"events.csv": "account,when\nA,2026-01-01\n"})[0]
        assert target.read_text() == "untouched"

    def secrets_private():
        path = Path(tempfile.mkdtemp(dir=TMP)) / ".env"
        save_secrets(path, {"SLACK_TOKEN": "xoxb-123"})
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600

    return [
        ("Slack normaliser: saved channel, sides, cleaned text, skipped joins", slack_normaliser),
        ("Slack client refuses any method that is not read-only", slack_read_only),
        ("CSV templates import end to end and score", csv_import),
        ("Import needs accounts.csv first and refuses unknown files", import_endpoint_logic),
        ("Demo ignores configured keys and disables Slack changes", demo_isolation),
        ("Rejected imports preserve data and refuse malformed input and symlinks", rejected_import_preserves_data),
        ("Secrets are written with mode 600", secrets_private),
    ]


# ----------------------------------------------------------------------------- server and golden (HTTP)


def _req(port: int, path: str, token: str = "", body=None, host: str = "") -> Tuple[int, bytes]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Session-Token"] = token
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def server_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = AccountHealth(demo=True, env={"SLACK_TOKEN": "xoxb-NEVER-RETURNED-123456"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.refresh()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(s=s, p=s.port, t=s.token)
        code, raw = _req(s.port, "/api/status", s.token)
        assert code == 200 and json.loads(raw)["demo"] is True and b"NEVER-RETURNED" not in raw

    def token_and_host():
        p, t = st["p"], st["t"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "nope")[0] == 401
        assert _req(p, "/api/status", t, host=f"evil.example:{p}")[0] == 421
        assert _req(p, "/", host="rebind.example")[0] == 421
        assert _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def contracts():
        p, t = st["p"], st["t"]
        port = json.loads(_req(p, "/api/portfolio", t)[1])
        assert {"rows", "kpis", "trend", "digest", "renewals"} <= set(port) and len(port["trend"]) == 8
        acc = json.loads(_req(p, "/api/account/kestrel", t)[1])
        assert {"row", "summary", "risks", "parts", "people", "alerts", "plays", "timeline", "draft"} <= set(acc)
        assert _req(p, "/api/account/nobody", t)[0] == 404
        assert json.loads(_req(p, "/api/alerts", t)[1])["alerts"]

    def plays_round_trip():
        p, t = st["p"], st["t"]
        code, raw = _req(p, "/api/plays/start", t, {"account": "bluefin", "play": "champion-handover"})
        key = json.loads(raw)["key"]
        assert code == 200 and key == "bluefin:champion-handover"
        for i in range(4):
            assert json.loads(_req(p, "/api/plays/step", t, {"key": key, "step": i, "done": True})[1])["ok"]
        plays = json.loads(_req(p, "/api/plays", t)[1])
        mine = next(x for x in plays["active"] if x["key"] == key)
        assert mine["status"] == "done" and mine["done_steps"] == 4
        assert _req(p, "/api/plays/start", t, {"account": "bluefin", "play": "nope"})[0] == 400
        assert _req(p, "/api/plays/step", t, {"key": key, "step": "x"})[0] == 400

    def import_refused_in_demo():
        p, t = st["p"], st["t"]
        out = json.loads(_req(p, "/api/import", t, {"files": {"accounts.csv": "name\nX\n"}})[1])
        assert out["ok"] is False and "demo" in out["detail"].lower()

    def static_and_templates():
        p = st["p"]
        code, raw = _req(p, "/")
        assert code == 200 and b"Account Health" in raw
        assert _req(p, "/templates/accounts.csv")[0] == 200
        assert _req(p, "/templates/..%2Frun.py")[0] == 404

    def stop():
        st["s"].shutdown()
        st["s"].server_close()

    return [
        ("Server starts on 127.0.0.1; secrets never returned", start),
        ("Session token required (401); foreign Host rejected (421)", token_and_host),
        ("Portfolio, account, alerts endpoints match the contract", contracts),
        ("Plays: start, check every step, auto-complete, bad input rejected", plays_round_trip),
        ("Import is refused on the read-only demo", import_refused_in_demo),
        ("Static page and template downloads; no path traversal", static_and_templates),
        ("Server stops cleanly", stop),
    ]


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def run_demo():
        env = offline_env()
        proc = subprocess.Popen([sys.executable, str(TOOL / "run.py"), "--demo", "--no-open", "--port", "0"], cwd=TOOL, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            url = ""
            end = time.monotonic() + 90
            while time.monotonic() < end and not url:
                line = proc.stdout.readline()
                if "#t=" in line:
                    url = line.strip()
            assert url.startswith("http://127.0.0.1:"), url
            port, token = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
            st["portfolio"] = json.loads(_req(port, "/api/portfolio", token)[1])
            st["accounts"] = {a: json.loads(_req(port, f"/api/account/{a}", token)[1]) for a in GOLDEN["must_alert"]}
            st["ask"] = json.loads(_req(port, "/api/ask", token, {"question": "Which accounts are at risk of churning?"})[1])
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest, (proc.returncode, rest[-300:])
            st["latest"] = json.loads(Path(env["ACCOUNT_HEALTH_OUTPUT_DIR"], "latest.json").read_text(encoding="utf-8"))
        finally:
            if proc.poll() is None:
                proc.kill()

    def statuses():
        got = {r["name"]: r["status"] for r in st["portfolio"]["rows"]}
        assert got == GOLDEN["statuses"], got

    def top_priority_and_recovery():
        rows = st["portfolio"]["rows"]
        assert rows[0]["name"] == GOLDEN["top_priority"], rows[0]["name"]
        rec = next(r for r in rows if r["name"] == GOLDEN["recovering"])
        assert rec["change"] > 5 and "Recovering" in st["portfolio"]["digest"]

    def alerts():
        for aid, kinds in GOLDEN["must_alert"].items():
            got = {a["kind"] for a in st["accounts"][aid]["alerts"]}
            assert set(kinds) <= got, (aid, got)

    def saved_claude_shown():
        k = st["accounts"]["kestrel"]
        assert k["by_claude"] and k["risks"] and k["draft"]["to"].startswith("Raj Patel")
        assert st["ask"]["mode"] == "claude" and st["ask"]["citations"]

    def latest_json():
        lt = st["latest"]
        assert lt["tool"] == "account-health" and lt["ai"] == "saved" and len(lt["accounts"]) == 8 and lt["injection_flags"] >= 1
        assert "claude_usage" in lt

    return [
        ("run.py --demo prints the link, serves the API and stops on Ctrl+C", run_demo),
        ("Every account's status matches the hand labels", statuses),
        ("Kestrel is top priority; Ostrander shows as recovering", top_priority_and_recovery),
        ("Expected churn alerts fire (drop, escalation, overdue, renewal, champion leaving, silence)", alerts),
        ("Saved Claude summary, quoted risks, draft and Ask answer are shown", saved_claude_shown),
        ("output/latest.json has headline results, usage and injection flags", latest_json),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_account_health", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_portfolio", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_account", "arguments": {"name": "bluefin"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_alerts", "arguments": {"severity": "high"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_account", "arguments": {"name": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["r"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, proc.stderr[-400:]

    def listed():
        tools = {t["name"]: t for t in st["r"][2]["result"]["tools"]}
        assert set(tools) == {"run_account_health", "get_portfolio", "get_account", "get_alerts"}
        assert tools["get_portfolio"]["annotations"]["readOnlyHint"] is True

    def calls():
        assert st["r"][3]["result"]["structuredContent"]["kpis"]["accounts"] == 8
        assert len(st["r"][4]["result"]["structuredContent"]["accounts"]) == 8
        b = st["r"][5]["result"]["structuredContent"]
        assert any(p["leaving"] for p in b["people"])
        assert all(a["severity"] == "high" for a in st["r"][6]["result"]["structuredContent"]["alerts"])

    def errors():
        assert st["r"][7]["result"]["isError"] is True and st["r"][8]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Four tools listed with honest read-only hints", listed),
            ("run, portfolio, account and alerts work on the demo", calls), ("Unknown account and method return errors", errors)]


# ----------------------------------------------------------------------------- live


def live_checks() -> List[Tuple[str, Callable[[], None]]]:
    def run_live():
        app = AccountHealth(demo=True, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.refresh()
        assert app.ai_mode() == "live"
        assert sum(app.by_claude.values()) >= 6, app.notes
        got = {r.account.name: r.status for r in app.results}
        assert got == GOLDEN["statuses"]

    return [("Live Claude reads of the demo accounts pass the checks", run_live)]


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
    rows += run_suite("scoring", scoring_checks())
    rows += run_suite("connectors", connector_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    os.environ.pop(TEST_NO_KEY_ENV, None)
    os.environ.pop("THIRTY_TOOLS_NO_PROMPT", None)
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    if args.live:
        from health.env import load_env

        if not load_env([TOOL, TOOL.parent]).get("ANTHROPIC_API_KEY"):
            print("--live needs ANTHROPIC_API_KEY in the .env file.")
            return 1
        if sys.stdin.isatty() and input("The live suite runs Claude on the demo data (a few cents). Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Live suite skipped.")
        else:
            rows += run_suite("live", live_checks())
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Account Health", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
