"""Checks for the first-run guide and API key prompt.

The interactive check runs the tool inside a pseudo-terminal, exactly as a person
would see it, presses Enter at the key prompt and confirms the demo still completes.
"""
from __future__ import annotations

import importlib
import os
import select
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Tuple


def checks(package: str, tool: Path) -> List[Tuple[str, Callable[[], None]]]:
    fr = importlib.import_module(f"{package}.first_run")

    def key_format():
        assert fr.KEY_PATTERN.match("sk-ant-api03-" + "a" * 40)
        for bad in ("", "sk-1234", "sk-ant-short", "hello sk-ant-api03-" + "a" * 40):
            assert not fr.KEY_PATTERN.match(bad), bad

    def save_key_private_and_preserving():
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("SLACK_TOKEN=xoxb-1\nANTHROPIC_API_KEY=old\n# note\n", encoding="utf-8")
            fr.save_key(path, "sk-ant-api03-" + "b" * 40)
            text = path.read_text(encoding="utf-8")
            assert "SLACK_TOKEN=xoxb-1" in text and "# note" in text and "=old" not in text
            assert text.count("ANTHROPIC_API_KEY=") == 1
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600, oct(os.stat(path).st_mode)

    def env_file_location():
        assert fr.env_file(tool) == tool.parent / ".env" if (tool.parent / ".env.example").exists() else tool / ".env"

    def guide_reads_the_tools_own_summary():
        title, summary = fr.how_to_use(tool)
        assert title and len(summary) > 40, (title, summary)

    def no_prompt_without_a_terminal():
        env = {"X": "1"}
        assert fr.ensure_key(env, tool) is env  # the evals run without a terminal: nothing is asked

    def interactive_skip_runs_demo():
        if os.name == "nt":
            return
        import pty

        env = dict(os.environ)
        env.pop(fr.NO_PROMPT_ENV, None)
        env[fr.TEST_NO_KEY_ENV] = "1"  # the child acts as if no key is saved and never uses one, so this stays free
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(str(tool))
            os.execve(sys.executable, [sys.executable, "run.py", "--demo", "--no-open"], env)
        out, sent, deadline = b"", False, time.monotonic() + 240
        while time.monotonic() < deadline:
            r, _, _ = select.select([fd], [], [], 0.5)
            if r:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    chunk = b""
                out += chunk
                if not chunk:
                    break
            if not sent and b"press Enter to skip" in out:
                os.write(fd, b"\n")
                sent = True
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        text = out.decode("utf-8", "replace")
        assert "How to use it" in text and "HOW_TO_USE.md" in text, text[-600:]
        assert sent, "the key prompt never appeared"
        assert "Skipped." in text, text[-600:]
        assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, text[-800:]

    return [
        ("Key format check accepts real keys and rejects junk", key_format),
        ("Saved key replaces only its own line and is readable only by the user (600)", save_key_private_and_preserving),
        ("Key is saved to the shared .env in the main folder", env_file_location),
        ("Welcome guide shows this tool's own summary from HOW_TO_USE.md", guide_reads_the_tools_own_summary),
        ("Never prompts when run by a script, MCP client or the evals", no_prompt_without_a_terminal),
        ("In a real terminal: guide and key prompt appear, Enter skips, demo completes", interactive_skip_runs_demo),
    ]
