"""Settings (settings.ini) and folders. Secrets never live here."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
FIXTURES = DEMO_DIR / "fixtures"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "PORTFOLIO_COMMAND_OUTPUT_DIR"  # evals only
DATA_ENV = "PORTFOLIO_COMMAND_DATA_DIR"  # evals only
DEMO_TODAY = date(2026, 11, 10)

MODEL_PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.10, 0.50)}

# Hand-set starting points, not fitted to data. The app shows which decisions flip if any one moves by 20%.
KNOBS: Dict[str, float] = {
    "kill_below_ratio": 1.0,  # risk-adjusted value left / budget left below this: kill
    "weak_ratio": 1.5,  # with no current goal: kill below this, otherwise pause
    "kill_below_odds": 0.30,  # with a weak ratio and odds below this: kill
    "fix_below_odds": 0.60,  # worth doing but odds below this: fix
    "odds_on_track": 0.80, "odds_at_risk": 0.55, "odds_off_track": 0.35, "odds_on_hold": 0.50, "odds_not_started": 0.70,
    "behind_penalty": 0.10,  # % complete trails % of time used by 20 points or more
    "note_penalty": 0.05,  # per warning sign in the sponsor's note, capped at 3
    "urgent_factor": 1.5,  # cost of delay multiplier for urgent work
    "intangible_factor": 0.5,
}


@dataclass
class Settings:
    port: int = 8724
    model: str = "claude-sonnet-5-5"
    capacity_fte: Optional[float] = None  # people available for project work (overrides the data file)
    symbol: str = "$"
    knobs: Dict[str, float] = field(default_factory=lambda: dict(KNOBS))
    path: Optional[Path] = None


def output_dir() -> Path:
    v = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(v) if v else TOOL_DIR / "output"


def data_dir() -> Path:
    v = os.environ.get(DATA_ENV, "").strip()
    return Path(v) if v else MY_DATA


def _f(v, d):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings(path=path)
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path and path.is_file():
        cp.read(path, encoding="utf-8")
    s.port = int(_f(cp.get("server", "port", fallback="8724"), 8724))
    s.model = cp.get("ai", "model", fallback=s.model).strip() or s.model
    s.symbol = cp.get("portfolio", "currency_symbol", fallback="$").strip() or "$"
    cap = _f(cp.get("portfolio", "capacity_fte", fallback=""), None)
    s.capacity_fte = cap if cap and cap > 0 else None
    for k in KNOBS:
        v = _f(cp.get("rules", k, fallback=""), None)
        if v is not None and v >= 0:
            s.knobs[k] = v
    return s
