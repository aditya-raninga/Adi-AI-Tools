"""Paths, settings (settings.ini) and the demo set-up. Secrets never live here; they go to the .env file."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

APP_NAME = "Team Pulse"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "TEAM_PULSE_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_NOW = datetime(2026, 11, 11, 9, 0, tzinfo=timezone.utc)
WEEKS = 8

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Thresholds for the support signals. All of them can be changed in settings.ini under [thresholds].
DEFAULT_THRESHOLDS: Dict[str, float] = {
    "workday_start_hour": 8,      # messages before this local hour count as after-hours
    "workday_end_hour": 19,       # ... and from this hour on
    "after_hours_share": 0.25,    # a week counts as heavy after-hours above this share
    "after_hours_weeks": 3,       # ... for this many of the last 4 weeks
    "overload_index": 60,         # load index at or above this is Overloaded
    "stretched_index": 35,        # ... at or above this is Stretched
    "blocked_days": 4,            # blocked days in the latest week that deserve an unblock conversation
    "days_without_break": 90,     # days since the last day off
    "energy_drop": 1.5,           # drop in self-reported energy vs the 4-week average
    "unrecognised_weeks": 6,      # no recognition for this many weeks while delivering
    "projects_active": 3,         # projects in one week that count as heavy context switching
    "min_group_size": 3,          # team-level check-in averages need at least this many answers
}


@dataclass
class Settings:
    lead_name: str = ""
    team_name: str = "Your team"
    port: int = 8771
    model: str = "claude-sonnet-5-5"
    timezone_offset_hours: float = 0.0
    thresholds: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    jira: Dict[str, str] = field(default_factory=dict)
    slack: Dict[str, str] = field(default_factory=dict)
    data_folder: Path = TOOL_DIR / "my_data"
    demo: bool = False
    now: Optional[datetime] = None

    def t(self, key: str) -> float:
        return float(self.thresholds.get(key, DEFAULT_THRESHOLDS.get(key, 0)))


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def _f(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def demo_settings() -> Settings:
    return Settings(lead_name="Aditya", team_name="Brightwork Studio delivery team", demo=True, now=DEMO_NOW,
                    data_folder=DEMO_DIR, jira={"enabled": "yes"}, slack={"enabled": "yes", "kudos_channel": "kudos"})


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.optionxform = str
    if path.is_file():
        cp.read(path, encoding="utf-8")
    s = Settings()

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip()

    s.lead_name = get("you", "name")
    s.team_name = get("you", "team_name", s.team_name) or s.team_name
    s.port = int(_f(get("server", "port", "8771"), 8771))
    s.model = get("ai", "model", s.model) or s.model
    s.timezone_offset_hours = _f(get("you", "timezone_offset_hours", "0"), 0.0)
    folder = get("data", "folder", "my_data")
    p = Path(folder).expanduser()
    s.data_folder = p if p.is_absolute() else TOOL_DIR / folder
    for key in DEFAULT_THRESHOLDS:
        s.thresholds[key] = max(0.0, _f(get("thresholds", key, str(DEFAULT_THRESHOLDS[key])), DEFAULT_THRESHOLDS[key]))
    s.thresholds["min_group_size"] = max(3.0, s.thresholds["min_group_size"])
    if cp.has_section("jira"):
        s.jira = {k: v.strip() for k, v in cp["jira"].items()}
    if cp.has_section("slack"):
        s.slack = {k: v.strip() for k, v in cp["slack"].items()}
    return s
