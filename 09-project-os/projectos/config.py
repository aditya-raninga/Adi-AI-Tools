"""Paths, settings (settings.ini) and constants. Secrets never live here: they go to the .env file (mode 600)."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "Project OS"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "PROJECTOS_OUTPUT_DIR"  # evals only
DATA_ENV = "PROJECTOS_DATA_DIR"      # evals only
DEMO_NOW = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)
DEFAULT_MODEL = "claude-sonnet-5-5"
MODEL_PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.80, 4.00)}

COLUMN_TYPES = ["status", "person", "date", "number", "text", "dropdown"]
TRIGGERS = ["status_change", "item_created", "date_arrived", "person_assigned"]
ACTIONS = ["set_status", "move_to_group", "assign", "notify", "set_date"]


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))


def data_dir() -> Path:
    return Path(os.environ.get(DATA_ENV) or (TOOL_DIR / "my_data"))


@dataclass
class Settings:
    user_name: str = "You"
    workspace: str = "My workspace"
    port: int = 8765
    model: str = DEFAULT_MODEL
    jira_site: str = ""
    jira_email: str = ""


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, key, default: (cp.get(sec, key, fallback=default) or default).strip()  # noqa: E731
    s.user_name = g("you", "name", s.user_name)
    s.workspace = g("workspace", "name", s.workspace)
    try:
        s.port = int(g("server", "port", str(s.port)))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model)
    s.jira_site = g("jira", "site", "")
    s.jira_email = g("jira", "email", "")
    return s
