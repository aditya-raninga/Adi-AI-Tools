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
OUTPUT_ENV = "CAPACITY_GUARDIAN_OUTPUT_DIR"  # evals only
DATA_ENV = "CAPACITY_GUARDIAN_DATA_DIR"  # evals only
DEMO_TODAY = date(2026, 11, 10)

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    port: int = 8711
    model: str = "claude-sonnet-5-5"
    weeks: int = 12
    threshold: float = 100.0  # a person-week above this % of capacity is overloaded
    bench_below: float = 50.0  # below this % is under-used
    min_move_hours: float = 4.0  # smaller moves are not worth a conversation
    holidays: List[date] = field(default_factory=list)
    float_contact: str = ""
    path: Optional[Path] = None


def output_dir() -> Path:
    v = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(v) if v else TOOL_DIR / "output"


def data_dir() -> Path:
    v = os.environ.get(DATA_ENV, "").strip()
    return Path(v) if v else MY_DATA


def _f(v: str, d: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings(path=path)
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path and path.is_file():
        cp.read(path, encoding="utf-8")

    def get(sec: str, key: str, default: str = "") -> str:
        return cp.get(sec, key, fallback=default).strip()

    s.port = int(_f(get("server", "port", "8711"), 8711))
    s.model = get("ai", "model", s.model) or s.model
    s.weeks = int(max(4, min(26, _f(get("schedule", "weeks_ahead", "12"), 12))))
    s.threshold = max(60.0, min(150.0, _f(get("schedule", "overload_above_percent", "100"), 100)))
    s.bench_below = max(0.0, min(90.0, _f(get("schedule", "bench_below_percent", "50"), 50)))
    s.min_move_hours = max(1.0, min(20.0, _f(get("schedule", "smallest_move_hours", "4"), 4)))
    for raw in get("calendar", "holidays").replace(";", ",").split(","):
        try:
            if raw.strip():
                s.holidays.append(date.fromisoformat(raw.strip()))
        except ValueError:
            pass
    s.float_contact = get("connector:float", "contact_email")
    return s
