"""Paths, settings and prices for Ask the PMO."""
from __future__ import annotations

import os
from configparser import ConfigParser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "Ask the PMO"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
OUTPUT_ENV = "PMO_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEFAULT_PORT = 8773
DEMO_TODAY = "2026-11-10"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    port: int = DEFAULT_PORT
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    max_rows: int = 500
    jira_site: str = ""
    jira_email: str = ""
    jira_projects: List[str] = field(default_factory=list)
    path: Optional[Path] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings(path=path)
    if not path or not Path(path).is_file():
        return s
    cp = ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip() if cp.has_section(section) else default

    for attr, sec, key, cast in (("port", "server", "port", int), ("max_cost_usd", "ai", "max_cost_usd", float), ("max_rows", "query", "max_rows", int)):
        try:
            v = get(sec, key)
            if v:
                setattr(s, attr, cast(v))
        except ValueError:
            pass
    s.model = get("ai", "model", s.model) or s.model
    s.jira_site = get("jira", "site")
    s.jira_email = get("jira", "email")
    s.jira_projects = [p.strip().upper() for p in get("jira", "projects").split(",") if p.strip()]
    return s


def update_ini(path: Path, section: str, values: Dict[str, str]) -> None:
    cp = ConfigParser(interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    if not cp.has_section(section):
        cp.add_section(section)
    for k, v in values.items():
        cp.set(section, k, v)
    with open(path, "w", encoding="utf-8") as f:
        cp.write(f)
