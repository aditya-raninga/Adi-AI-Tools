"""Paths, settings and prices for Process X-Ray."""
from __future__ import annotations

import os
from configparser import ConfigParser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "Process X-Ray"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
DEMO_FIXTURE = DEMO_DIR / "jira_changelog.json"
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
OUTPUT_ENV = "XRAY_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEFAULT_PORT = 8771

# The intended ("happy path") flow for the demo. Your own is set in settings.ini, [process] intended_flow.
DEFAULT_FLOW = ["Backlog", "Ready", "In Progress", "Code Review", "QA", "Client Review", "Done"]
DEFAULT_OPTIONAL = ["Ready"]
DEFAULT_SIDE = ["Blocked"]
DEMO_PROJECTS = {
    "KES": "Kestrel Logistics", "MAR": "Marigold Home Goods", "TAL": "Tallis & Reed LLP", "BLU": "Bluefin Analytics",
    "COP": "Copperline Fitness", "HPD": "Harbor & Pine Dental Group", "JUN": "Juniper Lane Realty", "OST": "Ostrander Capital",
}

# Prices per million tokens (input, output), used only for the cost estimate.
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
    flow: List[str] = field(default_factory=lambda: list(DEFAULT_FLOW))
    optional: List[str] = field(default_factory=lambda: list(DEFAULT_OPTIONAL))
    side: List[str] = field(default_factory=lambda: list(DEFAULT_SIDE))
    jira_site: str = ""
    jira_email: str = ""
    jira_projects: List[str] = field(default_factory=list)
    jira_days: int = 120
    project_names: Dict[str, str] = field(default_factory=dict)
    path: Optional[Path] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def _list(value: str, sep: str = ",") -> List[str]:
    return [x.strip() for x in (value or "").split(sep) if x.strip()]


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings(path=path)
    if not path or not Path(path).is_file():
        return s
    cp = ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip() if cp.has_section(section) else default

    try:
        s.port = int(get("server", "port", str(DEFAULT_PORT)))
    except ValueError:
        pass
    s.model = get("ai", "model", s.model) or s.model
    try:
        s.max_cost_usd = float(get("ai", "max_cost_usd", "1.0"))
    except ValueError:
        pass
    flow = _list(get("process", "intended_flow"), ">")
    if flow:
        s.flow = flow
        s.optional = _list(get("process", "optional_steps"))
        s.side = _list(get("process", "side_states"))
    s.jira_site = get("jira", "site")
    s.jira_email = get("jira", "email")
    s.jira_projects = [p.upper() for p in _list(get("jira", "projects"))]
    try:
        s.jira_days = int(get("jira", "days", "120"))
    except ValueError:
        pass
    if cp.has_section("project names"):
        s.project_names = {k.upper(): v.strip() for k, v in cp.items("project names")}
    return s


def update_ini(path: Path, section: str, values: Dict[str, str]) -> None:
    """Writes non-secret values into settings.ini, keeping everything else."""
    cp = ConfigParser(interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    if not cp.has_section(section):
        cp.add_section(section)
    for k, v in values.items():
        cp.set(section, k, v)
    with open(path, "w", encoding="utf-8") as f:
        cp.write(f)
