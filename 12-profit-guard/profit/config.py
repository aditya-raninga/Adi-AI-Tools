"""Paths, settings (settings.ini) and constants. Secrets never live here: they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "PROFIT_GUARD_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_AS_OF = date(2026, 11, 10)
APP_NAME = "Profit Guard"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Change-order sizes: Claude picks a size, code turns it into hours (never Claude).
SIZE_HOURS = {"XS": 4, "S": 8, "M": 16, "L": 32, "XL": 60}


@dataclass
class Settings:
    agency: str = "Your Agency"
    you: str = "Your Name"
    currency: str = "$"
    margin_floor: float = 0.35
    watch_band: float = 0.05
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    port: int = 8771
    data_dir: Path = MY_DATA
    as_of: str = ""  # blank = today
    harvest_account: str = ""
    clockify_workspace: str = ""
    connectors: Dict[str, bool] = field(default_factory=dict)


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV)
    return Path(env) if env else TOOL_DIR / "output"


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
        s.margin_floor = float(g("margins", "floor_percent", "35")) / 100
        s.watch_band = float(g("margins", "watch_band_points", "5")) / 100
        s.max_cost_usd = float(g("ai", "max_cost_usd", "1.00"))
        s.port = int(g("server", "port", "8771"))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    folder = g("data", "folder", "")
    if folder:
        p = Path(folder).expanduser()
        s.data_dir = p if p.is_absolute() else TOOL_DIR / p
    s.as_of = g("data", "as_of", "")
    s.harvest_account = g("harvest", "account_id", "")
    s.clockify_workspace = g("clockify", "workspace_id", "")
    s.connectors = {"harvest": cp.getboolean("harvest", "enabled", fallback=False) if cp.has_section("harvest") else False,
                    "clockify": cp.getboolean("clockify", "enabled", fallback=False) if cp.has_section("clockify") else False}
    return s


def demo_settings() -> Settings:
    return Settings(agency="Brightwork Studio", you="Aditya", data_dir=DEMO_DIR, as_of=DEMO_AS_OF.isoformat())
