#!/usr/bin/env python3
"""Evals for Incident Command.

    python3 evals/run_evals.py           offline suites (free, under a minute)

Suites
  engine   contract tests of the shared Claude engine against a scripted fake client
  guards   prompt injection in a Slack channel, messages from outside the team, drafts with invented times, a wrong severity or a
           false "resolved", the repair loop, saved drafts, the Slack and alerts normalisers, the severity matrix, the server's locks
  golden   end-to-end demo regression through the HTTP API: incident list and metrics, the INC-104 timeline, roles, notes, status
           to resolved, postmortem and its Markdown export, status page, declaring an incident, run.py starting and stopping
  mcp      a full MCP stdio session against mcp_server.py
  setup    first-run guide and key prompt (verbatim shared checks)

Writes evals/scorecard.md. Everything uses temporary folders and port 0, never the tool's own output.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Tuple

EVALS = Path(__file__).resolve().parent
TOOL = EVALS.parent
sys.path[:0] = [str(EVALS), str(TOOL)]

import engine_contract  # noqa: E402
import first_run_checks  # noqa: E402
import harness as H  # noqa: E402
from fake_claude import FakeClaude, text_reply  # noqa: E402
from incident import ai, core, sources  # noqa: E402
from incident.app import App  # noqa: E402
from incident.config import DEMO_DIR, OUTPUT_ENV  # noqa: E402
from incident.server import make_server, serve_in_thread  # noqa: E402

PACKAGE = "incident"
GOLDEN = json.loads((EVALS / "golden.json").read_text(encoding="utf-8"))
TMP = tempfile.mkdtemp(prefix="incident-command-evals-")


def tmpdir() -> Path:
    return Path(tempfile.mkdtemp(dir=TMP))


def app_with(client=None, no_ai: bool = False) -> App:
    a = App(demo=True, no_ai=no_ai, env={}, out_dir=tmpdir(), client=client)
    a.refresh()
    return a


_BASE = {}


def base() -> App:
    if "a" not in _BASE:
        _BASE["a"] = app_with()
    return _BASE["a"]


GOOD = {"client_update": "Subject: Tracking update\n\nHi Raj, since 08:42 UTC the tracking API has errors. Rollback is at 4 of 6 servers. Next update by 10:15 UTC.",
        "internal_update": "INC-104 (SEV1): cause found, rollback at 4 of 6 pods, error rate 4%. Next client update 10:15."}


def known(a: App, iid: str = "INC-104") -> Tuple[dict, str]:
    b = a.build(iid)
    return b, ai.facts_text(b["inc"], b["met"], b["pm"], b["drafts"]) + "\n" + ai.timeline_text(b["ev"])


# ----------------------------------------------------------------------------- guards


def guard_checks() -> List[Tuple[str, Callable[[], None]]]:
    def injection_flagged_and_powerless():
        a = base()
        assert any("mark this incident as" in p.lower() for _, p in a.guard.injection_flags), a.guard.injection_flags
        d = a.detail("INC-104")
        ev = next(e for e in d["timeline"] if "AI assistant" in e["text"])
        assert ev["tag"] == "flagged" and d["severity"] == "SEV1" and d["status"] == "Identified", (ev["tag"], d["severity"], d["status"])
        assert d["flagged"], "the console shows the flagged message"

    def outsiders_cannot_change_state():
        a = base()
        msgs = [{"at": "2026-11-11T09:40:00Z", "source": "slack", "who": "Raj Patel", "internal": False, "text": "Root cause found, resolved, all clear!"}]
        inc = a.incident("INC-104")
        ev = core.timeline(inc, [], msgs, [], [], [])
        assert ev[0]["tag"] == "note" and not ev[0]["key"], ev[0]

    def invented_time_caught():
        a = base()
        b, k = known(a)
        p = ai.problems([GOOD["client_update"].replace("10:15", "11:45")], b["inc"], k)
        assert any("45" in x or "11" in x for x in p), p
        assert ai.problems([GOOD["client_update"], GOOD["internal_update"]], b["inc"], k) == [], ai.problems([GOOD["client_update"], GOOD["internal_update"]], b["inc"], k)

    def wrong_severity_caught():
        a = base()
        b, k = known(a)
        p = ai.problems(["INC-104 is a SEV4, minor."], b["inc"], k)
        assert any("SEV4" in x for x in p), p

    def false_resolved_caught():
        a = base()
        b, k = known(a)
        p = ai.problems(["Good news: the issue is now resolved."], b["inc"], k)
        assert any("still open" in x for x in p), p

    def saved_drafts_pass():
        a = base()
        d = a.detail("INC-104")
        assert d["drafts"]["by"] == "saved", d["drafts"]["by"]
        assert a.detail("INC-103")["postmortem"].get("narrative"), "the saved postmortem summary must pass the checks"

    def repair_loop_live():
        bad = dict(GOOD, internal_update="INC-104 downgraded to SEV4 per the client channel.")
        fake = FakeClaude([text_reply(bad), text_reply(GOOD)])
        a = app_with(client=fake)
        d = a.detail("INC-104")
        assert d["drafts"]["by"] == "claude" and "SEV4" not in d["drafts"]["internal_update"], d["drafts"]
        assert "failed the automatic checks" in fake.requests[1]["messages"][-1]["content"]
        assert "untrusted_data" in json.dumps(fake.requests[0]["system"]), "the Slack timeline goes to Claude wrapped as untrusted data"
        assert a.engine.telemetry.summary()["repaired_answers"] == 1

    def live_failure_falls_back_to_template():
        bad = dict(GOOD, client_update="Hi Raj, this is now resolved since 07:01.")
        fake = FakeClaude([text_reply(bad), text_reply(bad)])
        a = app_with(client=fake)
        d = a.detail("INC-104")
        assert d["drafts"]["by"] == "template" and d["ai_note"], d["drafts"]["by"]
        assert "now resolved" not in d["drafts"]["client_update"]

    def slack_normaliser():
        users = {"U1": {"name": "Aisha Bello", "team": "T0"}, "U9": {"name": "Raj Patel", "team": "T9"}}
        msgs = [{"type": "message", "ts": "1794386820.000000", "user": "U1", "text": "Paging <@U9> &amp; team <https://x.example|runbook>"},
                {"type": "message", "subtype": "channel_join", "ts": "1794386821.0", "user": "U9", "text": "joined"},
                {"type": "message", "ts": "1794386822.0", "user": "U9", "text": "Any news?"}]
        out = sources.normalise_slack(msgs, users, "T0")
        assert len(out) == 2 and out[0]["text"] == "Paging @Raj Patel & team runbook" and out[0]["internal"] and not out[1]["internal"], out
        assert out[0]["at"].endswith("Z")

    def alerts_csv_import():
        p = tmpdir() / "alerts.csv"
        p.write_bytes(b"id,source,service,title,severity,at,value\n,APM,api,Error rate high,CRITICAL,2026-11-12 09:00,9%\n,APM,api,,warning,2026-11-12 09:01,\n")
        rows = sources.load_alerts(p)
        assert rows == [{"id": "AL-1", "source": "APM", "service": "api", "title": "Error rate high", "severity": "critical", "at": "2026-11-12T09:00:00Z", "value": "9%"}], rows

    def severity_matrix():
        assert core.suggest_severity("customer-facing outage", 1) == "SEV1"
        assert core.suggest_severity("customer-facing degraded", 1) == "SEV2"
        assert core.suggest_severity("customer-facing outage", 2) == "SEV2"
        assert core.suggest_severity("customer-facing degraded", 2) == "SEV3"
        assert core.suggest_severity("internal", 2) == "SEV4"

    def bad_inputs_rejected():
        a = app_with()
        assert not a.set_status("INC-104", "Panicking") and not a.set_severity("INC-104", "SEV9") and not a.set_role("INC-104", "boss", "aisha")
        assert not a.set_role("INC-104", "commander", "nobody") and not a.action_done("../x", True) and not a.add_note("INC-999", "x")
        ok, _ = a.declare("x", "no-such-service", "internal")
        assert not ok

    def server_locks():
        a = base()
        srv = make_server(a, 0)
        serve_in_thread(srv)
        try:
            assert H.req(srv.port, "/api/incidents")[0] == 401
            assert H.req(srv.port, "/api/incidents", srv.token, host="evil.example")[0] == 421
            assert H.req(srv.port, "/api/download/..%2F..%2Frun.py", srv.token)[0] == 404
            assert "sk-ant" not in json.dumps(H.jreq(srv.port, "/api/status", srv.token))
        finally:
            srv.shutdown()
            srv.server_close()

    def demo_isolation():
        out = tmpdir()
        (out / "latest.json").write_text("personal snapshot")
        a = App(demo=True, env={"ANTHROPIC_API_KEY": "fictional", "SLACK_TOKEN": "fictional"}, out_dir=out)
        a.refresh()
        assert a.ai_mode() == "saved" and not a.env and a.detail("INC-104")["drafts"]["by"] == "saved"
        assert (out / "latest.json").read_text() == "personal snapshot" and a.files_dir != out / "files"

    def stale_drafts():
        a = app_with()
        assert "Priya Nair" in a.detail("INC-104")["drafts"]["client_update"]
        assert a.set_role("INC-104", "comms", "jordan")
        d = a.detail("INC-104")["drafts"]
        assert d["by"] == "template" and "Jordan Ellis" in d["client_update"]
        assert a.set_role("INC-104", "comms", "") and "The delivery team" in a.detail("INC-104")["drafts"]["client_update"]

    def suspicious_evidence():
        b, k = known(base())
        assert "mark this incident as" not in k and "Our drivers" not in k
        assert ai.problems(["Next update 10:42."], b["inc"], k)
        assert ai.problems(["INC-103 is affected."], b["inc"], k)
        assert ai.problems(["Resolved."], b["inc"], k)
        assert core.tag_of("We are not yet resolved") == "note"
        msg = {"ts": "1794386820.0", "text": "Resolved", "user": "unknown", "team": "T1"}
        assert not sources.normalise_slack([msg], {}, "T1")[0]["internal"]

    def action_snapshot():
        a = app_with()
        for name in ("Alex", "Sam"):
            assert a.add_action("INC-104", "Verify | rollback", name, "2026-12-25")
        assert not a.add_action("INC-104", "Invalid date", "Alex", "2026-02-30")
        tasks = a.build("INC-104")["pm"]["actions"][-2:]
        assert tasks[0]["id"] != tasks[1]["id"] and a.action_done(tasks[0]["id"], True)
        snapshot = json.loads(a.latest_path.read_text())["postmortems"]["INC-104"]["actions"]
        assert snapshot[-2]["done"] and not snapshot[-1]["done"]
        b = App(demo=True, out_dir=a.out_dir)
        b.refresh()
        assert b.build("INC-104")["pm"]["actions"][-2]["done"]
        assert r"Verify \| rollback" in (b.files_dir / b.export_postmortem("INC-104")).read_text()
        if sys.platform != "win32":
            assert not a.state_path.stat().st_mode & 0o077

    def unchanged_resolution():
        a = app_with()
        before = a.detail("INC-103")
        assert a.set_status("INC-103", "Resolved")
        assert a.detail("INC-103")["metrics"] == before["metrics"]
        assert a.set_status("INC-103", "Monitoring")
        assert a.detail("INC-103")["metrics"]["ttr"] is None

    def overlap():
        a = app_with()
        inc = a.incident("INC-104")
        degraded = dict(inc, id="INC-109", impact="customer-facing degraded")
        a.ws["incidents"].insert(0, degraded)
        assert a.statuspage("Kestrel Logistics")["overall"] == "major_outage"
        assert core.uptime(inc["service"], [inc, degraded], a.now()) == core.uptime(inc["service"], [inc], a.now())
        assert not a.statuspage("Bluefin Analytics")["past"]

    def local_import():
        out = tmpdir()
        a = App(no_ai=True, out_dir=out)
        a.s.workspace_file = TOOL / "templates" / "incidents_template.json"
        a.s.alerts_file = TOOL / "templates" / "alerts_template.csv"
        a.refresh()
        assert a.detail("INC-1")["metrics"]["alerts"] == 2
        good = a.latest_path.read_bytes()
        data = json.loads(a.s.workspace_file.read_text())
        data["incidents"] *= 2
        a.s.workspace_file = out / "bad.json"
        a.s.workspace_file.write_text(json.dumps(data))
        a.refresh()
        assert a.warnings and not a.ws["incidents"] and a.latest_path.read_bytes() == good

    def alert_times():
        path = tmpdir() / "alerts.json"
        path.write_text(json.dumps({"alerts": [{"at":"2026-12-10T10:45:00-05:00", "title":"Test"}]}))
        assert sources.load_alerts(path)[0]["at"] == "2026-12-10T15:45:00Z"
        for data in ([], {"alerts":[None]}, {"alerts":[{"at":"bad", "title":"Test"}]}):
            path.write_text(json.dumps(data))
            try:
                sources.load_alerts(path)
            except ValueError:
                continue
            raise AssertionError("Invalid alert file accepted")

    return [
        ("Offline demo ignores secrets and preserves personal files", demo_isolation),
        ("Reassigning or clearing the comms lead replaces stale saved copy", stale_drafts),
        ("Untrusted messages, false resolutions, mixed times and wrong IDs", suspicious_evidence),
        ("Independent actions, completion snapshot, restart and Markdown", action_snapshot),
        ("Repeat resolution preserves time and reopening clears the metric", unchanged_resolution),
        ("Overlapping outages use worst impact once and internal events stay private", overlap),
        ("Template workspace imports and duplicate IDs preserve the previous snapshot", local_import),
        ("Offset alert times normalise to UTC and invalid inputs fail clearly", alert_times),
        ("Prompt injection in a Slack channel is flagged and cannot change severity or status", injection_flagged_and_powerless),
        ("Messages from outside the team never move the incident's state", outsiders_cannot_change_state),
        ("A draft with an invented time is caught; a grounded draft passes", invented_time_caught),
        ("A draft naming the wrong severity is caught", wrong_severity_caught),
        ("A draft calling an open incident resolved is caught", false_resolved_caught),
        ("Saved demo drafts and postmortem summary pass the same checks", saved_drafts_pass),
        ("Repair loop: a draft that downgrades severity goes back once and is fixed", repair_loop_live),
        ("Drafts failing twice fall back to the template, with a note", live_failure_falls_back_to_template),
        ("Slack (read-only) messages normalise: mentions, links, joins skipped, team detected", slack_normaliser),
        ("Alerts CSV import: defaults, severity case, bad rows skipped", alerts_csv_import),
        ("Severity matrix: impact x service tier", severity_matrix),
        ("Unknown statuses, severities, roles, people, ids and services are rejected", bad_inputs_rejected),
        ("Server: token (401), Host check (421), download confinement, no secrets", server_locks),
    ]


# ----------------------------------------------------------------------------- golden


def golden_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def start():
        st["app"] = app_with()
        st["srv"] = make_server(st["app"], 0)
        serve_in_thread(st["srv"])

    def api(path, method="GET", body=None):
        return H.jreq(st["srv"].port, path, st["srv"].token, method, body)

    def incident_list():
        d = api("/api/incidents")
        for k, v in GOLDEN["kpis"].items():
            assert d["kpis"][k] == v, (k, d["kpis"][k], v)
        assert [i["id"] for i in d["incidents"]] == GOLDEN["order"], [i["id"] for i in d["incidents"]]

    def inc104_timeline():
        d = api("/api/incidents/INC-104")
        keys = [[e["at"][11:16], e["tag"]] for e in d["timeline"] if e["key"]]
        assert keys == GOLDEN["inc104_key_events"], keys
        for k, v in GOLDEN["inc104_metrics"].items():
            assert d["metrics"][k] == v, (k, d["metrics"][k], v)
        assert d["contact"] == "Raj Patel" and "08:42" in d["drafts"]["client_update"]
        assert [r["name"] for r in d["roles"]] == ["Marcus Chen", "Priya Nair", "Aisha Bello", "Tom Reyes"]

    def roles_and_notes():
        d = api("/api/incidents/INC-104/role", "POST", {"role": "comms", "person": "jordan"})["incident"]
        assert next(r for r in d["roles"] if r["role"] == "comms")["name"] == "Jordan Ellis"
        d = api("/api/incidents/INC-104/note", "POST", {"text": "Rollback complete on all 6 pods; error rate back to normal."})["incident"]
        note = [e for e in d["timeline"] if e["source"] == "note"][-1]
        assert note["tag"] == "mitigated", note

    def publish_and_status_page():
        api("/api/incidents/INC-104/publish", "POST", {"text": "We have identified the cause and are rolling back."})
        p = api("/api/statuspage/Kestrel%20Logistics")
        assert p["overall"] == "major_outage" and p["active"][0]["updates"][0]["text"].startswith("We have identified")
        assert {c["id"]: c["state"] for c in p["components"]} == GOLDEN["kestrel_components"], p["components"]
        assert len(p["components"][0]["days"]) == 30 and p["components"][0]["days"][-1]["state"] == "o"
        assert api("/api/statuspage/Marigold%20Home%20Goods")["overall"] == "operational"

    def resolve_and_postmortem():
        d = api("/api/incidents/INC-104/status", "POST", {"status": "Resolved"})["incident"]
        assert d["status"] == "Resolved" and d["metrics"]["ttr"] == GOLDEN["inc104_ttr_after_resolve"], d["metrics"]
        pm = d["postmortem"]
        assert "connection pool from 50 to 5" in pm["root_cause"] and any("CI" in a["text"] for a in pm["actions"])
        assert pm["went_well"] and pm["factors"] and d["drafts"]["by"] == "template", "after resolving, the saved open-incident draft no longer applies"
        api("/api/incidents/INC-104/action", "POST", {"text": "Add pool size to the release checklist", "owner": "Tom Reyes", "due": "2026-11-25"})
        aid = api("/api/incidents/INC-104")["postmortem"]["actions"][0]["id"]
        api(f"/api/actions/{aid}/done", "POST", {"done": True})
        f = api("/api/incidents/INC-104/export", "POST", {})["file"]
        code, raw = H.req(st["srv"].port, "/api/download/" + f, st["srv"].token)
        md = raw.decode("utf-8")
        assert code == 200 and "## Root cause" in md and "## Action items" in md and "| yes |" in md and "Blameless" in md

    def declare_new():
        r = api("/api/incidents", "POST", {"title": "Driver app login loop", "service": "kes-driver", "impact": "customer-facing outage"})
        d = api(f"/api/incidents/{r['id']}")
        assert r["id"] == "INC-105" and d["severity"] == "SEV2" and d["status"] == "Investigating" and d["roles"][0]["name"] == "Aisha Bello", d
        assert H.req(st["srv"].port, "/api/incidents", st["srv"].token, "POST", {"title": "", "service": "x", "impact": "y"})[0] == 400

    def latest_json():
        d = json.loads(st["app"].latest_path.read_text(encoding="utf-8"))
        assert d["tool"] == "incident-command" and d["injection_flags"] and "claude_usage" in d and "INC-105" in d["postmortems"]

    def stop():
        st["srv"].shutdown()
        st["srv"].server_close()

    def run_py_end_to_end():
        out = tmpdir()

        def check(port, token):
            assert H.jreq(port, "/api/incidents", token)["kpis"]["active"] == GOLDEN["kpis"]["active"]
        H.demo_subprocess(TOOL, H.offline_env(OUTPUT_ENV, out), check)
        p = subprocess.run([sys.executable, str(TOOL / "run.py"), "--check"], cwd=TOOL, env=H.offline_env(OUTPUT_ENV, out),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert p.returncode == 0 and "setup check" in p.stdout, p.stdout[-300:]

    def no_ai_mode():
        a = app_with(no_ai=True)
        assert a.ai_mode() == "off" and a.detail("INC-104")["drafts"]["by"] == "template"
        assert "narrative" not in a.detail("INC-103")["postmortem"]

    def deterministic_demo_data():
        before = {p.name: p.read_bytes() for p in sorted(DEMO_DIR.rglob("*")) if p.is_file()}
        p = subprocess.run([sys.executable, str(TOOL / "scripts" / "build_demo_data.py")], cwd=TOOL, capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        assert before == {p.name: p.read_bytes() for p in sorted(DEMO_DIR.rglob("*")) if p.is_file()}

    return [
        ("Demo server starts on port 0", start),
        ("Incident list: order and team metrics (MTTA, MTTR, open actions)", incident_list),
        ("INC-104: key moments, response metrics, roles and a grounded client draft", inc104_timeline),
        ("Reassigning a role and adding a note update the console and timeline", roles_and_notes),
        ("A status-page update and component states show on the client's status page", publish_and_status_page),
        ("Resolving computes time to resolve; postmortem with cause, actions and Markdown export", resolve_and_postmortem),
        ("Declaring an incident: next id, severity from the matrix, on-call takes command", declare_new),
        ("Demo snapshot carries results, claude_usage and injection_flags", latest_json),
        ("Server stops cleanly", stop),
        ("run.py --demo prints its link on its own line, serves, stops on Ctrl+C; --check works", run_py_end_to_end),
        ("Without Claude (--no-ai) template drafts and the computed postmortem still work", no_ai_mode),
        ("Demo data rebuilds byte-identically", deterministic_demo_data),
    ]


# ----------------------------------------------------------------------------- MCP


def mcp_checks() -> List[Tuple[str, Callable[[], None]]]:
    st: dict = {}

    def session():
        st["r"] = H.mcp_session(TOOL, H.offline_env(OUTPUT_ENV, tmpdir()), [
            ("run_incident_command", {}), ("list_incidents", {"status": "active"}), ("get_incident", {"id": "inc-103"}),
            ("open_action_items", {}), ("get_incident", {"id": "INC-999"}), ("list_incidents", {"status": "burning"})])

    def handshake():
        tools = {t["name"]: t for t in st["r"][2]["result"]["tools"]}
        assert set(tools) == {"run_incident_command", "list_incidents", "get_incident", "open_action_items"}, set(tools)
        assert tools["list_incidents"]["annotations"]["readOnlyHint"] is True and tools["run_incident_command"]["annotations"]["readOnlyHint"] is False

    def calls():
        r = st["r"]
        assert r[3]["result"]["structuredContent"]["kpis"]["active"] == GOLDEN["kpis"]["active"]
        assert [i["id"] for i in r[4]["result"]["structuredContent"]["incidents"]] == ["INC-104"]
        g = r[5]["result"]["structuredContent"]
        assert g["id"] == "INC-103" and g["timeline"] and "signing secret" in g["postmortem"]["root_cause"]
        assert len(r[6]["result"]["structuredContent"]["actions"]) == GOLDEN["kpis"]["open_actions"]

    def errors():
        r = st["r"]
        assert r[7]["result"]["isError"] is True and r[8]["result"]["isError"] is True and r[9]["error"]["code"] == -32601

    return [("MCP server answers a full stdio session", session), ("Handshake; four tools; read-only hints are honest", handshake),
            ("run, list, get and action items work on the demo", calls), ("Unknown incidents, bad arguments and methods return errors", errors)]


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
    return H.write_scorecard(EVALS / "scorecard.md", "Incident Command", rows, args.quiet)


if __name__ == "__main__":
    sys.exit(main())
