"""The local web server: a JSON API plus the static page, on 127.0.0.1 only. Standard library only.

Security (same pattern as the other tools in this series):
- Binds to 127.0.0.1, never to the network.
- Rejects any request whose Host header is not 127.0.0.1:PORT or localhost:PORT (HTTP 421), which stops DNS rebinding.
- Every /api request must carry X-Session-Token equal to this session's random token (HTTP 401 otherwise). The page reads
  it from the URL fragment (#t=...), which browsers never send to servers. No CORS is allowed.
- Secrets are write-only: /api/connect accepts a token; nothing ever returns it.
- /templates/<file> serves only plain file names directly inside templates/.
- Request bodies are capped at 2 MB; errors are JSON {"error": "..."}.
"""
from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional, Tuple
from urllib.parse import unquote, urlsplit

from .config import TEMPLATES_DIR, WEB_DIR

MAX_BODY = 2_000_000
TOKEN_HEADER = "X-Session-Token"
STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css"}
PAGE_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PLACEHOLDER = b"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Account Health</title></head>
<body style="font-family:system-ui,sans-serif;background:#0d0b14;color:#e9e6f5;padding:40px">
<h1>Account Health is running</h1><p>The web page (web/index.html) is not installed, but the API is up.</p></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "AccountHealth"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    @property
    def app(self):
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, *args) -> None:
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: Optional[dict] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, code: int, message: str) -> None:
        self._json(code, {"error": message})

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip().lower()
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _token_ok(self) -> bool:
        given = self.headers.get(TOKEN_HEADER) or ""
        return hmac.compare_digest(given.encode("utf-8"), self.server.token.encode("utf-8"))  # type: ignore[attr-defined]

    def _body(self) -> Tuple[Optional[dict], str]:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, "bad Content-Length"
        if n > MAX_BODY:
            return None, "request body too large"
        raw = self.rfile.read(n) if n else b""
        if not raw.strip():
            return {}, ""
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, "body must be JSON"
        return (data, "") if isinstance(data, dict) else (None, "body must be a JSON object")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._route("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._error(405, "method not allowed")

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    def _route(self, method: str) -> None:
        if not self._host_ok():
            return self._error(421, "this server only answers requests addressed to 127.0.0.1 or localhost")
        path = urlsplit(self.path).path
        try:
            if path.startswith("/api/"):
                if not self._token_ok():
                    return self._error(401, "missing or wrong session token")
                body: dict = {}
                if method == "POST":
                    parsed, err = self._body()
                    if parsed is None:
                        return self._error(413 if "large" in err else 400, err)
                    body = parsed
                return self._api(method, [unquote(p) for p in path.split("/") if p][1:], body)
            if method != "GET":
                return self._error(405, "method not allowed")
            if path in STATIC:
                return self._static(STATIC[path])
            if path.startswith("/templates/"):
                return self._template(unquote(path[len("/templates/"):]))
            return self._error(404, "not found")
        except Exception as exc:  # never leak a traceback to the browser
            return self._error(500, f"{type(exc).__name__}: {exc}"[:300])

    def _static(self, name: str) -> None:
        f = WEB_DIR / name
        if not f.is_file():
            if name == "index.html":
                return self._send(200, PLACEHOLDER, "text/html; charset=utf-8", {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
            return self._error(404, "not found")
        ctype = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}[name.rsplit(".", 1)[1]]
        self._send(200, f.read_bytes(), ctype, {"Content-Security-Policy": PAGE_CSP, "X-Frame-Options": "DENY"})

    def _template(self, name: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.csv", name or "") or ".." in name:
            return self._error(404, "not found")
        base = TEMPLATES_DIR.resolve()
        target = (base / name).resolve()
        if target.parent != base or not target.is_file():
            return self._error(404, "not found")
        self._send(200, target.read_bytes(), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{target.name}"', "Content-Security-Policy": "default-src 'none'"})

    # ------------------------------------------------------------------ API

    def _api(self, method: str, parts: list, body: dict) -> None:
        app = self.app
        head = parts[0] if parts else ""
        route = (method, head, len(parts))
        if route == ("GET", "status", 1):
            return self._json(200, app.status())
        if route == ("GET", "portfolio", 1):
            return self._json(200, app.portfolio())
        if route == ("GET", "account", 2):
            acc = app.account(parts[1])
            return self._json(200, acc) if acc else self._error(404, "unknown account")
        if route == ("GET", "alerts", 1):
            return self._json(200, {"alerts": app.alerts()})
        if route == ("GET", "plays", 1):
            return self._json(200, app.plays())
        if route == ("POST", "plays", 2) and parts[1] == "start":
            ok, detail = app.start_play(str(body.get("account", "")), str(body.get("play", "")))
            return self._json(200 if ok else 400, {"ok": ok, "key": detail} if ok else {"error": detail})
        if route == ("POST", "plays", 2) and parts[1] == "step":
            step = body.get("step")
            if not isinstance(step, int):
                return self._error(400, "step must be a number")
            ok = app.set_step(str(body.get("key", "")), step, bool(body.get("done")))
            return self._json(200 if ok else 404, {"ok": ok})
        if route == ("POST", "plays", 2) and parts[1] == "status":
            ok = app.close_play(str(body.get("key", "")), str(body.get("status", "")))
            return self._json(200 if ok else 400, {"ok": ok})
        if route == ("POST", "ask", 1):
            q = body.get("question")
            if not isinstance(q, str):
                return self._error(400, "question must be a string")
            return self._json(200, app.ask(q))
        if route == ("POST", "refresh", 1):
            return self._json(200, {"ok": app.refresh_async()})
        if route == ("POST", "import", 1):
            files = body.get("files")
            if not isinstance(files, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in files.items()):
                return self._error(400, "files must be an object of file name to text")
            ok, detail = app.import_files(files)
            if ok:
                app.refresh_async()
            return self._json(200, {"ok": ok, "detail": detail})
        if route == ("POST", "connect", 2) and parts[1] == "slack":
            ok, detail = app.connect_slack(str(body.get("token", "")))
            return self._json(200, {"ok": ok, "detail": detail})
        if route == ("POST", "disconnect", 2) and parts[1] == "slack":
            ok, detail = app.disconnect_slack()
            return self._json(200, {"ok": ok, "detail": detail})
        return self._error(404, "unknown API endpoint")


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, app, port: int, token: Optional[str] = None):
        self.app = app
        self.token = token or secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def port(self) -> int:
        return self.server_address[1]

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/#t={self.token}"


def make_server(app, port: int, token: Optional[str] = None) -> AppServer:
    """Binds the preferred port, or a free one if it is taken (port 0 always picks a free one)."""
    try:
        return AppServer(app, port, token)
    except OSError:
        return AppServer(app, 0, token)


def serve_in_thread(server: AppServer) -> threading.Thread:
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    t.start()
    return t
