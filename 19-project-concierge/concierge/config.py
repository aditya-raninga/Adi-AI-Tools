"""Settings for Project Concierge: your agency's name, where the project data lives, and the model.

Secrets never live here. They go to the .env file (readable only by you).
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "Project Concierge"
DEFAULT_PORT = 8719
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "PROJECT_CONCIERGE_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_NOW = datetime(2026, 11, 11, 10, 0, tzinfo=timezone.utc)
STATIC_PAGES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css",
                "/widget": "widget.html", "/widget.html": "widget.html", "/widget.js": "widget.js", "/widget.css": "widget.css"}
SMOKE_PATHS = ("/api/status", "/api/admin")

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    agency: str = ""
    workspace_file: Path = MY_DATA / "workspace.json"
    jira_project_map: str = ""  # optional: CLIENT_ID=JIRAKEY pairs, comma-separated, for the read-only Jira import
    model: str = "claude-sonnet-5-5"
    port: int = DEFAULT_PORT
    demo: bool = False


def demo_settings() -> Settings:
    return Settings(agency="Brightwork Studio", workspace_file=DEMO_DIR / "workspace.json", demo=True)


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.read(path, encoding="utf-8")
    s.agency = cp.get("agency", "name", fallback="").strip()
    wf = cp.get("data", "workspace_file", fallback="my_data/workspace.json").strip()
    p = Path(wf).expanduser()
    s.workspace_file = p if p.is_absolute() else TOOL_DIR / p
    s.jira_project_map = cp.get("data", "jira_projects", fallback="").strip()
    s.model = cp.get("analysis", "model", fallback=s.model).strip() or s.model
    try:
        s.port = int(cp.get("app", "port", fallback=str(DEFAULT_PORT)))
    except ValueError:
        pass
    return s


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(env) if env else TOOL_DIR / "output"
