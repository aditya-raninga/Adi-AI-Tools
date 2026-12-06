"""Paths, settings (settings.ini) and constants. Secrets never live here: they go to the .env file (mode 600)."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "Velocity"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "VELOCITY_OUTPUT_DIR"  # evals only: write output somewhere temporary
DATA_ENV = "VELOCITY_DATA_DIR"      # evals only: keep the workspace file somewhere temporary
DEMO_NOW = datetime(2026, 11, 11, 9, 0, tzinfo=timezone.utc)
DEFAULT_MODEL = "claude-sonnet-5-5"
MODEL_PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.80, 4.00)}

STATUSES = ["triage", "backlog", "todo", "in_progress", "in_review", "done", "canceled"]
STATUS_LABEL = {"triage": "Triage", "backlog": "Backlog", "todo": "Todo", "in_progress": "In Progress", "in_review": "In Review",
                "done": "Done", "canceled": "Canceled"}
OPEN_STATUSES = ["triage", "backlog", "todo", "in_progress", "in_review"]
PRIORITIES = {0: "No priority", 1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}
TYPES = ["feature", "bug", "chore", "improvement"]
RELATIONS = ["blocks", "duplicates", "relates"]


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))


def data_dir() -> Path:
    return Path(os.environ.get(DATA_ENV) or (TOOL_DIR / "my_data"))


@dataclass
class Settings:
    user_name: str = "You"
    workspace: str = "My workspace"
    key_prefix: str = "VEL"
    port: int = 8765
    model: str = DEFAULT_MODEL
    jira_site: str = ""
    jira_email: str = ""
    jira_jql: str = ""


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, key, default: (cp.get(sec, key, fallback=default) or default).strip()  # noqa: E731
    s.user_name = g("you", "name", s.user_name)
    s.workspace = g("workspace", "name", s.workspace)
    s.key_prefix = "".join(ch for ch in g("workspace", "issue_prefix", s.key_prefix).upper() if ch.isalnum())[:6] or "VEL"
    try:
        s.port = int(g("server", "port", str(s.port)))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model)
    s.jira_site = g("jira", "site", "")
    s.jira_email = g("jira", "email", "")
    s.jira_jql = g("jira", "jql", "")
    return s


def update_ini(path: Path, section: str, values: dict) -> None:
    """Sets keys in one section of settings.ini, keeping every other line and comment."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    out, i, found = [], 0, False
    header = f"[{section}]"
    while i < len(lines):
        out.append(lines[i])
        if lines[i].strip().lower() == header.lower():
            found = True
            done = set()
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("["):
                key = lines[i].split("=", 1)[0].strip()
                if "=" in lines[i] and key in values:
                    out.append(f"{key} = {values[key]}")
                    done.add(key)
                else:
                    out.append(lines[i])
                i += 1
            for k, v in values.items():
                if k not in done:
                    out.append(f"{k} = {v}")
            continue
        i += 1
    if not found:
        out += ["", header] + [f"{k} = {v}" for k, v in values.items()]
    path.write_bytes(("\n".join(out) + "\n").encode("utf-8"))
