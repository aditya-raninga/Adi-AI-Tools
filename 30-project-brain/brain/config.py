"""Paths, settings (settings.ini) and the demo set-up. Secrets never live here; they go to the .env file."""
from __future__ import annotations

import configparser
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .models import Client, split_list

APP_NAME = "Project Brain"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
FIXTURES = DEMO_DIR / "fixtures"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "PROJECT_BRAIN_OUTPUT_DIR"  # evals only
DEMO_NOW = datetime(2026, 11, 11, 9, 0, tzinfo=timezone.utc)

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Project:
    id: str
    name: str
    client: Client
    notes_folder: Path
    go_live: str = ""
    summary: str = ""


@dataclass
class Settings:
    user_name: str = ""
    team_domains: List[str] = field(default_factory=list)
    me: str = ""
    port: int = 8772
    model: str = "claude-sonnet-5-5"
    history_days: int = 120
    projects: List[Project] = field(default_factory=list)
    connectors: Dict[str, Dict[str, str]] = field(default_factory=dict)
    demo: bool = False
    now: Optional[datetime] = None

    def enabled(self, cid: str) -> bool:
        return (self.connectors.get(cid) or {}).get("enabled", "").lower() in ("yes", "true", "1", "on")


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def demo_settings() -> Settings:
    kes = Client("Kestrel Logistics", ["kestrel-logistics.example"], ["kestrel-delivery"], ["KES"], [], 18000, "Aditya")
    mar = Client("Marigold Home Goods", ["marigoldhome.example"], ["marigold-replatform"], ["MAR"], [], 12000, "Priya Shah")
    s = Settings(user_name="Aditya", team_domains=["brightwork.example"], me="aditya@brightwork.example", demo=True, now=DEMO_NOW)
    s.projects = [
        Project("kestrel-carrier-integration", "Carrier Integration", kes, FIXTURES / "notes" / "kestrel", "2026-11-27",
                "Connect four parcel carriers to Kestrel's shipment tracking platform."),
        Project("marigold-store-replatform", "Store Replatform", mar, FIXTURES / "notes" / "marigold", "2027-01-20",
                "Move Marigold's online store to a new commerce platform."),
    ]
    s.connectors = {"slack": {"enabled": "yes"}, "jira": {"enabled": "yes"}, "gmail": {"enabled": "yes"}}
    return s


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.optionxform = str
    if path.is_file():
        cp.read(path, encoding="utf-8")
    s = Settings()

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip()

    s.user_name = get("you", "name")
    s.me = get("you", "email").lower()
    s.team_domains = [d.lower().lstrip("@") for d in split_list(get("you", "email_domains"))]
    if "@" in s.me and s.me.split("@")[1] not in s.team_domains:
        s.team_domains.append(s.me.split("@")[1])
    try:
        s.port = int(get("server", "port", "8772"))
        s.history_days = int(get("sources", "history_days", "120"))
    except ValueError:
        pass
    s.model = get("ai", "model", s.model) or s.model
    for section in cp.sections():
        m = re.match(r"\s*project\s*:\s*(.+)$", section, flags=re.I)
        if m:
            sec = cp[section]
            name = m.group(1).strip()
            client = Client(sec.get("client", name).strip(),
                            [d.lower().lstrip("@") for d in split_list(sec.get("email_domains", ""))],
                            [c.lstrip("#") for c in split_list(sec.get("slack_channels", ""))],
                            [p.upper() for p in split_list(sec.get("jira_projects", ""))], [])
            folder = Path(sec.get("notes_folder", f"my_data/notes/{slug(name)}").strip()).expanduser()
            s.projects.append(Project(slug(name), name, client, folder if folder.is_absolute() else TOOL_DIR / folder,
                                      sec.get("go_live", "").strip(), sec.get("summary", "").strip()))
            continue
        m = re.match(r"\s*connector\s*:\s*([a-z0-9_]+)$", section, flags=re.I)
        if m:
            s.connectors[m.group(1).lower()] = {k: v.strip() for k, v in cp[section].items()}
    return s
