#!/usr/bin/env python3
"""Tiny stdlib mock of the Sentinel HTTP API, for developing web/ without the real backend.

It serves web/index.html, app.js and styles.css, and implements the contract in SENTINEL_SPEC.md
from dev/fixture.json, using the same security rules as the real server:
  - binds 127.0.0.1 only;
  - rejects any request whose Host header is not 127.0.0.1:PORT or localhost:PORT (DNS rebinding);
  - every /api request must carry X-Sentinel-Token equal to the session token;
  - secrets sent to /api/connect are never returned.
All state (action states, connections, generated reports) is kept in memory; nothing is written to disk.

Usage:
  python3 web/dev/mock_server.py [--port 8765] [--token TOKEN] [--scenario demo|firstrun|clear|error] [--delay SECONDS]

Scenarios:
  demo      the fixture as-is (demo mode, 9 open next steps)
  firstrun  not demo, nothing connected: the page opens on the Connect screen
  clear     connected, but no open next steps ("you're clear")
  error     /api/briefing fails with a 500, to see the inline error state
Dev wrapper: http://127.0.0.1:PORT/dev/frame/375#t=TOKEN shows the app inside a 375px-wide iframe;
  add &do=expand,expand9,key:j,ask,drawer,help,refresh,filter,handled to script clicks for screenshots.
Connect tip: any field value "bad" makes the connection test fail, so you can see the error detail.
"""
import argparse
import copy
import datetime
import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote

FRAME_PAGE = """<!doctype html><meta charset="utf-8"><title>Sentinel at %(w)dpx</title>
<style>html,body{margin:0;background:#111;height:100%%}iframe{display:block;border:0;width:%(w)dpx;height:100%%}</style>
<iframe id="f" title="Sentinel"></iframe>
<script>
// Dev only. Hash: #t=TOKEN[&do=step,step...] where a step is expand | expandN | key:X | ask | drawer | help | refresh | filter | handled.
var params = {};
location.hash.slice(1).split("&").forEach(function (p) { var i = p.indexOf("="); if (i > 0) params[p.slice(0, i)] = decodeURIComponent(p.slice(i + 1)); });
var f = document.getElementById("f");
f.src = "/#t=" + encodeURIComponent(params.t || "");
f.onload = function () {
  var steps = (params["do"] || "").split(",").filter(Boolean), d = f.contentDocument;
  function q(sel) { return d.querySelector(sel); }
  function run(i) {
    if (i >= steps.length) return;
    var st = steps[i];
    if (st === "expand") q(".card-main").click();
    if (/^expand\\d+$/.test(st)) d.querySelectorAll(".card-main")[+st.slice(6) - 1].click();
    if (st.indexOf("key:") === 0) { var k = st.slice(4); var t = d.activeElement || d.body; t.dispatchEvent(new KeyboardEvent("keydown", { key: k === "enter" ? "Enter" : k, bubbles: true })); }
    if (st === "ask") { q("#ask-input").value = "Why is Kestrel at Red?"; q("#ask-form").requestSubmit(); setTimeout(function () { var c = q(".cite"); if (c) c.click(); }, 500); }
    if (st === "drawer") q("#btn-reports").click();
    if (st === "help") q("#btn-help").click();
    if (st === "refresh") q("#btn-refresh").click();
    if (st === "filter") q(".pulse-row").click();
    if (st === "handled") { var b = q(".handled-toggle button"); if (b) b.click(); }
    setTimeout(function () { run(i + 1); }, 900);
  }
  setTimeout(function () { run(0); }, 1200);
};
</script>
"""

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/index.html": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/styles.css": ("styles.css", "text/css; charset=utf-8")}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "SAMEORIGIN",
}


def now_iso():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


class MockState(object):
    def __init__(self, fixture, scenario):
        self.lock = threading.Lock()
        self.scenario = scenario
        self.status = copy.deepcopy(fixture["status"])
        self.briefing = copy.deepcopy(fixture["briefing"])
        self.reports = copy.deepcopy(fixture["reports"])
        self.ask_answers = fixture["ask_answers"]
        self.report_files = {}
        self.refresh_until = 0.0
        self.evidence = {}
        for a in self.briefing["actions"]:
            for e in a["evidence"]:
                self.evidence[e["id"]] = e
        for r in self.reports:
            name = r["url"].rsplit("/", 1)[-1]
            self.report_files[name] = (self.render_report_html(r["title"]), "text/html; charset=utf-8")
        if scenario == "firstrun":
            self.status["demo"] = False
            self.status["ai"] = "live"
            self.status["last_refresh"] = None
            self.status["warnings"] = []
            self.status["plugins"] = []
            for c in self.status["connections"]:
                c["status"] = "not_connected"
                c["detail"] = ""
                c["last_sync"] = None
                c["counts"] = {"messages": 0, "tasks": 0, "deals": 0}
                if c["id"] == "gmail":
                    c["needs"] = "pip install google-api-python-client google-auth-oauthlib"
            self.reports = []
        elif scenario == "clear":
            self.status["demo"] = False
            self.status["ai"] = "off"
            self.status["warnings"] = []
            for a in self.briefing["actions"]:
                a["state"] = "done"
            self.briefing["greeting"] = "Good morning, Aditya. Nothing needs you right now."
            self.briefing["summary"] = "All clients are stable and every loop is closed."
            self.briefing["counts"] = {"total": 0, "client": 0, "delivery": 0, "sales": 0, "admin": 0}
            self.briefing["ai_note"] = "Claude is off: steps are ranked by the deterministic score only."

    # --- status / refresh -------------------------------------------------
    def get_status(self):
        with self.lock:
            st = copy.deepcopy(self.status)
            st["refreshing"] = time.time() < self.refresh_until
            if not st["refreshing"] and self.refresh_until:
                st["last_refresh"] = self.status["last_refresh"]
            return st

    def start_refresh(self, seconds=4.5):
        with self.lock:
            if time.time() < self.refresh_until:
                return
            self.refresh_until = time.time() + seconds
        t = threading.Timer(seconds, self._finish_refresh)
        t.daemon = True
        t.start()

    def _finish_refresh(self):
        with self.lock:
            stamp = now_iso()
            self.status["last_refresh"] = stamp
            for c in self.status["connections"]:
                if c["status"] == "connected":
                    c["last_sync"] = stamp
            self.briefing["generated_at"] = stamp

    # --- connections --------------------------------------------------------
    def connect(self, cid, fields):
        with self.lock:
            conn = next((c for c in self.status["connections"] if c["id"] == cid), None)
            if conn is None:
                return 404, {"error": "Unknown system: %s" % cid}
            if not isinstance(fields, dict):
                return 400, {"error": "fields must be an object"}
            if conn.get("needs"):
                return 200, {"ok": False, "detail": "Install the missing packages first: " + conn["needs"]}
            for f in conn["fields"]:
                val = fields.get(f["name"])
                if val is None and f["secret"] and conn["status"] == "connected":
                    continue  # keep the saved secret
                if not str(val or "").strip():
                    return 200, {"ok": False, "detail": "%s is required." % f["label"]}
                if str(val).strip().lower() == "bad":
                    conn["status"] = "error"
                    conn["detail"] = "%s rejected the %s (401 invalid_auth). Nothing was saved." % (conn["name"], f["label"].lower())
                    return 200, {"ok": False, "detail": conn["detail"]}
            for f in conn["fields"]:
                if not f["secret"] and f["name"] in fields:
                    f["value"] = str(fields[f["name"]])  # secrets are write-only: never stored back into status
            conn["status"] = "connected"
            conn["detail"] = "Test passed: read access confirmed."
            conn["last_sync"] = None
            return 200, {"ok": True, "detail": "Test passed: read access confirmed. Press Refresh to sync."}

    def disconnect(self, cid):
        with self.lock:
            conn = next((c for c in self.status["connections"] if c["id"] == cid), None)
            if conn is None:
                return 404, {"error": "Unknown system: %s" % cid}
            conn["status"] = "not_connected"
            conn["detail"] = ""
            conn["last_sync"] = None
            return 200, {"ok": True}

    # --- briefing / actions ---------------------------------------------------
    def get_briefing(self):
        with self.lock:
            return copy.deepcopy(self.briefing)

    def set_action(self, aid, state):
        if state not in ("done", "snoozed", "dismissed", "open"):
            return 400, {"error": "state must be done, snoozed, dismissed or open"}
        with self.lock:
            for a in self.briefing["actions"]:
                if a["id"] == aid:
                    a["state"] = state
                    return 200, {"ok": True}
        return 404, {"error": "Unknown action: %s" % aid}

    # --- ask ------------------------------------------------------------------------
    def ask(self, question):
        q = str(question or "").strip().lower()
        if not q:
            return 400, {"error": "Ask a question first."}
        for entry in self.ask_answers:
            if any(k in q for k in entry["keywords"]):
                return 200, {"answer": entry["answer"], "mode": entry["mode"],
                             "citations": [self.evidence[i] for i in entry["citations"] if i in self.evidence]}
        words = [w for w in q.replace("?", " ").split() if len(w) > 3]
        hits = [e for e in self.evidence.values() if any(w in e["excerpt"].lower() for w in words)][:4]
        if hits:
            return 200, {"answer": "Claude is off; here's what matches your question in the evidence.", "mode": "search", "citations": hits}
        return 200, {"answer": "Claude is off and nothing in the evidence matches that. Try a client name.", "mode": "search", "citations": []}

    # --- reports ----------------------------------------------------------------------
    @staticmethod
    def render_report_html(title):
        safe = (title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        return ("<!doctype html><meta charset='utf-8'><title>%s</title>"
                "<body style='font-family:system-ui;max-width:720px;margin:40px auto'>"
                "<h1>%s</h1><p>Mock report generated by web/dev/mock_server.py.</p></body>" % (safe, safe))

    def make_report(self, kind):
        titles = {"daily": "Daily briefing", "weekly": "Weekly client report", "portfolio": "Portfolio report"}
        if kind not in titles:
            return 404, {"error": "kind must be daily, weekly or portfolio"}
        stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        base = "%s-%s" % (kind, stamp)
        title = "%s, %s" % (titles[kind], datetime.datetime.now().strftime("%a %d %b %Y %H:%M"))
        with self.lock:
            self.report_files[base + ".html"] = (self.render_report_html(title), "text/html; charset=utf-8")
            self.report_files[base + ".md"] = ("# %s\n\nMock report.\n" % title, "text/markdown; charset=utf-8")
            self.report_files[base + ".csv"] = ("rank,title,client,category\n1,Mock action,Kestrel Logistics,client\n", "text/csv; charset=utf-8")
            self.reports.append({"kind": kind, "title": title, "path": "output/reports/%s.html" % base,
                                 "url": "/reports/%s.html" % base, "created": now_iso()})
        u = "/reports/" + base
        return 200, {"ok": True, "url": u + ".html", "formats": {"html": u + ".html", "md": u + ".md", "csv": u + ".csv"}}


def make_handler(state, token, port, delay):
    allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class Handler(BaseHTTPRequestHandler):
        server_version = "SentinelMock"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet, and never log headers (the token lives there)
            sys.stderr.write("  %s %s\n" % (self.command, urlsplit(self.path).path))

        def send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else (
                json.dumps(body).encode("utf-8") if ctype.startswith("application/json") else body.encode("utf-8"))
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def guard(self):
            if self.headers.get("Host", "") not in allowed_hosts:
                self.send(421, {"error": "Bad Host header."})
                return False
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                got = self.headers.get("X-Sentinel-Token", "")
                if not hmac.compare_digest(got.encode("utf-8"), token.encode("utf-8")):
                    self.send(401, {"error": "Missing or wrong session token."})
                    return False
            return True

        def body_json(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1000000:
                return None
            raw = self.rfile.read(n) if n else b"{}"
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                return None
            return data if isinstance(data, dict) else None

        def do_GET(self):
            if not self.guard():
                return
            path = urlsplit(self.path).path
            if delay and path.startswith("/api/"):
                time.sleep(delay)
            if path in STATIC:
                name, ctype = STATIC[path]
                with open(os.path.join(WEB, name), "rb") as f:
                    return self.send(200, f.read(), ctype)
            if path.startswith("/dev/frame/"):
                # Dev only: same-origin wrapper that shows the app in a narrow iframe. The token stays in the
                # wrapper's own #fragment and is handed to the iframe, so it never reaches the server here.
                try:
                    w = max(320, min(1600, int(path.rsplit("/", 1)[-1])))
                except ValueError:
                    return self.send(404, {"error": "Not found"})
                return self.send(200, FRAME_PAGE % {"w": w}, "text/html; charset=utf-8")
            if path == "/api/status":
                return self.send(200, state.get_status())
            if path == "/api/briefing":
                if state.scenario == "error":
                    return self.send(500, {"error": "Analysis failed: Jira returned 503 for project KES (mock)."})
                return self.send(200, state.get_briefing())
            if path == "/api/reports":
                with state.lock:
                    return self.send(200, {"reports": copy.deepcopy(state.reports)})
            if path.startswith("/reports/"):
                name = unquote(path[len("/reports/"):])
                item = state.report_files.get(name)
                if item is None or "/" in name or ".." in name:
                    return self.send(404, {"error": "Not found"})
                return self.send(200, item[0], item[1])
            return self.send(404, {"error": "Not found"})

        do_HEAD = do_GET

        def do_POST(self):
            if not self.guard():
                return
            path = urlsplit(self.path).path
            if delay:
                time.sleep(delay)
            body = self.body_json()
            if body is None:
                return self.send(400, {"error": "Body must be a JSON object."})
            parts = [unquote(p) for p in path.split("/") if p]
            if parts[:2] == ["api", "connect"] and len(parts) == 3:
                return self.send(*state.connect(parts[2], body.get("fields", {})))
            if parts[:2] == ["api", "disconnect"] and len(parts) == 3:
                return self.send(*state.disconnect(parts[2]))
            if path == "/api/refresh":
                state.start_refresh()
                return self.send(200, {"ok": True})
            if parts[:2] == ["api", "action"] and len(parts) == 3:
                return self.send(*state.set_action(parts[2], body.get("state")))
            if path == "/api/ask":
                return self.send(*state.ask(body.get("question")))
            if parts[:2] == ["api", "reports"] and len(parts) == 3:
                return self.send(*state.make_report(parts[2]))
            return self.send(404, {"error": "Not found"})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Mock Sentinel API for UI development.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default="", help="session token (default: random)")
    ap.add_argument("--scenario", choices=["demo", "firstrun", "clear", "error"], default="demo")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds of latency on /api calls")
    args = ap.parse_args()
    with open(os.path.join(HERE, "fixture.json"), "r", encoding="utf-8") as f:
        fixture = json.load(f)
    token = args.token or secrets.token_urlsafe(24)
    state = MockState(fixture, args.scenario)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(state, token, args.port, args.delay))
    httpd.daemon_threads = True
    print("Sentinel mock (%s) on http://127.0.0.1:%d/#t=%s" % (args.scenario, args.port, token))
    print("Ctrl+C to stop.")
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
