"""Settings (settings.ini), folders and the demo clock. Secrets never live here: the API key is in the .env file."""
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
OUTPUT_ENV = "SENTINEL_LIVE_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_NOW = datetime(2026, 11, 12, 9, 55, tzinfo=timezone.utc)
SIBLING_SENTINEL = TOOL_DIR.parent / "01-sentinel" / "output" / "latest.json"

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

DISCLOSURE_DEFAULT = ("Quick note before we start: I have AI notes on for this call, so I can follow up accurately. "
                      "The app saves a text transcript and notes locally. If enabled, Claude receives call text and account context, "
                      "and browser speech recognition may process audio online. Is everyone OK with that?")


@dataclass
class Settings:
    user_name: str = "You"
    company: str = "Your agency"
    team: List[str] = field(default_factory=list)
    port: int = 8771
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 0.50
    disclosure: str = DISCLOSURE_DEFAULT
    accounts_dir: Path = MY_DATA / "accounts"
    jira_site: str = ""
    jira_email: str = ""
    jira_projects: List[str] = field(default_factory=list)
    demo: bool = False
    now: Optional[datetime] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def _list(value: str) -> List[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings()
    if not path or not Path(path).is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    g = lambda sec, key, default="": cp.get(sec, key, fallback=default).strip()  # noqa: E731
    s.user_name = g("you", "name", s.user_name) or s.user_name
    s.company = g("you", "company", s.company) or s.company
    s.team = _list(g("you", "team"))
    try:
        s.port = int(g("server", "port", str(s.port)) or s.port)
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    try:
        s.max_cost_usd = float(g("ai", "max_cost_usd", str(s.max_cost_usd)) or s.max_cost_usd)
    except ValueError:
        pass
    s.disclosure = g("call", "disclosure_line", s.disclosure) or s.disclosure
    folder = g("data", "accounts_folder")
    if folder:
        p = Path(folder).expanduser()
        s.accounts_dir = p if p.is_absolute() else TOOL_DIR / p
    s.jira_site = g("jira", "site")
    s.jira_email = g("jira", "email")
    s.jira_projects = _list(g("jira", "projects"))
    return s


def demo_settings() -> Settings:
    return Settings(user_name="Aditya", company="Brightwork Studio",
                    team=["Aditya", "Priya Shah", "Tom Ellery", "Sam Okafor", "Lena Fischer"],
                    accounts_dir=DEMO_DIR / "accounts", demo=True, now=DEMO_NOW)
