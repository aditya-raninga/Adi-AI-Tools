"""Settings for Incident Command: your team, services, where alerts come from and which Slack channels to read.

Secrets never live here. They go to the .env file (readable only by you).
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "Incident Command"
DEFAULT_PORT = 8720
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "INCIDENT_COMMAND_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_NOW = datetime(2026, 11, 11, 10, 5, tzinfo=timezone.utc)
STATIC_PAGES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css"}
SMOKE_PATHS = ("/api/status", "/api/incidents")

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    agency: str = ""
    workspace_file: Path = MY_DATA / "incidents.json"
    alerts_file: Path = MY_DATA / "alerts.csv"
    slack_channels: str = ""  # INCIDENT_ID=CHANNEL_ID pairs, comma-separated, read with the Slack token in .env
    model: str = "claude-sonnet-5-5"
    port: int = DEFAULT_PORT
    demo: bool = False


def demo_settings() -> Settings:
    return Settings(agency="Brightwork Studio", workspace_file=DEMO_DIR / "incidents.json", alerts_file=DEMO_DIR / "fixtures" / "alerts.json", demo=True)


def _p(v: str) -> Path:
    p = Path(v).expanduser()
    return p if p.is_absolute() else TOOL_DIR / p


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.read(path, encoding="utf-8")
    s.agency = cp.get("team", "name", fallback="").strip()
    s.workspace_file = _p(cp.get("data", "workspace_file", fallback="my_data/incidents.json").strip())
    s.alerts_file = _p(cp.get("data", "alerts_file", fallback="my_data/alerts.csv").strip())
    s.slack_channels = cp.get("data", "slack_channels", fallback="").strip()
    s.model = cp.get("analysis", "model", fallback=s.model).strip() or s.model
    try:
        s.port = int(cp.get("app", "port", fallback=str(DEFAULT_PORT)))
    except ValueError:
        pass
    return s


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(env) if env else TOOL_DIR / "output"
