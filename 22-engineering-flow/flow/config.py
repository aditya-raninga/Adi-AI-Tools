"""Paths, settings and prices for Engineering Flow."""
from __future__ import annotations

import os
from configparser import ConfigParser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "Engineering Flow"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
SAVED_CLAUDE = DEMO_DIR / "saved_claude.json"
DEMO_GITHUB = DEMO_DIR / "github.json"
DEMO_JIRA = DEMO_DIR / "jira.json"
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
OUTPUT_ENV = "FLOW_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEFAULT_PORT = 8772

DEMO_TEAMS = {  # repo or Jira project -> team
    "kestrel-portal": "Squad Atlas", "tallis-portal": "Squad Atlas", "marigold-shop": "Squad Beacon",
    "copperline-app": "Squad Beacon", "bluefin-dash": "Squad Cobalt", "platform-shared": "Squad Cobalt",
    "KES": "Squad Atlas", "TAL": "Squad Atlas", "MAR": "Squad Beacon", "COP": "Squad Beacon", "BLU": "Squad Cobalt", "PLT": "Squad Cobalt",
}
ACTIVE_STATUSES = ["In Progress", "In Review", "QA"]
WAIT_STATUSES = ["Ready", "Waiting for Review", "Ready for QA", "Ready to Deploy", "Blocked"]
DONE_STATUSES = ["Done", "Closed", "Released"]
CATEGORIES = ["Feature", "Bug", "Tech debt", "KTLO"]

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
    teams: Dict[str, str] = field(default_factory=dict)
    active: List[str] = field(default_factory=lambda: list(ACTIVE_STATUSES))
    wait: List[str] = field(default_factory=lambda: list(WAIT_STATUSES))
    wip_limit: int = 3
    github_owner: str = ""
    github_repos: List[str] = field(default_factory=list)
    github_env: str = "production"
    jira_site: str = ""
    jira_email: str = ""
    jira_projects: List[str] = field(default_factory=list)
    days: int = 90
    path: Optional[Path] = None


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def _list(value: str) -> List[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def load_settings(path: Optional[Path]) -> Settings:
    s = Settings(path=path)
    if not path or not Path(path).is_file():
        return s
    cp = ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip() if cp.has_section(section) else default

    for attr, sec, key, cast in (("port", "server", "port", int), ("max_cost_usd", "ai", "max_cost_usd", float),
                                 ("wip_limit", "flow", "wip_limit", int), ("days", "flow", "days", int)):
        try:
            v = get(sec, key)
            if v:
                setattr(s, attr, cast(v))
        except ValueError:
            pass
    s.model = get("ai", "model", s.model) or s.model
    s.active = _list(get("flow", "active_statuses")) or s.active
    s.wait = _list(get("flow", "wait_statuses")) or s.wait
    s.github_owner = get("github", "owner")
    s.github_repos = _list(get("github", "repos"))
    s.github_env = get("github", "environment", "production") or "production"
    s.jira_site = get("jira", "site")
    s.jira_email = get("jira", "email")
    s.jira_projects = [p.upper() for p in _list(get("jira", "projects"))]
    if cp.has_section("teams"):
        s.teams = {k: v.strip() for k, v in cp.items("teams")}
        s.teams.update({k.upper(): v.strip() for k, v in cp.items("teams")})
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
