"""Paths, the demo clock, model prices and settings.ini (who you are, which mailbox, which model).

Secrets never live here: the Claude key is read only from the .env file in the main folder.
"""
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
OUTPUT_ENV = "INBOXZERO_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
APP_NAME = "Inbox Zero"
TOKEN_HEADER = "X-Session-Token"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    user_name: str = ""
    user_email: str = ""
    team_domains: List[str] = field(default_factory=list)
    port: int = 8765
    model: str = "claude-sonnet-5-5"
    gmail: bool = False
    gmail_days: int = 14
    gmail_credentials: str = "google_credentials.json"
    follow_up_days: int = 3
    demo: bool = False
    now: Optional[datetime] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def demo_settings() -> Settings:
    return Settings(user_name="Aditya", user_email="aditya@brightwork.example", team_domains=["brightwork.example"],
                    demo=True, now=DEMO_NOW)


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    g = lambda s, k, d="": cp.get(s, k, fallback=d).strip()  # noqa: E731
    s = Settings()
    s.user_name = g("you", "name")
    s.user_email = g("you", "email").lower()
    s.team_domains = [d.strip().lower().lstrip("@") for d in g("you", "email_domains").split(",") if d.strip()]
    if "@" in s.user_email and s.user_email.split("@")[1] not in s.team_domains:
        s.team_domains.append(s.user_email.split("@")[1])
    try:
        s.port = int(g("server", "port", "8765"))
        s.gmail_days = max(1, min(90, int(g("gmail", "days", "14"))))
        s.follow_up_days = max(1, min(30, int(g("inbox", "follow_up_days", "3"))))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    s.gmail = g("gmail", "enabled", "no").lower() in ("yes", "true", "1", "on")
    s.gmail_credentials = g("gmail", "credentials_file", s.gmail_credentials) or s.gmail_credentials
    return s
