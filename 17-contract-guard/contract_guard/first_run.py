"""First-run welcome and API key prompt.

When someone runs the tool in a terminal and no Claude API key is set up, this shows
a short "how to use" guide and asks for the key. The key is typed hidden, checked, and
saved to the .env file so only the user's own account can read it. Pressing Enter
skips it: the demo still works with its saved example, and your own data is analysed
without Claude.

It never prompts when the tool is run by a script, an MCP client or the evals
(no interactive terminal), or with --check or --no-ai.
"""
from __future__ import annotations

import getpass
import os
import re
import sys
from pathlib import Path
from typing import Dict, List

KEY_NAME = "ANTHROPIC_API_KEY"
KEY_PATTERN = re.compile(r"^sk-ant-[A-Za-z0-9_\-]{20,}$")
CONSOLE_URL = "https://console.anthropic.com/settings/keys"
NO_PROMPT_ENV = "THIRTY_TOOLS_NO_PROMPT"
TEST_NO_KEY_ENV = "THIRTY_TOOLS_TEST_NO_KEY"  # evals only: behave as if no key were saved, and never use one


def interactive() -> bool:
    if os.environ.get(NO_PROMPT_ENV):
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def env_file(tool_dir: Path) -> Path:
    """The shared .env in the main folder when the tool sits in the full download, else the tool's own."""
    parent = tool_dir.parent
    if (parent / ".env.example").exists() or (parent / ".env").exists():
        return parent / ".env"
    return tool_dir / ".env"


def how_to_use(tool_dir: Path) -> List[str]:
    """Title and the first paragraph of 'What it does' from the tool's own guide."""
    guide = tool_dir / "HOW_TO_USE.md"
    title, summary = tool_dir.name.split("-", 1)[-1].replace("-", " ").title(), ""
    try:
        text = guide.read_text(encoding="utf-8")
        first = text.splitlines()[0].lstrip("# ").strip()
        title = first.split(":")[0] or title
        m = re.search(r"## What it does\s+(.+?)\n\s*\n(.+?)\n\s*\n", text, flags=re.S)
        if m:
            summary = " ".join(p.strip() for p in m.groups() if not p.lstrip().startswith(("-", "|", "#")))
    except (OSError, IndexError):
        pass
    summary = re.sub(r"\*\*|`", "", re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", summary))
    return [title, summary]


def _wrap(text: str, width: int = 78, indent: str = "  ") -> str:
    words, lines, line = text.split(), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > width - len(indent):
            lines.append(indent + line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        lines.append(indent + line)
    return "\n".join(lines)


def show_guide(tool_dir: Path) -> None:
    title, summary = how_to_use(tool_dir)
    py = "py" if os.name == "nt" else "python3"
    print(f"\n  {title}\n  " + "=" * len(title))
    if summary:
        print(_wrap(summary))
    print(f"""
  How to use it
    {py} run.py --demo     try it on made-up sample data (no setup needed)
    {py} run.py --check    see what is set up and what is missing
    {py} run.py            run it on your own data (needs settings.ini)
    {py} run.py --help     every option

  The full guide is HOW_TO_USE.md in this folder.
""")


def save_key(path: Path, key: str) -> None:
    """Writes or replaces the key line, keeping everything else, readable only by this user."""
    lines: List[str] = []
    if path.exists():
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if not re.match(rf"\s*{KEY_NAME}\s*=", ln)]
    lines.append(f"{KEY_NAME}={key}")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o600)


def verify_key(key: str) -> str:
    """'ok', 'bad' or 'unknown'. Uses a free models lookup when the Claude add-on is installed."""
    try:
        import anthropic
    except ImportError:
        return "unknown"
    try:
        anthropic.Anthropic(api_key=key, max_retries=1, timeout=15).models.list(limit=1)
        return "ok"
    except anthropic.AuthenticationError:
        return "bad"
    except Exception:
        return "unknown"


def ensure_key(env: Dict[str, str], tool_dir: Path, demo: bool = False, skip: bool = False) -> Dict[str, str]:
    """Shows the guide and asks for a key when none is set. Returns env, with the key added if one was given."""
    if os.environ.get(TEST_NO_KEY_ENV):
        env = {k: v for k, v in env.items() if k != KEY_NAME}
    if skip or not interactive():
        return env
    marker = tool_dir / "output" / ".welcome_shown"
    first_time = not marker.exists()
    has_key = bool(env.get(KEY_NAME, "").strip())
    if first_time or not has_key:
        show_guide(tool_dir)
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_bytes(b"")
        except OSError:
            pass
    if has_key:
        return env

    target = env_file(tool_dir)
    print("  No Claude API key is set up yet.")
    print(_wrap("Claude does the reading and writing in this tool. Without a key, the demo shows a saved example "
                "and your own data is analysed without Claude."))
    print(f"  Get a key at {CONSOLE_URL} (a few dollars of credit lasts a long time).\n")
    for attempt in range(3):
        try:
            key = getpass.getpass("  Paste your API key (typing is hidden), or press Enter to skip: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return env
        if not key:
            print("  Skipped. " + ("Showing the saved example." if demo else "Running without Claude.") + "\n")
            return env
        if not KEY_PATTERN.match(key):
            print("  That does not look like a Claude API key (they start with sk-ant-). Try again.")
            continue
        status = verify_key(key)
        if status == "bad":
            print("  Anthropic did not accept that key. Check it was copied in full, then try again.")
            continue
        save_key(target, key)
        note = "" if status == "ok" else " (it will be checked on the first Claude call)"
        print(f"  Saved to {target.name} in {'the main folder' if target.parent != tool_dir else 'this folder'}, "
              f"readable only by you{note}.\n")
        out = dict(env)
        out[KEY_NAME] = key
        return out
    print("  Continuing without Claude. You can add the key later; see HOW_TO_USE.md.\n")
    return env
