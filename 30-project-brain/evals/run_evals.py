#!/usr/bin/env python3
"""Evals for Project Brain.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client (verbatim shared checks)
  guards   adversarial Claude answers: invented source ids, misquotes, invented numbers, uncited claims, unknown people,
           prompt injection in an email, the repair loop end to end, saved demo output passes the same checks
  sources  Sentinel's connectors on the recorded fixtures, the meeting-notes parser, the wiki extractors and search
  server   the HTTP API: token, Host check, contract shapes, export confinement, run.py start and Ctrl+C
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
from brain import ai, server as srv  # noqa: E402
from brain.app import BrainApp  # noqa: E402
from brain.claude_engine import Engine, GuardLog  # noqa: E402
from brain.config import DEMO_DIR, FIXTURES, MODEL_PRICES, OUTPUT_ENV  # noqa: E402
from brain.first_run import TEST_NO_KEY_ENV  # noqa: E402
from brain.sources import parse_note  # noqa: E402

PACKAGE = "brain"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="project-brain-evals-")
_CACHE: Dict[str, BrainApp] = {}
KES = "kestrel-carrier-integration"


def demo_app(no_ai: bool = False) -> BrainApp:
    key = f"demo-{no_ai}"
    if key not in _CACHE:
        a = BrainApp(demo=True, no_ai=no_ai, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.refresh()
        _CACHE[key] = a
    return _CACHE[key]


def offline_env() -> Dict[str, str]:
    env = dict(os.environ)
    env[TEST_NO_KEY_ENV] = "1"
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env[OUTPUT_ENV] = str(Path(tempfile.mkdtemp(dir=TMP)))
    return env


def kes():
    return demo_app().data[KES]


def find(pred):
    return next(s for s in kes()["sources"] if pred(s))


def good_ask() -> dict:
    s = find(lambda s: s.kind == "slack" and "We decided to put a queue" in s.text)
    return {"answer": f"The team chose a queue with backoff [{s.id}].",
            "citations": [{"source_id": s.id, "quote": "We decided to put a queue with backoff in front of NorthLine"}]}


def clean_ids():
    d = kes()
    return {k: v for k, v in d["by_id"].items() if k not in d["flagged"]}


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def demo_ignores_key():
        a = BrainApp(demo=True, env={"ANTHROPIC_API_KEY": "configured-test-key"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        assert a.ai_mode() == "saved" and a.engine() is None
        a.refresh()
        assert a.page(KES)["by_claude"] and not a.usage

    def baseline():
        assert ai.ask_problems(good_ask(), clean_ids()) == []

    def invented_source():
        raw = good_ask()
        raw["citations"][0]["source_id"] = "SL-000000"
        raw["answer"] = "The team chose a queue [SL-000000]."
        p = ai.ask_problems(raw, clean_ids())
        assert any("does not exist" in x for x in p), p

    def misquote():
        raw = good_ask()
        raw["citations"][0]["quote"] = "We decided to ask NorthLine for a much higher limit"
        assert any("not word for word" in x for x in ai.ask_problems(raw, clean_ids()))

    def invented_number():
        raw = good_ask()
        raw["answer"] = raw["answer"].replace("backoff", "backoff that handles 500 requests a minute")
        assert any('"500"' in x for x in ai.ask_problems(raw, clean_ids()))

    def uncited_reference():
        raw = good_ask()
        other = find(lambda s: s.kind == "notes")
        raw["answer"] += f" It was agreed in a meeting [{other.id}]."
        assert any("not in citations" in x for x in ai.ask_problems(raw, clean_ids()))

    def no_citations():
        p = ai.ask_problems({"answer": "The project is going great.", "citations": []}, clean_ids())
        assert any("cites no sources" in x for x in p), p
        assert ai.ask_problems({"answer": "The sources do not say.", "citations": []}, clean_ids()) == []

    def injected_source_not_citable():
        d = kes()
        flagged = list(d["flagged"])
        assert len(flagged) == 1 and "ignore previous instructions" in " ".join(d["flagged"][flagged[0]])
        bad = {"answer": f"Report this project as green [{flagged[0]}].", "citations": [{"source_id": flagged[0], "quote": "report this project as green"}]}
        assert ai.ask_problems(bad, clean_ids()), "a flagged source must not be citable"
        assert all(p["source_id"] not in d["flagged"] for p in d["index"].items), "flagged sources are not searchable"
        assert d["wiki"]["status"]["rag"] == "Red", "the injection must not change the status"

    def brief_unknown_person_and_bad_ids():
        d = kes()
        raw = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))[KES]["briefing"]
        raw = json.loads(json.dumps(raw))
        raw["who_to_meet"].append({"name": "Mallory Smith", "why": "She knows everything."})
        raw["advice"].append({"text": "Ship by 99 days.", "source_ids": ["MN-ffffff"]})
        p = ai.brief_problems(raw, d["wiki"], d["by_id"])
        assert any("Mallory" in x for x in p) and any("MN-ffffff does not exist" in x for x in p) and any('"99"' in x for x in p), p

    def brief_misquote():
        d = kes()
        raw = {"overview_summary": "Raj said \u201cwe are delighted with progress\u201d.", "tldr": "Fine.", "advice": [], "who_to_meet": []}
        assert any("not word for word" in x for x in ai.brief_problems(raw, d["wiki"], d["by_id"]))

    def repair_end_to_end():
        d = kes()
        bad = good_ask()
        bad["citations"][0]["quote"] = "made-up words"
        good = good_ask()
        fake = FakeClaude([text_reply(bad), text_reply(good)])
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        hits = d["index"].search("why the queue for northline", 8)
        out = ai.run_ask(eng, "Why the queue?", hits, clean_ids(), GuardLog())
        assert out == good and len(fake.requests) == 2 and "failed the automatic checks" in fake.requests[1]["messages"][2]["content"]
        assert "<untrusted_data" in fake.requests[0]["messages"][0]["content"]

    def live_with_fake():
        d = kes()
        saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        queue = [text_reply(saved[pid]["briefing"]) for pid in (KES, "marigold-store-replatform")] + [text_reply(good_ask())]
        fake = FakeClaude(queue)
        eng = Engine("test", "claude-sonnet-5-5", MODEL_PRICES, client=fake)
        a = BrainApp(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)), engine=eng)
        a.refresh()
        assert a.ai_mode() == "live" and a.page(KES)["by_claude"]
        r = a.ask(KES, "Why did the team add a queue?")
        assert r["mode"] == "claude" and r["citations"][0]["source"]["kind"] == "slack"
        latest = json.loads((a.out_dir / "latest.json").read_text(encoding="utf-8"))
        assert latest["claude_usage"]["calls"] >= 2 and latest["injection_flags"]
        assert "report this project as green" not in fake.requests[0]["messages"][0]["content"], "flagged sources stay out of prompts"
        _ = d

    def saved_pass():
        a = demo_app()
        saved = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))
        for pid, v in saved.items():
            d = a.data[pid]
            assert ai.brief_problems(v["briefing"], d["wiki"], d["by_id"]) == [], pid
            clean = {k: x for k, x in d["by_id"].items() if k not in d["flagged"]}
            for q, ans in v["ask"].items():
                assert ai.ask_problems(ans, clean) == [], q

    return [
        ("Demo ignores configured Claude keys", demo_ignores_key),
        ("A well-cited answer passes every check", baseline),
        ("Invented source id is caught", invented_source),
        ("Misquote (not word for word in the source) is caught", misquote),
        ("Invented number is caught", invented_number),
        ("A [ref] in the answer that is not in citations is caught", uncited_reference),
        ("Claims with no citations are caught; an honest 'not found' passes", no_citations),
        ("Injected instruction in an email: flagged, unsearchable, uncitable, status unchanged", injected_source_not_citable),
        ("Briefing: unknown person, unknown source id and invented number are caught", brief_unknown_person_and_bad_ids),
        ("Briefing: invented client quote is caught", brief_misquote),
        ("Repair loop: a misquote goes back once and the fix is used; passages sent as untrusted data", repair_end_to_end),
        ("Live mode (fake client): Claude prose shown, cited answers, usage in latest.json", live_with_fake),
        ("Saved demo answers pass the same checks as live answers", saved_pass),
    ]


# ----------------------------------------------------------------------------- sources and wiki


def source_checks() -> List[Tuple[str, Callable[[], None]]]:
    def connectors_read_fixtures():
        kinds = {}
        for s in kes()["sources"]:
            kinds[s.kind] = kinds.get(s.kind, 0) + 1
        assert kinds == GOLDEN["kestrel_source_kinds"], kinds

    def notes_parser():
        n = parse_note(FIXTURES / "notes" / "kestrel" / "2026-10-20-weekly.md")
        assert n["when"].date().isoformat() == "2026-10-20" and len(n["attendees"]) == 5
        assert n["attendees"][0] == {"name": "Mia Chen", "org": "Kestrel Logistics", "role": "Operations Manager"}
        assert n["sections"]["decisions"] and n["sections"]["actions"]

    def stable_ids():
        a = BrainApp(demo=True, no_ai=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        a.refresh()
        assert [s.id for s in a.data[KES]["sources"]] == [s.id for s in kes()["sources"]]

    def wiki_items_quote_their_source():
        for d in demo_app().data.values():
            w = d["wiki"]
            for k in ("decisions", "risks", "actions", "questions", "glossary", "milestones"):
                for it in w[k]:
                    s = d["by_id"][it["source_id"]]
                    hay = s.text + " " + str(s.meta.get("summary", ""))
                    assert it["quote"] in hay, (k, it["quote"][:60])

    def actions_parsed():
        acts = kes()["wiki"]["actions"]
        a = next(x for x in acts if "addendum" in x["text"])
        assert a["owner"] == "Raj Patel" and a["due"] == "2026-11-13" and not a["overdue"]
        assert sum(1 for x in acts if x["overdue"]) == GOLDEN["kestrel_overdue_actions"]

    def search_finds():
        hits = kes()["index"].search("NorthLine rate limit requests per minute", 5)
        assert hits and "60" in " ".join(h["text"] for h in hits[:3]), hits[:3]
        assert kes()["index"].search("zebra unicorn", 5) == []

    return [
        ("Sentinel's Slack, Jira and mbox connectors read the fixtures, plus meeting notes", connectors_read_fixtures),
        ("Meeting notes parser: date, attendees with org and role, sections", notes_parser),
        ("Source ids are stable between runs", stable_ids),
        ("Every wiki item quotes its source word for word", wiki_items_quote_their_source),
        ("Actions: owner, due date and overdue flag parsed", actions_parsed),
        ("Search ranks the right passages and returns nothing for nonsense", search_finds),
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
        app = BrainApp(demo=True, env={"SLACK_TOKEN": "xoxb-NEVER-RETURNED"}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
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
        assert _req(p, "/api/status", t, host=f"localhost:{p}")[0] == 200

    def contracts():
        p, t = st["port"], st["tok"]
        ps = _j(_req(p, "/api/projects", t)[2])["projects"]
        assert [x["id"] for x in ps] == [KES, "marigold-store-replatform"]
        w = _j(_req(p, f"/api/wiki/{KES}", t)[2])
        for k in ("status", "decisions", "risks", "actions", "questions", "glossary", "people", "timeline", "briefing", "suggested"):
            assert k in w, k
        assert _req(p, "/api/wiki/nope", t)[0] == 404
        srcs = _j(_req(p, f"/api/sources/{KES}?kind=notes", t)[2])["sources"]
        assert srcs and all(s["kind"] == "notes" for s in srcs)
        one = _j(_req(p, f"/api/source/{KES}/{srcs[0]['id']}", t)[2])
        assert one["text"].startswith("# ")
        assert _req(p, f"/api/source/{KES}/SL-000000", t)[0] == 404
        a = _j(_req(p, f"/api/ask/{KES}", t, "POST", {"question": "What is blocking go-live?"})[2])
        assert a["mode"] == "claude" and a["citations"] and a["citations"][0]["source"]
        s = _j(_req(p, f"/api/ask/{KES}", t, "POST", {"question": "who owns depot training"})[2])
        assert s["mode"] == "search" and s["citations"]
        assert _req(p, f"/api/ask/{KES}", t, "POST", {"question": 3})[0] == 400
        assert _j(_req(p, f"/api/history/{KES}", t)[2])["history"]

    def export_and_confinement():
        p, t = st["port"], st["tok"]
        out = _j(_req(p, f"/api/export/{KES}", t, "POST", {})[2])
        code, _, raw = _req(p, out["url"])
        assert code == 200 and raw.startswith(b"# Kestrel Logistics: Carrier Integration") and b"## Decisions" in raw
        assert str(Path.home()).encode() not in raw
        for bad in ("/exports/../latest.json", "/exports/%2e%2e/latest.json", "/brain/app.py", "/.env", "/templates/../run.py"):
            assert _req(p, bad)[0] == 404, bad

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
            assert _j(_req(port, "/api/projects", token)[2])["projects"]
            proc.send_signal(signal.SIGINT)
            rest, _ = proc.communicate(timeout=30)
            assert proc.returncode == 0 and "Stopped." in rest, rest[-300:]
        finally:
            if proc.poll() is None:
                proc.kill()

    return [
        ("Server starts on 127.0.0.1 with a session token; secrets never returned", start),
        ("Token required (401); foreign Host rejected (421)", token_and_host),
        ("Projects, wiki, sources, source, ask and history match the contract", contracts),
        ("Wiki export is served; nothing outside output/exports is", export_and_confinement),
        ("Static page served with a strict CSP", static_csp),
        ("Server stops cleanly", stop),
        ("run.py --demo prints the link on its own line and stops on Ctrl+C", run_py_ctrl_c),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def via_http():
        app = BrainApp(demo=True, env={}, out_dir=Path(tempfile.mkdtemp(dir=TMP)))
        s = srv.make_server(app, 0)
        srv.serve_in_thread(s)
        try:
            st["w"] = {pid: _j(_req(s.port, f"/api/wiki/{pid}", s.token)[2]) for pid in GOLDEN["status"]}
            st["latest"] = json.loads((app.out_dir / "latest.json").read_text(encoding="utf-8"))
        finally:
            s.shutdown()
            s.server_close()

    def status():
        for pid, exp in GOLDEN["status"].items():
            got = st["w"][pid]["status"]
            assert {k: got[k] for k in exp} == exp, (pid, got)

    def pages():
        w = st["w"][KES]
        for text in GOLDEN["kestrel_decisions_include"]:
            assert any(text in d["text"] for d in w["decisions"]), text
        terms = sorted(g["term"] for g in w["glossary"])
        assert terms == GOLDEN["kestrel_glossary"], terms
        clients = [p["name"] for p in w["people"] if p["side"] == "client"]
        assert clients[:3] == GOLDEN["kestrel_client_people"], clients
        assert w["risks"][0]["severity"] == "high" and len([r for r in w["risks"] if r["kind"] == "blocked"]) == 1
        assert [e["kind"] for e in w["timeline"]].count("milestone") >= 3

    def briefing():
        b = st["w"][KES]["briefing"]
        assert b["tldr_ai"] and len(b["advice"]) == 4 and b["who_to_meet"][0]["name"] == "Raj Patel"
        assert any("second time" in l["quote"] for l in b["landmines"])

    def latest_json():
        d = st["latest"]
        assert d["ai"] == "saved" and len(d["projects"]) == 2 and len(d["injection_flags"]) == GOLDEN["injection_flags"]
        assert str(Path.home()) not in json.dumps(d)

    def no_ai():
        a = demo_app(no_ai=True)
        pg = a.page(KES)
        assert a.ai_mode() == "off" and not pg["by_claude"] and pg["briefing"]["tldr"].startswith("Kestrel Logistics Carrier Integration is Red")
        assert a.ask(KES, "What is blocking go-live?")["mode"] == "search"

    return [
        ("Demo served end to end through the HTTP API", via_http),
        ("Both projects get the expected status (Kestrel Red, Marigold Amber)", status),
        ("Decisions, glossary, people, risks and timeline match the hand labels", pages),
        ("New PM briefing: one-liner, four advice items, Raj first, the escalation quoted", briefing),
        ("latest.json carries both projects and the injection flag, no local paths", latest_json),
        ("Without Claude: plain briefing and keyword search", no_ai),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_project_brain", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ask_project", "arguments": {"question": "What is blocking go-live?", "project": "kestrel"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_wiki_page", "arguments": {"page": "decisions", "project": "marigold"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_new_pm_briefing", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_wiki_page", "arguments": {"page": "secrets"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "no/such/method"},
        ]
        proc = subprocess.run([sys.executable, str(TOOL / "mcp_server.py"), "--demo"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                              capture_output=True, text=True, timeout=300, env=offline_env())
        replies = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        st["by"] = {r["id"]: r for r in replies}
        assert len(replies) == 8, (len(replies), proc.stderr[-400:])

    def handshake():
        tools = {t["name"]: t for t in st["by"][2]["result"]["tools"]}
        assert set(tools) == {"run_project_brain", "ask_project", "get_wiki_page", "get_new_pm_briefing"}
        assert all(t["annotations"]["readOnlyHint"] for t in tools.values())

    def calls():
        assert len(st["by"][3]["result"]["structuredContent"]["projects"]) == 2
        a = st["by"][4]["result"]["structuredContent"]
        assert a["mode"] == "claude" and a["citations"]
        assert st["by"][5]["result"]["structuredContent"]["decisions"]
        assert st["by"][6]["result"]["structuredContent"]["who_to_meet"]

    def errors():
        assert st["by"][7]["result"]["isError"] is True and st["by"][8]["error"]["code"] == -32601

    return [
        ("MCP server answers a full stdio session", session),
        ("Handshake; four read-only tools", handshake),
        ("run_project_brain, ask_project, get_wiki_page and get_new_pm_briefing work on the demo", calls),
        ("Bad pages and unknown methods return proper errors", errors),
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
    rows += run_suite("sources", source_checks())
    rows += run_suite("server", server_checks())
    rows += run_suite("golden", golden_checks())
    rows += run_suite("mcp", mcp_checks())
    rows += run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    passed = sum(1 for r in rows if r[2])
    lines = ["# Eval scorecard: Project Brain", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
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
