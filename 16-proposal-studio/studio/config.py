"""Paths, settings (settings.ini) and the demo clock. Secrets never live here: they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
DEMO_NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
OUTPUT_ENV = "PROPOSAL_STUDIO_OUTPUT_DIR"  # evals only: write output somewhere temporary
KEY = "ANTHROPIC_API_KEY"
OPTION_NAMES = {1: "Essentials", 2: "Plus", 3: "Complete"}
OPTION_TAGS = {1: "Good", 2: "Better", 3: "Best"}

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    agency: str = "Your agency"
    user_name: str = ""
    port: int = 8769
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 0.50
    symbol: str = "$"
    management_pct: float = 12.0
    contingency_pct: Optional[float] = None  # None = from past projects' median overrun
    default_contingency_pct: float = 15.0
    round_to: float = 500.0
    start_after_days: int = 10
    closed: List[Tuple[date, date]] = field(default_factory=list)  # studio closures (start, end)
    data_folder: Path = MY_DATA
    now: Optional[datetime] = None


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not Path(path).is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    s.agency = cp.get("you", "agency", fallback=s.agency).strip() or s.agency
    s.user_name = cp.get("you", "name", fallback="").strip()
    s.port = cp.getint("app", "port", fallback=s.port)
    s.model = cp.get("claude", "model", fallback=s.model).strip() or s.model
    s.max_cost_usd = cp.getfloat("claude", "max_cost_usd", fallback=s.max_cost_usd)
    s.symbol = cp.get("pricing", "currency_symbol", fallback=s.symbol).strip() or "$"
    s.management_pct = cp.getfloat("pricing", "management_pct", fallback=s.management_pct)
    c = cp.get("pricing", "contingency_pct", fallback="").strip()
    s.contingency_pct = float(c) if c else None
    s.round_to = cp.getfloat("pricing", "round_to", fallback=s.round_to)
    s.start_after_days = cp.getint("pricing", "start_after_days", fallback=s.start_after_days)
    for part in cp.get("pricing", "closed", fallback="").split(","):
        if ":" in part:
            a, b = part.strip().split(":")
            s.closed.append((date.fromisoformat(a), date.fromisoformat(b)))
    folder = cp.get("data", "folder", fallback="").strip()
    if folder:
        p = Path(folder).expanduser()
        s.data_folder = p if p.is_absolute() else TOOL_DIR / p
    return s


def demo_settings() -> Settings:
    s = Settings(agency="Brightwork Studio", user_name="Aditya", now=DEMO_NOW, start_after_days=3,
                 closed=[(date(2026, 12, 24), date(2027, 1, 1))])
    s.data_folder = DEMO_DIR
    return s


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))
