"""Paths, the demo clock, model prices and settings.ini. Secrets never live here."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "DESK_OUTPUT_DIR"  # evals only
DEMO_NOW = datetime(2026, 11, 10, 14, 30, tzinfo=timezone.utc)
APP_NAME = "Client Desk"
TOKEN_HEADER = "X-Session-Token"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    user_name: str = ""
    team_domains: List[str] = field(default_factory=list)
    port: int = 8765
    model: str = "claude-sonnet-5-5"
    gmail: bool = False
    gmail_days: int = 14
    gmail_credentials: str = "google_credentials.json"
    now: Optional[datetime] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def demo_settings() -> Settings:
    return Settings(user_name="Sam", team_domains=["brightwork.example"], now=DEMO_NOW)


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    g = lambda s, k, d="": cp.get(s, k, fallback=d).strip()  # noqa: E731
    s = Settings(user_name=g("you", "name"))
    s.team_domains = [d.strip().lower().lstrip("@") for d in g("you", "email_domains").split(",") if d.strip()]
    try:
        s.port = int(g("server", "port", "8765"))
        s.gmail_days = max(1, min(90, int(g("gmail", "days", "14"))))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    s.gmail = g("gmail", "enabled", "no").lower() in ("yes", "true", "1", "on")
    s.gmail_credentials = g("gmail", "credentials_file", s.gmail_credentials) or s.gmail_credentials
    return s
