"""The local web server: a JSON API plus the static pages, on 127.0.0.1 only. Standard library only.

Security (the same pattern as Sentinel, tool 1):
- Binds to 127.0.0.1, never to the network.
- Rejects any request whose Host header is not 127.0.0.1:PORT or localhost:PORT (HTTP 421), which stops
  DNS-rebinding pages on the internet from talking to it through your browser.
- Every /api request must carry X-Session-Token equal to this session's random token (HTTP 401 otherwise).
  The page reads it from the URL fragment (#t=...), which browsers never send to servers or in Referer headers.
  The custom header also means another website cannot send these requests at all (no CORS is allowed).
- Secrets are never returned. Downloads go through /api/download/<file> too, so they also need the token.
- Request bodies are capped at 2 MB; errors are JSON {"error": "..."} and never include a traceback.
"""
from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from .config import APP_NAME, STATIC_PAGES, WEB_DIR

TOKEN_HEADER = "X-Session-Token"
MAX_BODY = 2_000_000
PAGE_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
TYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8",
         "svg": "image/svg+xml"}
DOWNLOAD_TYPES = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".md": "text/markdown; charset=utf-8",
                  ".csv": "text/csv; charset=utf-8", ".json": "application/json; charset=utf-8", ".html": "text/html; charset=utf-8",
                  ".ics": "text/calendar; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    server_version = APP_NAME.replace(" ", "")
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
        if n < 0 or n > MAX_BODY:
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
                if method == "GET" and parts[:1] == ["download"] and len(parts) == 2:
                    return self._download(parts[1])
                code, obj = self.app.api(method, parts, {k: v[-1] for k, v in parse_qs(url.query).items()}, body)
                return self._json(code, obj)
            if method != "GET":
                return self._error(405, "method not allowed")
            if path in STATIC_PAGES:
                return self._static(STATIC_PAGES[path])
            return self._error(404, "not found")
        except Exception:
            return self._error(500, "Could not complete this request. Check local inputs and output permissions.")

    def _static(self, name: str) -> None:
        f = WEB_DIR / name
        if not f.is_file():
            return self._error(404, "not found")
        ctype = TYPES.get(name.rsplit(".", 1)[1], "application/octet-stream")
        self._send(200, f.read_bytes(), ctype, {"Content-Security-Policy": PAGE_CSP, "X-Frame-Options": "SAMEORIGIN"})

    def _download(self, name: str) -> None:
        """Only a plain file name directly inside output/files: no sub-folders, no '..', no hidden files."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._&()-]{0,200}", name or "") or ".." in name:
            return self._error(404, "not found")
        if self.app.files_dir.is_symlink() or (self.app.files_dir / name).is_symlink():
            return self._error(404, "not found")
        base = self.app.files_dir.resolve()
        target = (base / name).resolve()
        if target.parent != base or not target.is_file():
            return self._error(404, "not found")
        ctype = DOWNLOAD_TYPES.get(target.suffix.lower(), "application/octet-stream")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", target.name)
        self._send(200, target.read_bytes(), ctype, {"Content-Disposition": f'attachment; filename="{safe}"',
                                                     "Content-Security-Policy": "default-src 'none'"})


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

    def url(self, page: str = "/") -> str:
        return f"http://127.0.0.1:{self.port}{page}#t={self.token}"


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
