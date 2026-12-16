"""Small helpers shared by this tool's eval suites: run checks, write the scorecard, talk to the local server, start
run.py as a subprocess and drive the MCP server over stdio. Everything runs offline, on port 0, in temporary folders."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

Row = Tuple[str, str, bool, str, float]


def run_suite(name: str, items) -> List[Row]:
    rows = []
    for title, fn in items:
        start = time.monotonic()
        try:
            fn()
            rows.append((name, title, True, "", time.monotonic() - start))
        except Exception as exc:
            rows.append((name, title, False, f"{type(exc).__name__}: {exc}"[:300], time.monotonic() - start))
    return rows


def write_scorecard(path: Path, title: str, rows: List[Row], quiet: bool = False) -> int:
    passed = sum(1 for r in rows if r[2])
    lines = [f"# Eval scorecard: {title}", "", f"{passed}/{len(rows)} checks passed. Suites: " + ", ".join(sorted({r[0] for r in rows})) + ".", "",
             "| Suite | Check | Result |", "|---|---|---|"]
    for suite, check, ok, err, _ in rows:
        lines.append(f"| {suite} | {check} | {'pass' if ok else 'FAIL: ' + err.replace('|', '/')} |")
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    if not quiet:
        for suite, check, ok, err, _ in rows:
            print(f"  {'PASS' if ok else 'FAIL'}  [{suite}] {check}" + ("" if ok else f"\n        {err}"))
        print(f"\n  {passed}/{len(rows)} passed. Scorecard: evals/{path.name}")
    return 0 if passed == len(rows) else 1


def offline_env(output_env: str, out: Path) -> Dict[str, str]:
    env = dict(os.environ)
    env["THIRTY_TOOLS_TEST_NO_KEY"] = "1"  # never use a saved key, so the offline suites stay free
    env["THIRTY_TOOLS_NO_PROMPT"] = "1"
    env["ANTHROPIC_API_KEY"] = ""
    env[output_env] = str(out)
    return env


def req(port: int, path: str, token: str = "", method: str = "GET", body=None, host: str = "") -> Tuple[int, bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-Session-Token"] = token
    if data is not None:
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def jreq(port: int, path: str, token: str, method: str = "GET", body=None) -> dict:
    code, raw = req(port, path, token, method, body)
    assert code == 200, f"{method} {path} returned {code}: {raw[:300]!r}"
    return json.loads(raw.decode("utf-8"))


def demo_subprocess(tool: Path, env: Dict[str, str], check: Callable[[int, str], None], extra: Optional[List[str]] = None) -> str:
    """Starts run.py --demo --no-open --port 0, finds the link it prints, runs `check(port, token)`, then stops it with Ctrl+C."""
    proc = subprocess.Popen([sys.executable, str(tool / "run.py"), "--demo", "--no-open", "--port", "0"] + (extra or []), cwd=tool, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        url, lines = "", []
        end = time.monotonic() + 120
        while time.monotonic() < end and not url:
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line)
            if "#t=" in line:
                url = line.strip().split()[-1]
        assert url, "the server never printed its link: " + "".join(lines)[-400:]
        assert url.startswith("http://127.0.0.1:") and url == "".join(lines[-1].split()), "the link must be on its own line"
        port, token = int(url.split(":")[2].split("/")[0]), url.split("#t=")[1]
        check(port, token)
        proc.send_signal(signal.SIGINT)
        rest, _ = proc.communicate(timeout=30)
        assert proc.returncode == 0 and "Stopped." in rest, (proc.returncode, rest[-300:])
        return "".join(lines) + rest
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def mcp_session(tool: Path, env: Dict[str, str], calls: List[Tuple[str, dict]], demo: bool = True) -> Dict[int, dict]:
    """Runs one full MCP stdio session: initialize, the initialized notification, tools/list, each call, and an unknown method.
    Returns replies by id: 1 initialize, 2 tools/list, 3.. the calls, and the last id the unknown method."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                       "clientInfo": {"name": "eval", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    for i, (name, args) in enumerate(calls, 3):
        msgs.append({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}})
    msgs.append({"jsonrpc": "2.0", "id": len(calls) + 3, "method": "no/such/method"})
    proc = subprocess.run([sys.executable, str(tool / "mcp_server.py")] + (["--demo"] if demo else []),
                          input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, timeout=300, env=env)
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {r["id"]: r for r in replies}
    assert len(replies) == len(calls) + 3, f"expected {len(calls) + 3} replies (none to the notification), got {len(replies)}: {proc.stderr[-400:]}"
    return by_id
