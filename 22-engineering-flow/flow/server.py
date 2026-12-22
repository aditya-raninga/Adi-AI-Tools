"""The local web server: a JSON API plus the static page, on 127.0.0.1 only. Standard library only.

Security:
- Binds to 127.0.0.1, never to the network.
- Rejects any request whose Host header is not 127.0.0.1:PORT or localhost:PORT (HTTP 421). That stops
  DNS-rebinding pages on the internet from talking to it through your browser.
- Every /api request must carry X-Session-Token equal to this session's random token (HTTP 401 otherwise).
  The page reads it from the URL fragment (#t=...), which browsers never send to servers or in Referer headers.
  The custom header also means another website cannot send these requests at all (no CORS is allowed).
- Secrets are write-only: the connect endpoint accepts them; nothing ever returns them.
- /templates/<file> serves only plain files directly inside templates/.
- Request bodies are capped (default 4 MB, for CSV imports); errors are JSON {"error": "..."}.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from .config import APP_NAME, TEMPLATES_DIR, WEB_DIR

MAX_BODY = 4_000_000
TOKEN_HEADER = "X-Session-Token"
STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css",
          "/charts.js": "charts.js", "/favicon.svg": "favicon.svg"}
PAGE_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
FILE_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'"
CTYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8",
          "svg": "image/svg+xml"}


def placeholder() -> bytes:
    return (f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{APP_NAME}</title></head>
<body style="font-family:system-ui,sans-serif;background:#0b0f1a;color:#dde3f0;padding:40px">
<h1>{APP_NAME} is running</h1><p>The web page (web/index.html) is not installed, but the API is up. The MCP server still works.</p>
</body></html>""").encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "LocalTool"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    @property
    def app(self):
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, *args) -> None:  # quiet: nothing about requests (or their headers) is logged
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
            left = min(n, 64_000_000)  # drain (bounded) so the client sees the 413 instead of a reset connection
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
            self.close_connection = True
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
        url = urlsplit(self.path)
        path = url.path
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
                parts = [unquote(p) for p in path.split("/") if p][1:]
                code, obj = self.app.handle(method, parts, {k: v[0] for k, v in parse_qs(url.query).items()}, body)
                return self._json(code, obj)
            if method != "GET":
                return self._error(405, "method not allowed")
            if path in STATIC:
                return self._static(STATIC[path])
            if path.startswith("/templates/"):
                return self._file(TEMPLATES_DIR, unquote(path[len("/templates/"):]))
            return self._error(404, "not found")
        except Exception as exc:  # never leak a traceback to the browser
            return self._error(500, f"{type(exc).__name__}: {exc}"[:300])

    def _static(self, name: str) -> None:
        f = WEB_DIR / name
        if not f.is_file():
            if name == "index.html":
                return self._send(200, placeholder(), "text/html; charset=utf-8", {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
            return self._error(404, "not found")
        ctype = CTYPES[name.rsplit(".", 1)[1]]
        self._send(200, f.read_bytes(), ctype, {"Content-Security-Policy": PAGE_CSP, "X-Frame-Options": "DENY"})

    def _file(self, folder: Path, name: str) -> None:
        """Only a plain file name directly inside `folder`: no sub-folders, no '..', no hidden files."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}", name or "") or ".." in name:
            return self._error(404, "not found")
        base = folder.resolve()
        target = (base / name).resolve()
        if target.parent != base or not target.is_file():
            return self._error(404, "not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".csv":
            ctype = "text/csv; charset=utf-8"
        self._send(200, target.read_bytes(), ctype, {"Content-Security-Policy": FILE_CSP,
                                                      "Content-Disposition": f'attachment; filename="{target.name}"'})


class LocalServer(ThreadingHTTPServer):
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


def make_server(app, port: int, token: Optional[str] = None) -> LocalServer:
    """Binds the preferred port, or a free one if it is taken (port 0 always picks a free one)."""
    try:
        return LocalServer(app, port, token)
    except OSError:
        return LocalServer(app, 0, token)


def serve_in_thread(server: LocalServer) -> threading.Thread:
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    t.start()
    return t
