"""Jira Cloud API simulation. All HTTP stays on loopback and uses fictional data and credentials."""
import copy
import json
import tempfile
import threading
import time
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from projectos.app import ProjectOS
from projectos.boards import Store
from projectos.jira_sync import JiraClient, JiraSync, NoRedirect, credential_key, tenant

SITE, EMAIL, TOKEN = "brightwork-test.atlassian.net", "tester@brightwork.example", "fictional-test-token"


def issue(key="BW-1", summary="Client design", account="user-1"):
    return {"id": key.split("-")[-1], "key": key, "fields": {
        "summary": summary, "status": {"id": "1", "name": "To do"},
        "assignee": {"accountId": account, "displayName": "Maya Demo", "emailAddress": "maya@brightwork.example"} if account else None,
        "duedate": "2027-01-12", "priority": {"name": "Medium"}, "updated": "2026-12-08T10:00:00Z"}}


class SimulatedJira:
    def __init__(self):
        self.issues = {"BW-1": issue()}
        self.calls = []
        self.fail = None
        self.stale_search = None
        self.after_write = None
        self.before_get = None
        self.read_barrier = None
        self.paths = []

    def route(self, method, path, body):
        self.calls.append((method, path, copy.deepcopy(body)))
        if self.fail:
            return self.fail, {"errorMessages": ["Simulated failure"]}
        if path.startswith("/rest/api/3/search/jql"):
            return 200, {"issues": copy.deepcopy(list((self.stale_search or self.issues).values())), "isLast": True}
        key = path.split("/")[5].split("?")[0]
        if key not in self.issues:
            return 404, {}
        raw = self.issues[key]
        if method == "GET" and "/transitions" in path:
            return 200, {"transitions": [{"id": "done", "to": {"name": "Done"}}, {"id": "working", "to": {"name": "In progress"}}]}
        if method == "GET":
            if self.before_get:
                fn, self.before_get = self.before_get, None
                fn(raw)
            if self.read_barrier:
                entered, release = self.read_barrier
                entered.set(); release.wait(5)
                self.read_barrier = None
            return 200, copy.deepcopy(raw)
        if method == "PUT":
            for field, value in body["fields"].items():
                raw["fields"][field] = value
                if field == "assignee" and value:
                    value.update(displayName="Maya Demo", emailAddress="maya@brightwork.example")
            if self.after_write:
                code, self.after_write = self.after_write, None
                return code, {}
            return 204, None
        if method == "POST" and "/transitions" in path:
            raw["fields"]["status"] = {"id": "3", "name": "Done" if body["transition"]["id"] == "done" else "In progress"}
            return 204, None
        return 405, {}


@contextmanager
def fixture():
    remote = SimulatedJira()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def handle_request(self):
            assert self.headers.get("Authorization", "").startswith("Basic ")
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0")))) if self.command != "GET" else None
            code, data = remote.route(self.command, self.path, body)
            blob = json.dumps(data).encode() if data is not None else b""
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(blob))); self.end_headers(); self.wfile.write(blob)
        do_GET = do_PUT = do_POST = handle_request
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    real_opener = urllib.request.build_opener(NoRedirect())
    class LocalOnlyOpener:
        def open(self, req, timeout):
            assert req.full_url.startswith("https://" + SITE + "/")
            url = "http://127.0.0.1:%s" % server.server_address[1] + req.full_url.split(SITE, 1)[1]
            return real_opener.open(urllib.request.Request(url, data=req.data, headers=dict(req.headers), method=req.method), timeout=timeout)
    def factory(site, email, token):
        client = JiraClient(site, email, token); client.opener = LocalOnlyOpener(); return client
    with tempfile.TemporaryDirectory(prefix="projectos-sync-") as tmp:
        folder = Path(tmp)
        with patch("projectos.app.data_dir", return_value=folder / "data"):
            app = ProjectOS(demo=False, no_ai=True, env={}, out_dir=folder / "out")
        app.sync = JiraSync(app, factory)
        with patch("projectos.first_run.env_file", return_value=folder / ".env"):
            result = app.api("POST", ["sync", "connect"], {}, {"site": SITE, "email": EMAIL, "token": TOKEN, "jql": "project = BW", "name": "Brightwork live board"})
        assert result[0] == 200, result
        board = app.store.board(result[1]["board"])
        try:
            yield app, board, remote, factory, folder
        finally:
            app.sync.stop(); server.shutdown(); server.server_close(); thread.join(3)


def checks():
    def pull():
        with fixture() as (app, b, r, _, _):
            r.issues["BW-1"]["fields"].update(summary="Updated in Jira", duedate="2027-02-01", priority={"name": "High"}, status={"id": "3", "name": "Done"}, assignee={"accountId": "user-2", "displayName": "Maya Demo"})
            app.sync.run()
            it = b["items"][0]
            assert it["name"] == "Updated in Jira" and it["values"]["due_date"] == "2027-02-01" and it["values"]["priority"] == "High"
            assert it["values"]["status"] == "Done"
            assert next(p for p in app.store.data["people"] if p["id"] == it["values"]["owner"])["jira_account_id"] == "user-2"
            assert not [c for c in r.calls if c[0] != "GET"]

    def push():
        with fixture() as (app, b, r, _, _):
            it = b["items"][0]
            for col, value in [("name", "Updated locally"), ("Status", "Done"), ("Due date", "2027-03-01"), ("Priority", "High"), ("Owner", None)]:
                assert app.api("POST", ["item", b["id"], it["id"]], {}, {"column": col, "value": value})[0] == 200
            app.sync.run()
            f = r.issues["BW-1"]["fields"]
            assert f["summary"] == "Updated locally" and f["status"]["name"] == "Done" and f["duedate"] == "2027-03-01" and f["priority"]["name"] == "High" and f["assignee"] is None
            calls = len([c for c in r.calls if c[0] != "GET"]); app.sync.run()
            assert len([c for c in r.calls if c[0] != "GET"]) == calls, "acknowledged edits must not echo"

    def conflict_local():
        with fixture() as (app, b, r, _, _):
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Local choice")
            r.issues["BW-1"]["fields"]["summary"] = "Remote choice"
            app.sync.run(); record = b["jira_sync"]["issues"]["BW-1"]
            assert record["conflicts"]["summary"]["local"] == "Local choice"
            assert r.issues["BW-1"]["fields"]["summary"] == "Remote choice"
            app.sync.control(b["id"], {"key": "BW-1", "field": "summary", "resolve": "local"}); app.sync.run()
            assert r.issues["BW-1"]["fields"]["summary"] == "Local choice" and not record["conflicts"]

    def conflict_remote():
        with fixture() as (app, b, r, _, _):
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Local choice")
            r.issues["BW-1"]["fields"]["summary"] = "Remote choice"
            app.sync.run(); app.sync.control(b["id"], {"key": "BW-1", "field": "summary", "resolve": "jira"}); app.sync.run()
            assert b["items"][0]["name"] == "Remote choice" and not [c for c in r.calls if c[0] != "GET"]

    def restart():
        with fixture() as (app, b, r, factory, _):
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Pending over restart")
            app.store = Store.open(app.store.path, now=app.now)
            app.sync = JiraSync(app, factory); app.sync.run()
            assert r.issues["BW-1"]["fields"]["summary"] == "Pending over restart"

    def new_remote_and_missing():
        with fixture() as (app, b, r, _, _):
            r.issues["BW-2"] = issue("BW-2", "New remote issue")
            app.sync.run(); app.sync.run()
            assert len(b["items"]) == 2
            del r.issues["BW-1"]; app.sync.run()
            assert len(b["items"]) == 2 and b["jira_sync"]["issues"]["BW-1"]["error"]

    def pause():
        with fixture() as (app, b, r, _, _):
            app.sync.control(b["id"], {"enabled": False})
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Queued while paused")
            count = len(r.calls); app.sync.run(); assert len(r.calls) == count
            app.sync.control(b["id"], {"enabled": True}); app.sync.run()
            assert r.issues["BW-1"]["fields"]["summary"] == "Queued while paused"

    def stale_search():
        with fixture() as (app, b, r, _, _):
            r.stale_search = copy.deepcopy(r.issues)
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Confirmed write")
            app.sync.run(); app.sync.run()
            assert b["items"][0]["name"] == "Confirmed write"

    def partial_write():
        with fixture() as (app, b, r, _, _):
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Write succeeded despite error")
            r.after_write = 500
            app.sync.run(); assert b["jira_sync"]["issues"]["BW-1"]["error"]
            app.sync.run()
            assert not b["jira_sync"]["issues"]["BW-1"]["error"]
            assert len([c for c in r.calls if c[0] == "PUT"]) == 1

    def unavailable_transition():
        with fixture() as (app, b, r, _, _):
            b["columns"][1]["options"].append("Blocked")
            app.store.set_value(b["id"], b["items"][0]["id"], "Status", "Blocked")
            app.sync.run()
            assert "transition" in b["jira_sync"]["issues"]["BW-1"]["error"]
            assert b["items"][0]["values"]["status"] == "Blocked" and r.issues["BW-1"]["fields"]["status"]["name"] == "To do"

    def auth_error():
        with fixture() as (app, b, r, _, _):
            app.store.set_value(b["id"], b["items"][0]["id"], "name", "Keep pending")
            for status in (401, 403, 429):
                r.fail = status; app.sync.run(); assert b["jira_sync"]["error"]
                assert b["items"][0]["name"] == "Keep pending"
            assert TOKEN not in json.dumps(app.api("GET", ["board", b["id"]], {}, {})[1])
            r.fail = None; app.sync.run(); assert r.issues["BW-1"]["fields"]["summary"] == "Keep pending"

    def owner_mapping():
        with fixture() as (app, b, r, _, _):
            app.store.data["people"].append({"id": "local", "name": "Local Person", "email": "local@brightwork.example", "role": "Lead"})
            app.store.set_value(b["id"], b["items"][0]["id"], "Owner", "local"); app.sync.run()
            assert r.issues["BW-1"]["fields"]["assignee"]["accountId"] == "user-1"
            assert "mapping" in b["jira_sync"]["issues"]["BW-1"]["error"]
            assert not [c for c in r.calls if c[0] == "PUT"]

    def local_edits_during_pull():
        with fixture() as (app, b, r, _, _):
            entered, release = threading.Event(), threading.Event(); r.read_barrier = (entered, release)
            thread = threading.Thread(target=app.sync.run); thread.start(); assert entered.wait(3)
            app.api("POST", ["item", b["id"], b["items"][0]["id"]], {}, {"column": "name", "value": "Edited while polling"})
            release.set(); thread.join(5)
            assert not thread.is_alive() and b["items"][0]["name"] == "Edited while polling"
            app.sync.run(); assert r.issues["BW-1"]["fields"]["summary"] == "Edited while polling"

    def safety():
        for value in ("evil.example", "tenant.atlassian.net@evil.example", "http://127.0.0.1", "tenant.atlassian.net/path", "tenant.atlassian.net:443"):
            try:
                tenant(value)
                raise AssertionError("invalid host accepted")
            except ValueError:
                pass
        assert credential_key(SITE, EMAIL) != credential_key("other.atlassian.net", EMAIL)
        with tempfile.TemporaryDirectory() as tmp:
            app = ProjectOS(demo=True, no_ai=True, out_dir=Path(tmp))
            with patch("projectos.jira_sync.JiraClient", side_effect=AssertionError("demo network")):
                result = app.api("POST", ["sync", "connect"], {}, {"site": SITE})
                assert result[0] == 400
                app.sync.start(); app.sync.run(); assert app.sync.thread is None
        with fixture() as (app, b, r, _, folder):
            assert (folder / ".env").stat().st_mode & 0o777 == 0o600
            for body in ({"delete": True}, {"column": "jira_key", "value": "BW-999"}):
                assert app.api("POST", ["item", b["id"], b["items"][0]["id"]], {}, body)[0] == 400
            assert not [c for c in r.calls if c[0] != "GET"]

    def automatic_worker():
        with fixture() as (app, b, r, _, _):
            app.sync.start()
            app.api("POST", ["item", b["id"], b["items"][0]["id"]], {}, {"column": "name", "value": "Automatic push"})
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and r.issues["BW-1"]["fields"]["summary"] != "Automatic push":
                time.sleep(.05)
            assert r.issues["BW-1"]["fields"]["summary"] == "Automatic push"
            app.sync.stop(); assert not app.sync.thread.is_alive()

    return [("Jira edits pull without echo writes", pull), ("Local summary/status/owner/due/priority push and acknowledge", push),
            ("Concurrent edit conflicts require an explicit local choice", conflict_local), ("Use Jira resolves without an outbound write", conflict_remote),
            ("Pending local changes survive workspace restart", restart), ("New Jira issues import once; unavailable issues preserve local data", new_remote_and_missing),
            ("Pause prevents calls; resume drains pending edits", pause), ("Stale JQL results cannot undo a confirmed write", stale_search),
            ("A successful write with a failed response is reconciled without duplicate PUT", partial_write), ("Unavailable Jira transitions preserve pending local status", unavailable_transition),
            ("Auth/permission/rate-limit errors preserve data and do not expose credentials", auth_error), ("Unmapped local owners cannot silently unassign Jira issues", owner_mapping),
            ("Local edits remain intact during an in-flight pull", local_edits_during_pull), ("Tenant validation, secret permissions, demo isolation and link protections", safety),
            ("Background worker automatically sends an edit and stops cleanly", automatic_worker)]
