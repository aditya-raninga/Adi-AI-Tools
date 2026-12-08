"""Paths, settings (settings.ini) and constants. Secrets never live here: they go to the .env file (mode 600)."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

APP_NAME = "Team Planner"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "PLANNER_OUTPUT_DIR"  # evals only
DATA_ENV = "PLANNER_DATA_DIR"      # evals only
DEMO_NOW = datetime(2026, 11, 16, 9, 0)  # a Monday morning, in the workspace's own time zone
DEFAULT_MODEL = "claude-sonnet-5-5"
MODEL_PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.80, 4.00)}
PRIORITIES = {1: "ASAP", 2: "High", 3: "Medium", 4: "Low"}


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))


def data_dir() -> Path:
    return Path(os.environ.get(DATA_ENV) or (TOOL_DIR / "my_data"))


@dataclass
class Settings:
    user_name: str = "You"
    workspace: str = "My team"
    timezone: str = ""
    port: int = 8765
    model: str = DEFAULT_MODEL
    google_credentials: str = "google_credentials.json"


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, key, default: (cp.get(sec, key, fallback=default) or default).strip()  # noqa: E731
    s.user_name = g("you", "name", s.user_name)
    s.workspace = g("workspace", "name", s.workspace)
    s.timezone = g("workspace", "timezone", "")
    try:
        s.port = int(g("server", "port", str(s.port)))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model)
    s.google_credentials = g("google", "credentials_file", s.google_credentials)
    return s
