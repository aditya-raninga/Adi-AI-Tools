"""Paths, settings (settings.ini) and constants. Secrets never live here: they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "AUTO_TIME_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_TODAY = date(2026, 11, 10)
APP_NAME = "Auto Time"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Drafting rules (code, not AI)
SESSION_GAP_MIN = 90      # signals further apart than this start a new work session
LEAD_IN_MIN = 30          # time credited before the first signal of a session
MIN_SESSION_MIN = 30      # shortest session credited
ROUND_TO_MIN = 15


@dataclass
class Settings:
    agency: str = "Your Agency"
    you: str = "Your Name"
    currency: str = "$"
    payment_days: int = 30
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    port: int = 8772
    data_dir: Path = MY_DATA
    today: str = ""
    utc_offset_hours: float = 0.0
    github_repos: List[str] = field(default_factory=list)
    jira_site: str = ""
    jira_email: str = ""
    jira_projects: List[str] = field(default_factory=list)
    calendars: List[str] = field(default_factory=list)  # "email = ICS env var name" pairs


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV)
    return Path(env) if env else TOOL_DIR / "output"


def _list(v: str) -> List[str]:
    return [x.strip() for x in (v or "").replace(";", ",").split(",") if x.strip()]


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, k, d="": cp.get(sec, k, fallback=d).strip()
    s.agency = g("agency", "name", s.agency) or s.agency
    s.you = g("agency", "you", s.you) or s.you
    s.currency = g("agency", "currency_symbol", s.currency) or s.currency
    try:
        s.payment_days = int(g("agency", "payment_days", "30"))
        s.max_cost_usd = float(g("ai", "max_cost_usd", "1.00"))
        s.port = int(g("server", "port", "8772"))
        s.utc_offset_hours = float(g("data", "utc_offset_hours", "0") or 0)
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    folder = g("data", "folder", "")
    if folder:
        p = Path(folder).expanduser()
        s.data_dir = p if p.is_absolute() else TOOL_DIR / p
    s.today = g("data", "today", "")
    s.github_repos = _list(g("github", "repos", ""))
    s.jira_site = g("jira", "site", "")
    s.jira_email = g("jira", "email", "")
    s.jira_projects = _list(g("jira", "projects", ""))
    if cp.has_section("calendars"):
        s.calendars = [f"{k} = {v}" for k, v in cp.items("calendars")]
    return s


def demo_settings() -> Settings:
    return Settings(agency="Brightwork Studio", you="Aditya", data_dir=DEMO_DIR, today=DEMO_TODAY.isoformat())
