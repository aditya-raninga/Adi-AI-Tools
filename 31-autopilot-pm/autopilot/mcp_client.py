"""A small MCP client: starts a sibling tool's mcp_server.py over stdio and speaks JSON-RPC 2.0 to it.

Standard library only. Every read has a timeout, the child is always stopped on close, and nothing a sibling
prints can crash the caller: bad JSON, a crash, a hang or an error reply all become an MCPError.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "autopilot-pm", "version": "2.0.0"}


class MCPError(Exception):
    pass


class MCPClient:
    def __init__(self, server: Path, args: Optional[List[str]] = None, cwd: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
                 timeout: float = 120.0, python: Optional[str] = None):
        self.server = Path(server)
        self.args = list(args or [])
        self.cwd = Path(cwd) if cwd else self.server.parent
        self.env = env
        self.timeout = timeout
        self.python = python or sys.executable
        self.proc: Optional[subprocess.Popen] = None
        self._lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self._next = 1
        self.server_info: dict = {}
        self.stderr_tail: List[str] = []

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> "MCPClient":
        env = dict(self.env if self.env is not None else os.environ)
        env.setdefault("THIRTY_TOOLS_NO_PROMPT", "1")
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self.proc = subprocess.Popen([self.python, str(self.server)] + self.args, cwd=str(self.cwd), env=env,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                         encoding="utf-8", errors="replace", bufsize=1)
        except OSError as exc:
            raise MCPError(f"could not start {self.server.parent.name}: {exc}")
        threading.Thread(target=self._pump, args=(self.proc.stdout, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, False), daemon=True).start()
        return self

    def _pump(self, stream, is_out: bool) -> None:
        try:
            for line in stream:
                if is_out:
                    self._lines.put(line)
                else:
                    self.stderr_tail = (self.stderr_tail + [line.rstrip()])[-20:]
        except (ValueError, OSError):
            pass
        if is_out:
            self._lines.put(None)

    def close(self) -> None:
        p = self.proc
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=3)
        self.proc = None

    def __enter__(self) -> "MCPClient":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ JSON-RPC

    def _send(self, obj: dict) -> None:
        if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None:
            raise MCPError(f"{self.server.parent.name} is not running" + self._why())
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise MCPError(f"{self.server.parent.name} stopped accepting input: {exc}" + self._why())

    def _why(self) -> str:
        tail = [x for x in self.stderr_tail if x.strip()]
        return f" ({tail[-1][:160]})" if tail else ""

    def request(self, method: str, params: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        rid = self._next
        self._next += 1
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, **({"params": params} if params is not None else {})})
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise MCPError(f"{self.server.parent.name} did not answer {method} within {int(timeout or self.timeout)} s")
            try:
                line = self._lines.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            if line is None:
                raise MCPError(f"{self.server.parent.name} exited during {method}" + self._why())
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # stray output on stdout: ignore it, keep waiting for our reply
            if not isinstance(msg, dict) or msg.get("id") != rid:
                continue
            if "error" in msg:
                err = msg["error"] or {}
                raise MCPError(f"{method} failed: {err.get('message', 'error')} (code {err.get('code')})")
            return msg.get("result")

    def notify(self, method: str, params: Optional[dict] = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    # ------------------------------------------------------------------ MCP

    def initialize(self) -> dict:
        res = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO}, timeout=self.timeout)
        if not isinstance(res, dict) or "capabilities" not in res:
            raise MCPError("initialize returned an unexpected reply")
        self.server_info = res.get("serverInfo") or {}
        self.notify("notifications/initialized")
        return res

    def list_tools(self) -> List[dict]:
        res = self.request("tools/list", {}, timeout=self.timeout)
        tools = (res or {}).get("tools") if isinstance(res, dict) else None
        if not isinstance(tools, list):
            raise MCPError("tools/list returned no tool list")
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    def call(self, name: str, arguments: Optional[dict] = None, timeout: Optional[float] = None) -> dict:
        """Returns {"ok", "data" (structuredContent or parsed text), "text"}; tool-level errors come back with ok False."""
        res = self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        if not isinstance(res, dict):
            raise MCPError("tools/call returned an unexpected reply")
        text = "\n".join(c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict) and c.get("type") == "text")
        data = res.get("structuredContent")
        if data is None and text:
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        return {"ok": not res.get("isError"), "data": data, "text": text}
