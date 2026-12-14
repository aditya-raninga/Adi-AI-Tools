"""Paths, settings (settings.ini) and the demo clock. Secrets never live here: they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
OUTPUT_ENV = "FORECAST_TRUTH_OUTPUT_DIR"  # evals only: write output somewhere temporary
KEY = "ANTHROPIC_API_KEY"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Used only when there is not enough won/lost history to learn a stage's real win rate.
DEFAULT_STAGE_RATES = {"discovery": 0.10, "qualified": 0.18, "proposal": 0.32, "negotiation": 0.55, "contract sent": 0.75}


@dataclass
class Settings:
    user_name: str = ""
    port: int = 8767
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    target: float = 0.0  # the period's revenue target (quota), optional
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    stall_days: int = 14
    data_folder: Path = MY_DATA
    crm: str = ""  # "", "hubspot" or "salesforce"
    now: Optional[datetime] = None
    simulations: int = 4000


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not Path(path).is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    s.user_name = cp.get("you", "name", fallback="").strip()
    s.port = cp.getint("app", "port", fallback=s.port)
    s.model = cp.get("claude", "model", fallback=s.model).strip() or s.model
    s.max_cost_usd = cp.getfloat("claude", "max_cost_usd", fallback=s.max_cost_usd)
    s.target = cp.getfloat("forecast", "target", fallback=0.0)
    for k in ("period_start", "period_end"):
        v = cp.get("forecast", k, fallback="").strip()
        if v:
            setattr(s, k, date.fromisoformat(v))
    s.stall_days = cp.getint("forecast", "stall_days", fallback=s.stall_days)
    folder = cp.get("data", "folder", fallback="").strip()
    if folder:
        p = Path(folder).expanduser()
        s.data_folder = p if p.is_absolute() else TOOL_DIR / p
    s.crm = cp.get("crm", "source", fallback="").strip().lower()
    return s


def demo_settings() -> Settings:
    s = Settings(user_name="Aditya", now=DEMO_NOW, target=640000.0, crm="hubspot")
    s.data_folder = DEMO_DIR
    return s


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))
