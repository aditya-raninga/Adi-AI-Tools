"""Settings (settings.ini) and folders. Secrets never live here: they go to the .env file (readable only by you)."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
FIXTURES = DEMO_DIR / "fixtures"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "SCHEDULE_AI_OUTPUT_DIR"  # evals only: write output somewhere temporary
DATA_ENV = "SCHEDULE_AI_DATA_DIR"  # evals only: keep imported plans somewhere temporary
DEMO_TODAY = date(2026, 11, 10)

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    port: int = 8708
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    simulations: int = 2000
    target_odds: float = 0.85
    holidays: List[date] = field(default_factory=list)
    jira_site: str = ""
    jira_email: str = ""
    jira_project: str = ""
    path: Optional[Path] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def data_dir() -> Path:
    override = os.environ.get(DATA_ENV, "").strip()
    return Path(override) if override else MY_DATA


def _float(v: str, d: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    s = Settings(path=path)

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip()

    s.port = int(_float(get("server", "port", "8708"), 8708))
    s.model = get("ai", "model", s.model) or s.model
    s.max_cost_usd = _float(get("ai", "max_cost_usd", "1.00"), 1.0)
    s.simulations = max(200, min(20000, int(_float(get("forecast", "simulations", "2000"), 2000))))
    s.target_odds = max(0.5, min(0.99, _float(get("forecast", "target_odds", "0.85"), 0.85)))
    for raw in get("calendar", "holidays").replace(";", ",").split(","):
        raw = raw.strip()
        if raw:
            try:
                s.holidays.append(date.fromisoformat(raw))
            except ValueError:
                pass
    s.jira_site = get("connector:jira", "site").replace("https://", "").strip("/")
    s.jira_email = get("connector:jira", "email")
    s.jira_project = get("connector:jira", "project")
    return s
