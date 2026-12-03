"""Settings (settings.ini), folders and the demo clock. Secrets never live here."""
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
OUTPUT_ENV = "MINUTES_OUTPUT_DIR"  # evals only
DEMO_NOW = datetime(2026, 11, 12, 16, 0, tzinfo=timezone.utc)
SIBLING_LIVE = TOOL_DIR.parent / "02-call-compass" / "output" / "sessions"
MODEL_PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.10, 0.50)}


@dataclass
class Settings:
    user_name: str = "You"
    company: str = "Your agency"
    team: List[str] = field(default_factory=list)
    port: int = 8772
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    data_dir: Path = MY_DATA
    calendar_url: str = ""
    jira_project: str = "PROJ"
    demo: bool = False
    now: Optional[datetime] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings()
    if not path or not Path(path).is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, key, d="": cp.get(sec, key, fallback=d).strip()  # noqa: E731
    s.user_name = g("you", "name") or s.user_name
    s.company = g("you", "company") or s.company
    s.team = [x.strip() for x in g("you", "team").split(",") if x.strip()]
    try:
        s.port = int(g("server", "port", str(s.port)))
    except ValueError:
        pass
    s.model = g("ai", "model") or s.model
    try:
        s.max_cost_usd = float(g("ai", "max_cost_usd", str(s.max_cost_usd)))
    except ValueError:
        pass
    s.calendar_url = g("calendar", "ics_url")
    s.jira_project = g("jira", "project_key") or s.jira_project
    return s


def demo_settings() -> Settings:
    return Settings(user_name="Aditya", company="Brightwork Studio",
                    team=["Aditya", "Priya Shah", "Tom Ellery", "Sam Okafor", "Lena Fischer"], data_dir=DEMO_DIR, jira_project="KES",
                    demo=True, now=DEMO_NOW)
