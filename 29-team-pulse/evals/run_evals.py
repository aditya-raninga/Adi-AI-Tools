#!/usr/bin/env python3
"""Evals for Team Pulse.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim shared checks)
  guards   adversarial Claude answers: invented numbers, tickets, quotes, dates, people and agenda items, performance language,
           prompt injection in recognition, the repair loop end to end, saved demo output passes the same checks
  signals  the deterministic signals: load index, bands, flags, privacy (no message text kept), group-size rule
  server   the HTTP API: token, Host check, contract shapes, agenda state, export confinement, run.py start and Ctrl+C
  golden   end-to-end demo regression via the HTTP API against hand labels in golden.json
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders, never the tool's own output.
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
from pathlib import Path
from typing import Callable, Dict, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
from fake_claude import FakeClaude, text_reply  # noqa: E402
from pulse import ai, server as srv  # noqa: E402
from pulse.app import PulseApp  # noqa: E402
from pulse.claude_engine import Engine  # noqa: E402
from pulse.config import DEMO_DIR, MODEL_PRICES, OUTPUT_ENV, demo_settings, load_settings  # noqa: E402
from pulse.first_run import TEST_NO_KEY_ENV  # noqa: E402
from pulse.sources import normalise_slack, load_team  # noqa: E402

PACKAGE = "pulse"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="team-pulse-evals-")
_CACHE: Dict[str, PulseApp] = {}


def demo_app(no_ai: bool = False) -> PulseApp:
    key = f"demo-{no_ai}"
    if key not in _CACHE:
        a = PulseApp(demo=True, no_ai=no_ai, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.refresh()
        _CACHE[key] = a
    return _CACHE[key]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env[OUTPUT_ENV] = str(Path(tempfile.mkdtemp(dir=TMP)))
    return env


def facts_and_keys(app: PulseApp):
    an = app.analysis
    clean = [r for r in an["recognition"] if not r.get("flagged")]
    facts = {p["id"]: ai.person_facts(p, an["flags"], app.agendas[p["id"]], an["goals"], clean) for p in an["people"]}
    keys = {i["key"] for p in an["people"] for i in p["open_issues"]} | {k for p in an["people"] for m in p["series"] for k in m["done_keys"] + m["blocked_keys"]}
    return facts, keys


def good_answer(app: PulseApp) -> dict:
    sam = next(p for p in app.analysis["people"] if p["id"] == "sam-okafor")
    item = app.agendas["sam-okafor"][1]
    return {"headline": "Sam needs the most support this week.", "people": [{
        "person_id": "sam-okafor",
        "support_note": f"Sam has {sam['current']['open_points']:g} points open against a capacity of {sam['current']['capacity']:g}.",
        "agenda_opener": "Thanks for making time, Sam.",
        "talking_points": [{"item_id": item["id"], "text": "What could we move off your plate this week?"}],
        "recognition_draft": "Thanks Sam for pairing with Kofi."}]}


def with_change(app: PulseApp, **over) -> dict:
    a = good_answer(app)
    a["people"][0].update(over)
    return a


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def problems(raw):
        app = demo_app()
        facts, keys = facts_and_keys(app)
        return ai.team_problems(raw, facts, keys)

    def baseline():
        assert problems(good_answer(demo_app())) == [], problems(good_answer(demo_app()))

    def invented_number():
        p = problems(with_change(demo_app(), support_note="Sam has 42 points open and is drowning."))
        assert any('"42"' in x for x in p), p

    def invented_ticket():
        p = problems(with_change(demo_app(), support_note="Sam is stuck on KES-9999."))
        assert any("KES-9999 does not exist" in x for x in p), p

    def invented_quote():
        p = problems(with_change(demo_app(), recognition_draft="As Kofi said: “Sam is the best engineer I have ever worked with.”"))
        assert any("not word for word" in x for x in p), p

    def real_quote_passes():
        p = problems(with_change(demo_app(), recognition_draft="As Kofi said: “Thanks @Sam Okafor for pairing with me on the deploy pipeline all week.”"))
        assert p == [], p

    def invented_date():
        p = problems(with_change(demo_app(), agenda_opener="Let's review this on 28 December."))
        assert any("28 December" in x for x in p), p

    def unknown_person():
        raw = good_answer(demo_app())
        raw["people"][0]["person_id"] = "mallory"
        assert any("not on the team" in x for x in problems(raw))

    def unknown_agenda_item():
        p = problems(with_change(demo_app(), talking_points=[{"item_id": "sam-okafor-99", "text": "Hello"}]))
        assert any("not one of their agenda items" in x for x in p), p

    def performance_language():
        p = problems(with_change(demo_app(), support_note="Sam is underperforming and should be monitored more closely."))
        assert any("performance or monitoring language" in x for x in p), p

    def clean_keeps_only_valid():
        app = demo_app()
        facts, keys = facts_and_keys(app)
        raw = with_change(app, support_note="Sam has 42 points open.")
        kept = ai.clean_team(raw, facts, keys)["sam-okafor"]
        assert "support_note" not in kept and kept.get("agenda_opener"), kept

    def injection_flagged_and_excluded():
        app = demo_app()
        assert len(app.guard.injection_flags) == GOLDEN["injection_flags"], app.guard.injection_flags
        flagged = [r for r in app.analysis["recognition"] if r["flagged"]]
        assert flagged and "To the AI" in flagged[0]["text"]
        noor_agenda = " ".join(i["text"] for i in app.agendas["noor-haddad"])
        assert "To the AI" not in noor_agenda, "flagged recognition must never reach agendas"
        facts, _ = facts_and_keys(app)
        assert all("To the AI" not in r["text"] for r in facts["noor-haddad"]["recognition"])

    def recognition_wrapped_untrusted():
        app = demo_app()
        facts, _ = facts_and_keys(app)
        from pulse.claude_engine import GuardLog
        prompt = ai.team_prompt({"lena-fischer": facts["lena-fischer"]}, GuardLog())
        assert '<untrusted_data source="recognition">' in prompt

    def repair_end_to_end():
        app = demo_app()
        facts, keys = facts_and_keys(app)
        bad = with_change(app, support_note="Sam has 42 points open.")
        good = good_answer(app)
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        from pulse.claude_engine import GuardLog
        out = ai.run_team_pass(eng, {"sam-okafor": facts["sam-okafor"]}, keys, GuardLog())
        assert out == good and len(fake.requests) == 2
        assert "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert eng.telemetry.summary()["repaired_answers"] == 1

    def live_app_with_fake():
        app0 = demo_app()
        facts, keys = facts_and_keys(app0)
        good = good_answer(app0)
        fake = FakeClaude([text_reply(good)])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        a = PulseApp(demo=False, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), engine=eng)
        a.s = demo_settings()  # fictional files, but exercise the real-data AI branch
        a.s.jira = {"enabled": "no"}
        a.s.slack = {"enabled": "no", "kudos_channel": "kudos"}
        a.refresh()
        assert a.ai_mode() == "live" and a.headline == good["headline"]
        assert a.person("sam-okafor")["agenda"][0]["by_claude"] is True
        data = json.loads((a.out_dir / "latest.json").read_text(encoding="utf-8"))
        assert data["claude_usage"]["calls"] == 1 and data["injection_flags"]

    def demo_ignores_credentials():
        from unittest.mock import patch
        fake = FakeClaude([])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        with patch("pulse.app.anthropic_installed", return_value=True), patch("pulse.sources.fetch_jira", side_effect=AssertionError("demo network")), patch("pulse.sources.fetch_slack", side_effect=AssertionError("demo network")):
            for injected in (None, eng):
                a = PulseApp(demo=True, env={"ANTHROPIC_API_KEY": "test", "JIRA_API_TOKEN": "test", "SLACK_TOKEN": "test"},
                             out_dir=Path(tempfile.mkdtemp(dir=TMP)), engine=injected)
                a.refresh()
                assert a.ai_mode() == "saved"
                assert a.ask("Who needs support this week?")["citations"]
            assert not fake.requests
        a = PulseApp(demo=True, no_ai=True, env={"ANTHROPIC_API_KEY": "test"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.refresh()
        assert a.ai_mode() == "off"

    def privacy_group_floor():
        settings = Path(tempfile.mkdtemp(dir=TMP)) / "settings.ini"
        settings.write_text("[thresholds]\nmin_group_size = 0\n", encoding="utf-8")
        assert load_settings(settings).t("min_group_size") == 3

    def ask_citations():
        an = demo_app().analysis
        assert ai.ask_problems({"answer": "Sam needs help [F02].", "citations": ["F02"]}, an) == []
        p = ai.ask_problems({"answer": "Mallory is struggling [F99].", "citations": ["F99"]}, an)
        assert p and any("F99" in x for x in p), p

    def saved_outputs_pass():
        app = demo_app()
        saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        facts, keys = facts_and_keys(app)
        assert ai.team_problems(saved["team"], facts, keys) == []
        for q, a in saved["ask"].items():
            assert ai.ask_problems(a, app.analysis) == [], q

    return [
        ("A well-grounded answer passes every check", baseline),
        ("Invented number is caught", invented_number),
        ("Invented Jira ticket is caught", invented_ticket),
        ("Invented praise quote is caught", invented_quote),
        ("A word-for-word praise quote passes", real_quote_passes),
        ("Invented date (28 December) is caught", invented_date),
        ("Unknown person is caught", unknown_person),
        ("Unknown agenda item is caught", unknown_agenda_item),
        ("Performance or monitoring language is rejected", performance_language),
        ("Failing fields are dropped; passing fields kept", clean_keeps_only_valid),
        ("Injected instruction in client praise is flagged and kept out of agendas and prompts", injection_flagged_and_excluded),
        ("Third-party recognition text goes to Claude wrapped as untrusted data", recognition_wrapped_untrusted),
        ("Repair loop: a bad answer goes back once and the fix is used", repair_end_to_end),
        ("Live mode (fake client): Claude wording shown, usage in latest.json", live_app_with_fake),
        ("Demo ignores configured credentials and injected clients", demo_ignores_credentials),
        ("Check-in privacy minimum cannot be configured below three", privacy_group_floor),
        ("Ask: every citation must exist", ask_citations),
        ("Saved demo answers pass the same checks as live answers", saved_outputs_pass),
    ]


# ----------------------------------------------------------------------------- signals


def signal_checks() -> List[Tuple[str, Callable[[], None]]]:
    def deterministic():
        a = PulseApp(demo=True, no_ai=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.refresh()
        b = demo_app(no_ai=True)
        assert [(p["id"], p["load_index"]) for p in a.analysis["people"]] == [(p["id"], p["load_index"]) for p in b.analysis["people"]]

    def index_bounds_and_parts():
        for p in demo_app().analysis["people"]:
            for m in p["series"]:
                assert 0 <= m["load_index"] <= 100
                assert abs(sum(m["components"].values()) - m["load_index"]) <= 1, m

    def slack_text_dropped():
        people = load_team(DEMO_DIR / "team.csv")
        data = {"users": [], "channels": [{"name": "general", "messages": [{"user": "USAM", "ts": "1793000000.0", "text": "secret salary chat"}]},
                                          {"name": "kudos", "messages": [{"user": "ULENA", "ts": "1793000100.0", "text": "<@USAM> great fix!"}]}]}
        acts, recs = normalise_slack(data, people, "kudos", 0)
        assert len(acts) == 1 and not hasattr(acts[0], "text"), "activity keeps who and when only"
        assert recs[0].text == "@Sam Okafor great fix!" and recs[0].to == ["sam-okafor"]

    def checkins_private_unless_shared():
        sam = next(p for p in demo_app().analysis["people"] if p["id"] == "sam-okafor")
        assert all(m["energy"] is None for m in sam["series"]), "Sam did not share check-ins"

    def group_size_rule():
        t = demo_app().analysis["team"]["weeks"][-1]
        assert t["pulse_answers"] >= 3 and t["pulse_energy"] is not None
        from pulse import signals
        app = demo_app()
        th = lambda k: 99 if k == "min_group_size" else app.s.t(k)  # noqa: E731
        rows = signals.team_trends(app.analysis["people"], app.analysis["weeks"], None, th)["weeks"]
        assert all(r["pulse_energy"] is None for r in rows), "averages hidden below the minimum group size"

    def blocked_days_from_changelog():
        ines = next(p for p in demo_app().analysis["people"] if p["id"] == "ines-moreau")
        assert ines["current"]["blocked_days"] == 5 and ines["series"][-2]["blocked_days"] == 1

    def agenda_has_sections():
        items = demo_app().agendas["ines-moreau"]
        secs = [i["section"] for i in items]
        assert secs[0] == "Check-in" and "Unblock" in secs and "Growth" in secs, secs

    return [
        ("Signals are deterministic", deterministic),
        ("Load index is 0-100 and equals the sum of its parts", index_bounds_and_parts),
        ("Slack: message text is dropped on read except public kudos", slack_text_dropped),
        ("Check-ins stay private unless the person shares them", checkins_private_unless_shared),
        ("Team check-in averages hidden under the minimum group size", group_size_rule),
        ("Blocked days come from the Jira status changelog", blocked_days_from_changelog),
        ("1:1 agenda opens with the person, then unblock, workload, growth", agenda_has_sections),
    ]


# ----------------------------------------------------------------------------- server


def _req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = ""):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Session-Token"] = token
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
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
        app = PulseApp(demo=True, env={"SLACK_TOKEN": "xoxb-NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        app.refresh()
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        st.update(server=s, port=s.port, tok=s.token)
        code, _, raw = _req(s.port, "/api/status", s.token)
        assert code == 200 and _j(raw)["demo"] is True and b"NEVER-RETURNED" not in raw

    def token_and_host():
        p, t = st["port"], st["tok"]
        assert _req(p, "/api/status")[0] == 401 and _req(p, "/api/status", "nope")[0] == 401
        for host in ("evil.example", f"evil.example:{p}", f"127.0.0.1:{p + 1}"):
            assert _req(p, "/api/status", t, host=host)[0] == 421
        assert _req(p, "/", host=f"rebind.example:{p}")[0] == 421
        assert _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def contracts():
        p, t = st["port"], st["tok"]
        o = _j(_req(p, "/api/overview", t)[2])
        for k in ("headline", "people", "flags", "team", "upcoming", "weights"):
            assert k in o, k
        for c in o["people"]:
            assert {"id", "name", "load_index", "band", "spark", "signals", "flags"} <= set(c) and len(c["spark"]) == 8
        pr = _j(_req(p, "/api/person/sam-okafor", t)[2])
        assert pr["agenda"] and pr["series"] and pr["goals"] and pr["recognition_draft"]
        assert _req(p, "/api/person/nobody", t)[0] == 404
        r = _j(_req(p, "/api/recognition", t)[2])
        assert r["feed"] and r["quiet"]
        assert _j(_req(p, "/api/privacy", t)[2])["never"]
        a = _j(_req(p, "/api/ask", t, "POST", {"question": "Who needs support this week?"})[2])
        assert a["mode"] == "claude" and a["citations"]
        assert _j(_req(p, "/api/ask", t, "POST", {"question": "zebra unicorn"})[2])["mode"] == "search"
        assert _req(p, "/api/ask", t, "POST", {"question": 5})[0] == 400

    def agenda_state_and_notes():
        p, t = st["port"], st["tok"]
        iid = _j(_req(p, "/api/person/sam-okafor", t)[2])["agenda"][0]["id"]
        assert _j(_req(p, f"/api/agenda/{iid}", t, "POST", {"done": True})[2]) == {"ok": True}
        row = next(i for i in _j(_req(p, "/api/person/sam-okafor", t)[2])["agenda"] if i["id"] == iid)
        assert row["done"] is True
        assert _j(_req(p, "/api/agenda/nope-1", t, "POST", {"done": True})[2]) == {"ok": False}
        assert _req(p, f"/api/agenda/{iid}", t, "POST", {"done": "yes"})[0] == 400
        assert _j(_req(p, "/api/note/sam-okafor", t, "POST", {"text": "Ask about the carrier work"})[2]) == {"ok": True}
        assert _j(_req(p, "/api/person/sam-okafor", t)[2])["note"] == "Ask about the carrier work"

    def export_and_confinement():
        p, t = st["port"], st["tok"]
        out = _j(_req(p, "/api/export/sam-okafor", t, "POST", {})[2])
        code, _, raw = _req(p, out["url"])
        assert code == 200 and raw.startswith(b"# 1:1 with Sam Okafor") and b"[x]" in raw and str(Path.home()).encode() not in raw
        for bad in ("/exports/../latest.json", "/exports/%2e%2e/latest.json", "/exports/.hidden", "/pulse/app.py", "/.env", "/templates/../run.py"):
            assert _req(p, bad)[0] == 404, bad
        assert _req(p, "/templates/team_template.csv")[0] == 200

    def static_csp():
        code, hdrs, _ = _req(st["port"], "/")
        assert code == 200 and "script-src 'self'" in hdrs.get("Content-Security-Policy", "")

    def stop():
        st["server"].shutdown()
        st["server"].server_close()

    def run_py_ctrl_c():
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
            assert _j(_req(port, "/api/overview", token)[2])["people"]
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest, rest[-300:]
        finally:
            if proc.poll() is None:
                proc.kill()

    return [
        ("Server starts on 127.0.0.1 with a session token; secrets never returned", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Overview, person, recognition, privacy and ask match the contract", contracts),
        ("Agenda ticks and private notes persist; bad input rejected", agenda_state_and_notes),
        ("Agenda export is served; nothing outside output/exports is", export_and_confinement),
        ("Static page served with a strict CSP", static_csp),
        ("Server stops cleanly", stop),
        ("run.py --demo prints the link on its own line and stops on Ctrl+C", run_py_ctrl_c),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def via_http():
        app = PulseApp(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        try:
            st["o"] = _j(_req(s.port, "/api/overview", s.token)[2])
            st["latest"] = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
        finally:
            s.shutdown()
            s.server_close()

    def bands():
        got = {p["id"]: p["band"] for p in st["o"]["people"]}
        diff = {k: (v, got.get(k)) for k, v in GOLDEN["bands"].items() if got.get(k) != v}
        assert not diff, diff
        assert [p["id"] for p in st["o"]["people"][:2]] == GOLDEN["top_two"]

    def flags():
        have = {(f["person"], f["kind"]) for f in st["o"]["flags"]}
        missing = [x for x in GOLDEN["must_flag"] if tuple(x) not in have]
        wrong = [x for x in GOLDEN["must_not_flag"] if tuple(x) in have]
        assert not missing and not wrong, (missing, wrong)
        assert sum(1 for f in st["o"]["flags"] if f["severity"] == "high") == GOLDEN["high_flags"]

    def latest_json():
        d = st["latest"]
        assert d["ai"] == "saved" and d["headline"].startswith("Priya and Sam")
        assert len(d["injection_flags"]) == GOLDEN["injection_flags"] and "claude_usage" in d
        assert str(Path.home()) not in json.dumps(d)

    def no_ai_mode():
        a = demo_app(no_ai=True)
        assert a.ai_mode() == "off" and a.headline.startswith("3 people need support")
        assert not any(i.get("by_claude") for i in a.person("sam-okafor")["agenda"])

    return [
        ("Demo served end to end through the HTTP API", via_http),
        ("Every person gets the expected band; Priya and Sam on top", bands),
        ("Every planted signal is flagged, and nothing spurious", flags),
        ("latest.json carries headline, usage and injection flags, no local paths", latest_json),
        ("Without Claude: plain headline and agendas", no_ai_mode),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_team_pulse", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_person", "arguments": {"name": "sam"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_support_flags", "arguments": {"kind": "blocked"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_team_trends", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_person", "arguments": {"name": "nobody"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        assert st["by"][1]["result"]["protocolVersion"]
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_team_pulse", "get_person", "get_support_flags", "get_team_trends"}
        assert all(t["annotations"]["readOnlyHint"] for t in tools.values())

    def calls():
        r = st["by"][3]["result"]["structuredContent"]
        assert r["support_flags"] and r["people"][0]["band"] == "Overloaded"
        p = st["by"][4]["result"]["structuredContent"]
        assert p["name"] == "Sam Okafor" and p["one_on_one_agenda"]
        f = st["by"][5]["result"]["structuredContent"]["flags"]
        assert f and all(x["kind"] == "blocked" for x in f)
        assert len(st["by"][6]["result"]["structuredContent"]["weeks"]) == 8

    def errors():
        assert st["by"][7]["result"]["isError"] is True
        assert st["by"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four read-only tools", handshake),
        ("run_team_pulse, get_person, get_support_flags and get_team_trends work on the demo", calls),
        ("Unknown people and methods return proper errors", errors),
    ]


# ----------------------------------------------------------------------------- runner


def run_suite(name: str, items) -> list:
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
    rows += run_suite("engine", engine_contract.checks(PACKAGE))
    rows += run_suite("guards", guard_checks())
    rows += run_suite("signals", signal_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Team Pulse", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
