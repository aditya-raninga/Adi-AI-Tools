"""Paths, settings (settings.ini) and the demo clock. Secrets never live here: they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
OUTPUT_ENV = "ACCOUNT_HEALTH_OUTPUT_DIR"  # evals only: write output somewhere temporary
KEY = "ANTHROPIC_API_KEY"
TOOL_NAME = "Account Health"

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# How much each part of the health score counts. Parts that cannot be measured are left out, not guessed.
DEFAULT_WEIGHTS: Dict[str, float] = {
    "engagement": 0.22,
    "sentiment": 0.26,
    "support": 0.14,
    "financial": 0.14,
    "relationship": 0.24,
}

DEFAULT_THRESHOLDS: Dict[str, float] = {
    "healthy_at": 70,        # score at or above this is Healthy
    "risk_below": 50,        # score below this is At risk (in between is Watch)
    "drop_alert": 10,        # alert when the score falls this many points below the account's own baseline
    "renewal_window_days": 90,
    "exec_dark_days": 30,
    "single_thread_share": 0.7,
    "overdue_days": 30,
}


@dataclass
class Settings:
    user_name: str = ""
    team_domains: list = field(default_factory=list)
    port: int = 8766
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    weights: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    thresholds: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    data_folder: Path = MY_DATA
    slack_enabled: bool = False
    now: Optional[datetime] = None


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not Path(path).is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    s.user_name = cp.get("you", "name", fallback="").strip()
    s.team_domains = [d.strip().lower() for d in cp.get("you", "email_domains", fallback="").split(",") if d.strip()]
    s.port = cp.getint("app", "port", fallback=s.port)
    s.model = cp.get("claude", "model", fallback=s.model).strip() or s.model
    s.max_cost_usd = cp.getfloat("claude", "max_cost_usd", fallback=s.max_cost_usd)
    folder = cp.get("data", "folder", fallback="").strip()
    if folder:
        p = Path(folder).expanduser()
        s.data_folder = p if p.is_absolute() else TOOL_DIR / p
    s.slack_enabled = cp.getboolean("slack", "enabled", fallback=False)
    for k in list(s.weights):
        s.weights[k] = cp.getfloat("weights", k, fallback=s.weights[k])
    for k in list(s.thresholds):
        s.thresholds[k] = cp.getfloat("thresholds", k, fallback=s.thresholds[k])
    return s


def demo_settings() -> Settings:
    s = Settings(user_name="Aditya", team_domains=["brightwork-demo.example"], now=DEMO_NOW)
    s.data_folder = DEMO_DIR
    return s


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))
