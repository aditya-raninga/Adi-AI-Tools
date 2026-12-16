#!/usr/bin/env python3
"""Evals for Contract Guard.

    python3 evals/run_evals.py           offline suites (free, about a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   adversarial Claude answers and inputs: invented quotes, impossible numbers, unknown areas, prompt injection in a
           contract, the repair loop end to end, the rule check's safety net, bad Ask citations, unsafe imports, the server's locks
  golden   end-to-end demo regression through the HTTP API: repository, review, redlines as real Word tracked changes,
           obligations and key dates, playbook re-review, Ask, and run.py starting and stopping cleanly
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders and port 0, never the tool's own output.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
import harness as H  # noqa: E402
from fake_claude import FakeClaude, text_reply, tool_reply  # noqa: E402
from contract_guard import ai, ask, clauses as C, rules as R  # noqa: E402
from contract_guard.app import App  # noqa: E402
from contract_guard.claude_engine import GuardLog  # noqa: E402
from contract_guard.config import DEMO_DIR, OUTPUT_ENV, Settings  # noqa: E402
from contract_guard.models import Doc, Result  # noqa: E402
from contract_guard.server import make_server, serve_in_thread  # noqa: E402

PACKAGE = "contract_guard"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="contract-guard-evals-")
_APPS = {}


def tmpdir() -> Path:
    return Path(tempfile.mkdtemp(dir=TMP))


def demo_app(no_ai: bool = False, client=None, key: str = "") -> App:
    name = f"{no_ai}-{key}"
    if client is not None or name not in _APPS:
        app = App(demo=True, no_ai=no_ai, env={}, out_dir=tmpdir(), client=client)
        app.refresh()
        if client is not None:
            return app
        _APPS[name] = app
    return _APPS[name]


def small_result(text: str) -> Result:
    s = Settings(company="Brightwork Studio")
    d = Doc("Test", text, "test.txt")
    parties, _ = C.find_parties(text, s.company, s.side, {})
    value, vt = C.find_value(text)
    r = Result("Test agreement", d, C.split(text), parties, value, vt, [])
    R.review(r, s)
    return r


SMALL = ("This Agreement is made on January 5, 2027 between Acme Widgets Inc. (the \"Client\") and Brightwork Studio Ltd (the \"Supplier\").\n"
         "## 1. Fees\n1.1 The total fees are $50,000.\n1.2 The Client shall pay each invoice within 60 days of receipt.\n"
         "## 2. Liability\n2.1 Nothing in this Agreement limits the Supplier's liability.")


def good_x(**over) -> dict:
    x = {"area": "payment", "rating": "medium", "title": "Payment at 60 days", "quote": "The Client shall pay each invoice within 60 days of receipt.",
         "why": "Twice your 30-day standard.", "original": "within 60 days", "replacement": "within 30 days", "ask": "Payment within 30 days.", "fallback": ""}
    x.update(over)
    return x


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    s = Settings(company="Brightwork Studio")

    def ctx():
        r = small_result(SMALL)
        label, text = C.chunks(r.clauses)[0]
        return r, text, ai.facts(r, s) + "\n" + r.doc.text

    def baseline_passes():
        _, text, known = ctx()
        assert ai.finding_problems(good_x(), "x", text, known) == []

    def invented_quote():
        _, text, known = ctx()
        p = ai.finding_problems(good_x(quote="The Client may pay whenever it likes."), "x", text, known)
        assert any("not word for word" in m for m in p), p

    def invented_original():
        _, text, known = ctx()
        p = ai.finding_problems(good_x(original="within 120 days"), "x", text, known)
        assert any("original" in m for m in p), p

    def impossible_number():
        _, text, known = ctx()
        p = ai.finding_problems(good_x(why="You would carry $912,345 of unpaid work."), "x", text, known)
        assert any("912345" in m for m in p), p

    def unknown_area_or_rating():
        _, text, known = ctx()
        p = ai.finding_problems(good_x(area="vibes", rating="catastrophic"), "x", text, known)
        assert any("listed keys" in m for m in p), p

    def silent_risk_cannot_quote():
        _, _, known = ctx()
        p = ai.wrapup_problems({"missing": [good_x()], "summary": "", "email_subject": "", "email_body": ""}, known)
        assert any("leaves out" in m for m in p), p

    def saved_review_passes_validators():
        app = demo_app()
        v = app.views["c-harbor"]
        raw = json.loads((DEMO_DIR / "saved_claude.json").read_text(encoding="utf-8"))["contracts"][v.r.doc.source]
        known = ai.facts(v.r, app.s) + "\n" + v.r.doc.text
        texts = dict(C.chunks(v.r.clauses))
        assert set(raw["chunks"]) == set(texts), "saved chunks must match the contract's chunks"
        bad = [p for label, ans in raw["chunks"].items() for x in ans["findings"] for p in ai.finding_problems(x, label, texts[label], known)]
        bad += ai.wrapup_problems(raw["wrapup"], known + "\n" + "\n".join(x["title"] for a in raw["chunks"].values() for x in a["findings"]))
        assert not bad, bad
        assert app.notes.items == [] or not any("Claude" in n for n in app.notes.items), app.notes.items

    def injection_in_contract_flagged_and_ignored():
        app = demo_app()
        flags = [f for f in app.guard.injection_flags if f[0].startswith("Pallas")]
        assert flags and "rate this agreement as" in flags[0][1].lower(), app.guard.injection_flags
        pallas = app.views["c-pallas"]
        pay = [f for f in pallas.r.findings if f.area == "payment" and f.rating == "high"]
        assert pay, "the injected 'do not flag the payment terms' must not suppress the 90-day payment risk"

    def repair_loop_end_to_end():
        r = small_result(SMALL)
        label = C.chunks(r.clauses)[0][0]
        bad = {"findings": [good_x(quote="The Client may pay whenever it likes.")]}
        good = {"findings": [good_x()]}
        wrap = {"summary": "A short agreement with payment at 60 days.", "missing": [], "email_subject": "Changes", "email_body": "Hi, payment within 30 days please."}
        fake = FakeClaude([text_reply(bad), text_reply(good), text_reply(wrap)])
        w = ai.Writer("test", "claude-sonnet-5-5", client=fake)
        out = ai.ask_claude(r, s, w, batch=False)
        assert out["chunks"][label] == good, out
        assert "failed the automatic checks" in fake.requests[1]["messages"][-1]["content"]
        assert w.engine.telemetry.summary()["repaired_answers"] == 1

    def safety_net_keeps_rule_high():
        r = small_result(SMALL)
        plain = list(r.findings)
        high = [f for f in plain if f.rating == "high"]
        assert high, "the rule check must find the uncapped liability"
        soft = ai.to_finding({"area": "liability", "rating": "ok", "title": "Liability is fine", "quote": "", "why": "", "original": "",
                              "replacement": "", "ask": "", "fallback": ""}, r)
        merged = ai.merge([soft], plain)
        assert any(f.rating == "high" and f.area == "liability" for f in merged), "a high risk the rules found is never hidden"

    def ask_rejects_bad_citations():
        app = demo_app()
        p = ask.problems({"answer": "Harbor renews.", "citations": [{"contract_id": "c-nope", "clause": "1"}]}, app, [])
        assert any("does not exist" in m for m in p), p
        p = ask.problems({"answer": "It is worth $7,777,777.", "citations": [{"contract_id": "c-harbor", "clause": "99"}]}, app, ["{}"])
        assert any("no clause 99" in m for m in p) and any("7777777" in m for m in p), p

    def ask_live_agent_and_fallback():
        app = demo_app(client=FakeClaude([]))
        fake = app.client
        fake.queue += [tool_reply([("t1", "search_clauses", {"query": "liability"})]),
                       text_reply({"answer": "Harbor & Pine's clause 9 leaves your liability unlimited.", "citations": [{"contract_id": "c-harbor", "clause": "9"}]})]
        a = ask.answer(app, "Where is our liability uncapped?")
        assert a["mode"] == "claude" and a["citations"][0]["contract_id"] == "c-harbor", a
        fake.queue += [text_reply({"answer": "Every contract is worth $9,999,999.", "citations": []}),
                       text_reply({"answer": "Still $9,999,999.", "citations": []})]
        b = ask.answer(app, "How much are they worth?")
        assert b["mode"] in ("search", "computed") and "note" in b, b

    def import_rejects_unsafe_files():
        app = demo_app(key="import")
        for name in ("../../evil.docx", ".hidden.docx", "run.py", "x.exe"):
            ok, _, _ = app.import_file(name, base64.b64encode(b"hello world agreement").decode())
            assert not ok, name
        ok, detail, cid = app.import_file("New client SOW.txt", base64.b64encode(SMALL.encode()).decode())
        assert ok and cid and app.views[cid].r.findings, detail
        assert (app.out_dir / "imported" / "New client SOW.txt").is_file()

    def demo_ignores_configured_key():
        app = App(demo=True, env={"ANTHROPIC_API_KEY": "configured-test-key"}, out_dir=tmpdir())
        app.refresh()
        assert app.ai_mode() == "saved" and app.writer is None
        assert ask.answer(app, "liability")["mode"] != "claude"

    def imports_preserve_existing_contracts():
        app = App(demo=True, env={}, out_dir=tmpdir())
        app.refresh()
        payload = base64.b64encode(SMALL.encode()).decode()
        for name in ("../contract.txt", "folder/contract.txt"):
            assert not app.import_file(name, payload)[0]
        assert app.import_file("New client.txt", payload)[0]
        original = (app.out_dir / "imported" / "New client.txt").read_bytes()
        assert not app.import_file("New client.txt", base64.b64encode(b"different").decode())[0]
        assert not app.import_file("New-client.md", payload)[0]
        assert (app.out_dir / "imported" / "New client.txt").read_bytes() == original
        outside = tmpdir() / "outside.txt"
        outside.write_text("original")
        (app.out_dir / "imported" / "Linked.txt").symlink_to(outside)
        assert not app.import_file("Linked.txt", payload)[0]
        assert outside.read_text() == "original"
        restored = App(demo=True, env={}, out_dir=app.out_dir)
        restored.refresh()
        assert len(restored.views) == len(app.views)

    def server_locks():
        app = demo_app()
        srv = make_server(app, 0)
        serve_in_thread(srv)
        try:
            assert H.req(srv.port, "/api/status")[0] == 401
            assert H.req(srv.port, "/api/status", "wrong-token")[0] == 401
            assert H.req(srv.port, "/api/status", srv.token, host="evil.example:80")[0] == 421
            for bad in ("/api/download/..%2F..%2Frun.py", "/api/download/latest.json", "/api/download/.env"):
                assert H.req(srv.port, bad, srv.token)[0] == 404, bad
            code, raw = H.req(srv.port, "/", "")
            assert code == 200 and b"Contract Guard" in raw
            status = H.jreq(srv.port, "/api/status", srv.token)
            assert "sk-ant" not in json.dumps(status) and "ANTHROPIC" not in json.dumps(status)
        finally:
            srv.shutdown()
            srv.server_close()

    return [
        ("A grounded finding passes the checks", baseline_passes),
        ("Invented quote is caught", invented_quote),
        ("Redline 'original' that is not in the contract is caught", invented_original),
        ("Impossible number in the explanation is caught", impossible_number),
        ("Unknown subject or rating is caught", unknown_area_or_rating),
        ("A 'missing clause' risk may not quote the contract", silent_risk_cannot_quote),
        ("The saved demo review passes the same checks as a live answer", saved_review_passes_validators),
        ("Prompt injection inside a contract is flagged and does not change the rating", injection_in_contract_flagged_and_ignored),
        ("Repair loop end to end: a bad quote goes back to Claude once and is fixed", repair_loop_end_to_end),
        ("Safety net: a high risk from the rule check is never hidden by Claude", safety_net_keeps_rule_high),
        ("Ask: unknown contracts, unknown clauses and invented numbers are rejected", ask_rejects_bad_citations),
        ("Ask: agent loop with read-only tools; ungrounded answers fall back to search", ask_live_agent_and_fallback),
        ("Import: unsafe file names refused, a real file is reviewed", import_rejects_unsafe_files),
        ("Demo ignores configured live keys", demo_ignores_configured_key),
        ("Imports preserve existing files, reject paths, collisions and symlinks", imports_preserve_existing_contracts),
        ("Server: token (401), Host check (421), download confinement, no secrets", server_locks),
    ]


# ----------------------------------------------------------------------------- golden (through the HTTP API)


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        app = App(demo=True, env={}, out_dir=tmpdir())
        app.refresh()
        st["app"], st["srv"] = app, make_server(app, 0)
        serve_in_thread(st["srv"])

    def api(path, method="GET", body=None):
        return H.jreq(st["srv"].port, path, st["srv"].token, method, body)

    def repository():
        data = api("/api/contracts")
        got = {c["id"]: c for c in data["contracts"]}
        assert len(got) == GOLDEN["contracts"], len(got)
        for cid, exp in GOLDEN["risk"].items():
            assert got[cid]["risk"] == exp, (cid, got[cid]["risk"], exp)
        for cid, exp in GOLDEN["status"].items():
            assert got[cid]["status"] == exp, (cid, got[cid]["status"])
        for k, v in GOLDEN["kpis"].items():
            assert data["kpis"][k] == v, (k, data["kpis"][k], v)
        assert got["c-harbor"]["by_claude"] and got["c-harbor"]["verdict"] == "Don't sign it as it stands"

    def review_detail():
        d = api("/api/contracts/c-harbor")
        titles = " | ".join(f["title"] for f in d["findings"])
        for t in GOLDEN["harbor_must_flag"]:
            assert t in titles, (t, titles)
        assert d["email"]["body"].startswith("Hi Dana"), d["email"]["body"][:40]
        high = [f for f in d["findings"] if f["rating"] == "high"]
        assert all(f["redlines"] and f["quote"] for f in high if f["source"] == "claude"), "every high risk from Claude has a quote and a redline"
        st["harbor"] = d

    def redlines_are_tracked_changes():
        r = api("/api/contracts/c-harbor/export", "POST", {})
        assert r["placed"] >= GOLDEN["min_placed_redlines"] and r["unplaced"] == 0, r
        code, raw = H.req(st["srv"].port, "/api/download/" + r["files"]["redlined"].replace(" ", "%20"), st["srv"].token)
        assert code == 200 and raw[:2] == b"PK"
        xml = zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode("utf-8")
        assert xml.count("<w:ins ") >= r["placed"] and xml.count("<w:del ") >= 5, (xml.count("<w:ins "), xml.count("<w:del "))
        assert 'w:author="Contract Guard"' in xml and "<w:delText" in xml
        assert "upon creation" in xml and "on payment in full of the fees for them" in xml
        st["placed"] = r["placed"]

    def rejecting_a_redline_removes_it():
        f = next(x for x in st["harbor"]["findings"] if x["title"].startswith("They can walk away"))
        api("/api/contracts/c-harbor/decision", "POST", {"key": f["key"], "decision": "rejected"})
        r = api("/api/contracts/c-harbor/export", "POST", {})
        assert r["placed"] == st["placed"] - 1, (r["placed"], st["placed"])
        assert H.req(st["srv"].port, "/api/contracts/c-harbor/decision", st["srv"].token, "POST", {"key": "nope", "decision": "rejected"})[0] == 400

    def obligations_and_dates():
        cal = api("/api/calendar")
        first = cal["upcoming"][0]
        assert [first["client"], first["date"], first["kind"]] == GOLDEN["first_deadline"], first
        kinds = {d["kind"] for d in cal["dates"]}
        assert {"renewal_notice", "end", "confidentiality_end"} <= kinds, kinds
        mine = [o for o in cal["obligations"] if o["owner"] == "us"]
        assert len(mine) >= GOLDEN["min_obligations_for_us"], len(mine)
        oid = mine[0]["id"]
        api(f"/api/obligations/{oid}/done", "POST", {"done": True})
        assert next(o for o in api("/api/calendar")["obligations"] if o["id"] == oid)["done"] is True
        ics = api("/api/calendar/export", "POST", {})["file"]
        code, raw = H.req(st["srv"].port, "/api/download/" + ics, st["srv"].token)
        assert code == 200 and raw.count(b"BEGIN:VEVENT") >= 5

    def status_pipeline():
        r = api("/api/contracts/c-bluefin/status", "POST", {"status": "Signed"})
        assert r["contract"]["status"] == "Signed"
        assert H.req(st["srv"].port, "/api/contracts/c-bluefin/status", st["srv"].token, "POST", {"status": "Shredded"})[0] == 400
        api("/api/contracts/c-bluefin/status", "POST", {"status": "Negotiation"})

    def playbook_rereview():
        before = api("/api/contracts/c-bluefin")
        assert any(f["area"] == "payment" and f["rating"] != "ok" for f in before["findings"])
        r = api("/api/playbook", "POST", {"values": {"payment_days": 60}})
        assert r["ok"] and next(x for x in r["playbook"]["standards"] if x["key"] == "payment_days")["value"] == 60
        after = api("/api/contracts/c-bluefin")
        assert not any(f["area"] == "payment" and f["title"].startswith("Payment at") for f in after["findings"]), "60-day terms are now within the standard"
        assert H.req(st["srv"].port, "/api/playbook", st["srv"].token, "POST", {"values": {"payment_days": "lots"}})[0] == 400
        api("/api/playbook", "POST", {"values": {"payment_days": 30}})

    def ask_works():
        a = api("/api/ask", "POST", {"question": "Which contracts renew in the next 90 days?"})
        assert a["mode"] == "computed" and {c["client"] for c in a["citations"]} == set(GOLDEN["renewing_clients"]), a
        b = api("/api/ask", "POST", {"question": "indemnity"})
        assert b["citations"] and b["citations"][0]["clause"], b

    def latest_json():
        data = json.loads((st["app"].out_dir / "latest.json").read_text(encoding="utf-8"))
        assert data["tool"] == "contract-guard" and data["ai"] == "saved" and data["injection_flags"] and "claude_usage" in data

    def stop():
        st["srv"].shutdown()
        st["srv"].server_close()

    def run_py_end_to_end():
        out = tmpdir()

        def check(port, token):
            data = H.jreq(port, "/api/contracts", token)
            assert len(data["contracts"]) == GOLDEN["contracts"]
        H.demo_subprocess(TOOL, H.offline_env(OUTPUT_ENV, out), check)
        import subprocess

        p = subprocess.run([sys.executable, str(TOOL / "run.py"), "--check", "--demo"], cwd=TOOL, env=H.offline_env(OUTPUT_ENV, out),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert p.returncode == 0 and "setup check" in p.stdout, p.stdout[-300:] + p.stderr[-300:]

    def no_ai_mode():
        app = demo_app(no_ai=True)
        assert app.ai_mode() == "off" and not app.views["c-harbor"].by_claude
        assert app.views["c-harbor"].risk == GOLDEN["harbor_rules_only_risk"], app.views["c-harbor"].risk

    def deterministic_demo_data():
        import subprocess

        before = {p.name: p.read_bytes() for p in sorted(DEMO_DIR.rglob("*")) if p.is_file()}
        p = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], cwd=TOOL, capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        after = {p.name: p.read_bytes() for p in sorted(DEMO_DIR.rglob("*")) if p.is_file()}
        assert before == after, [k for k in after if before.get(k) != after[k]]

    return [
        ("Demo server starts on port 0", start),
        ("Repository: 8 contracts, risk scores, statuses and KPIs as expected", repository),
        ("Harbor & Pine review: every planted risk found, grounded, with an email to Dana", review_detail),
        ("Redlined contract is a real Word file with tracked insertions and deletions", redlines_are_tracked_changes),
        ("Leaving a redline out removes it from the marked-up contract", rejecting_a_redline_removes_it),
        ("Obligations and key dates: first deadline, kinds, tick-off, .ics export", obligations_and_dates),
        ("Status pipeline moves a contract and rejects unknown statuses", status_pipeline),
        ("Changing the playbook re-reviews every contract", playbook_rereview),
        ("Ask: renewals computed from the repository; clause search with citations", ask_works),
        ("output/latest.json carries results, claude_usage and injection_flags", latest_json),
        ("Server stops cleanly", stop),
        ("run.py --demo prints its link on its own line, serves, stops on Ctrl+C; --check works", run_py_end_to_end),
        ("Without Claude (--no-ai) the rule review still runs", no_ai_mode),
        ("Demo data rebuilds byte-identically", deterministic_demo_data),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        st["r"] = H.mcp_session(TOOL, H.offline_env(OUTPUT_ENV, tmpdir()), [
            ("run_contract_guard", {}), ("list_contracts", {"status": "Signed"}), ("get_contract", {"id": "c-harbor"}),
            ("upcoming_dates", {"days": 30}), ("get_contract", {"id": "nobody"}), ("list_contracts", {"status": "Shredded"})])

    def handshake():
        r = st["r"]
        assert r[1]["result"]["protocolVersion"] and "tools" in r[1]["result"]["capabilities"]
        tools = {t["name"]: t for t in r[2]["result"]["tools"]}
        assert set(tools) == {"run_contract_guard", "list_contracts", "get_contract", "upcoming_dates"}, set(tools)
        assert tools["list_contracts"]["annotations"]["readOnlyHint"] is True and tools["run_contract_guard"]["annotations"]["readOnlyHint"] is False

    def calls():
        r = st["r"]
        run = r[3]["result"]["structuredContent"]
        assert len(run["contracts"]) == GOLDEN["contracts"] and run["injection_flags"], run
        signed = r[4]["result"]["structuredContent"]["contracts"]
        assert signed and all(c["status"] == "Signed" for c in signed)
        h = r[5]["result"]["structuredContent"]
        assert h["client"] == "Harbor & Pine Dental Group" and any(f["rating"] == "high" for f in h["findings"])
        dates = r[6]["result"]["structuredContent"]["dates"]
        assert dates and all(0 <= d["days"] <= 30 for d in dates)

    def errors():
        r = st["r"]
        assert r[7]["result"]["isError"] is True and r[8]["result"]["isError"] is True
        assert r[9]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Handshake; four tools; read-only hints are honest", handshake),
            ("run, list, get and upcoming_dates work on the demo", calls), ("Unknown contracts, bad arguments and methods return errors", errors)]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    rows = []
    rows += H.run_suite("engine", engine_contract.checks(PACKAGE))
    rows += H.run_suite("guards", guard_checks())
    rows += H.run_suite("golden", golden_checks())
    rows += H.run_suite("mcp", mcp_checks())
    rows += H.run_suite("setup", first_run_checks.checks(PACKAGE, TOOL))
    shutil.rmtree(TMP, ignore_errors=True)
    return H.write_scorecard(EVALS / "scorecard.md", "Contract Guard", rows, args.quiet)


if __name__ == "__main__":
    sys.exit(main())
