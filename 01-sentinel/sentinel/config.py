"""Settings: who you are, your clients, thresholds and ranking weights (settings.ini), plus the demo set-up.

Secrets never live here. They go to the .env file (readable only by you).
"""
from __future__ import annotations

import configparser
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .models import Client, money, parse_day, split_list

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
FIXTURES = DEMO_DIR / "fixtures"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
PLUGIN_DIR = TOOL_DIR / "connectors"
DEMO_NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
DEMO_USER = "Aditya"
OUTPUT_ENV = "SENTINEL_OUTPUT_DIR"  # evals only: write output somewhere temporary

DEFAULT_THRESHOLDS: Dict[str, float] = {
    "unanswered_working_days": 2,
    "history_days": 42,
    "sprint_end_days": 2,
    "sprint_start_days": 2,
    "grooming_unestimated": 8,
    "grooming_untouched_days": 14,
    "grooming_untouched_count": 8,
    "deal_close_window_days": 14,
    "deal_quiet_days": 7,
    "deal_pushes": 2,
    "stuck_stage_days": 21,
    "case_age_days": 7,
    "renewal_window_days": 30,
    "green_at": 70,
    "red_below": 40,
    "top_value": 15000,
    "mid_value": 7000,
}

DEFAULT_WEIGHTS: Dict[str, float] = {
    "value": 1.0,       # how much a client's monthly value raises impact
    "sentiment": 1.0,   # how much a client's health risk raises impact
    "urgency": 1.0,     # how much age and due dates raise urgency
    "effort": 0.5,      # how strongly longer tasks are pushed down (0 = effort ignored)
    "client": 1.3,      # category multipliers
    "delivery": 1.1,
    "sales": 1.0,
    "admin": 0.8,
}

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    user_name: str = ""
    user_email: str = ""
    email_domains: List[str] = field(default_factory=list)
    port: int = 8765
    clients: List[Client] = field(default_factory=list)
    thresholds: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    weights: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    daily_focus: int = 7  # at most this many steps in "Today"; the rest go under "Later this week"
    connectors: Dict[str, Dict[str, str]] = field(default_factory=dict)  # id -> non-secret values (+ "enabled")
    plugins: Dict[str, Dict[str, str]] = field(default_factory=dict)
    inbox: Path = TOOL_DIR / "my_data" / "inbox"
    salesforce_callback_port: int = 8766
    demo: bool = False
    now: Optional[datetime] = None  # fixed clock for the demo
    path: Optional[Path] = None

    def t(self, key: str) -> float:
        return float(self.thresholds.get(key, DEFAULT_THRESHOLDS.get(key, 0)))

    def enabled(self, cid: str) -> bool:
        return (self.connectors.get(cid) or {}).get("enabled", "").lower() in ("yes", "true", "1", "on")


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def demo_clients() -> List[Client]:
    return [
        Client("Kestrel Logistics", ["kestrel-logistics.example"], ["kestrel-shared"], ["KES"], ["001KES0000000001", "HS-KES"],
               18000, "Aditya", date(2026, 12, 1)),
        Client("Marigold Home Goods", ["marigoldhome.example"], ["marigold-shared"], ["MAR"], ["HS-9101"], 12000, "Priya Shah",
               date(2027, 1, 15)),
        Client("Tallis & Reed LLP", ["tallisreed.example"], ["tallis-reed-shared"], ["TAL"], [], 9500, "Aditya"),
        Client("Bluefin Analytics", ["bluefin-analytics.example"], ["bluefin-shared"], ["BLU"], [], 14000, "Tom Ellery"),
        Client("Copperline Fitness", ["copperlinefit.example"], ["copperline-shared"], ["COP"], [], 6500, "Aditya"),
        Client("Harbor & Pine Dental Group", ["harborpine.example"], [], [], ["001HAR0000000002"], 7500, "Priya Shah"),
        Client("Juniper Lane Realty", ["juniperlane.example"], [], [], ["001JUN0000000003"], 5000, "Tom Ellery"),
        Client("Ostrander Capital", ["ostrandercap.example"], [], [], ["HS-9204"], 16000, "Aditya"),
        Client("Pallas Insurance", ["pallasins.example"], [], [], ["001PAL0000000004"], None, "Aditya", prospect=True),
    ]


def demo_settings() -> Settings:
    s = Settings(user_name=DEMO_USER, user_email="aditya@brightwork.example", email_domains=["brightwork.example"],
                 clients=demo_clients(), demo=True, now=DEMO_NOW, inbox=FIXTURES / "inbox")
    for cid in ("slack", "jira", "salesforce", "hubspot", "gmail", "files"):
        s.connectors[cid] = {"enabled": "yes"}
    s.connectors["jira"].update({"site": "brightwork-demo.atlassian.example", "email": "aditya@brightwork.example"})
    s.connectors["files"].update({"folder": "demo_data/fixtures/inbox"})
    return s


def _float(value: str, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.optionxform = str  # keep field names as written
    if path.is_file():
        cp.read(path, encoding="utf-8")
    s = Settings(path=path)

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default).strip()

    s.user_name = get("you", "name")
    s.user_email = get("you", "email").lower()
    s.email_domains = [d.lower().lstrip("@") for d in split_list(get("you", "email_domains"))]
    if s.user_email and "@" in s.user_email and s.user_email.split("@")[1] not in s.email_domains:
        s.email_domains.append(s.user_email.split("@")[1])
    s.port = int(_float(get("server", "port", "8765"), 8765))
    s.salesforce_callback_port = int(_float(get("server", "salesforce_callback_port", "8766"), 8766))
    s.model = get("ai", "model", s.model) or s.model
    s.max_cost_usd = _float(get("ai", "max_cost_usd", "1.00"), 1.0)
    s.daily_focus = max(3, min(15, int(_float(get("briefing", "daily_focus", "7"), 7))))
    inbox = get("connector:files", "folder", "my_data/inbox")
    s.inbox = Path(inbox).expanduser() if Path(inbox).expanduser().is_absolute() else TOOL_DIR / inbox
    for key in DEFAULT_THRESHOLDS:
        s.thresholds[key] = max(0.0, _float(get("thresholds", key, str(DEFAULT_THRESHOLDS[key])), DEFAULT_THRESHOLDS[key]))
    for key in DEFAULT_WEIGHTS:
        s.weights[key] = max(0.0, _float(get("weights", key, str(DEFAULT_WEIGHTS[key])), DEFAULT_WEIGHTS[key]))
    for section in cp.sections():
        m = re.match(r"\s*(client|prospect)\s*:\s*(.+)$", section, flags=re.I)
        if m:
            sec = cp[section]
            s.clients.append(Client(
                name=m.group(2).strip(),
                domains=[d.lower().lstrip("@") for d in split_list(sec.get("email_domains", ""))],
                slack_channels=[c.lstrip("#") for c in split_list(sec.get("slack_channels", ""))],
                jira_projects=[p.upper() for p in split_list(sec.get("jira_projects", ""))],
                crm_ids=split_list(sec.get("crm_ids", "")),
                monthly_value=money(sec.get("monthly_value", "")),
                lead=sec.get("lead", "").strip(),
                renewal_date=parse_day(sec.get("renewal_date", "")),
                prospect=m.group(1).lower() == "prospect"))
            continue
        m = re.match(r"\s*connector\s*:\s*([a-z0-9_]+)$", section, flags=re.I)
        if m:
            s.connectors[m.group(1).lower()] = {k: v.strip() for k, v in cp[section].items()}
            continue
        m = re.match(r"\s*plugin\s*:\s*([A-Za-z0-9_]+)$", section, flags=re.I)
        if m:
            s.plugins[m.group(1)] = {k: v.strip() for k, v in cp[section].items()}
    return s


def update_ini(path: Path, section: str, values: Dict[str, Optional[str]]) -> None:
    """Sets keys in one section of settings.ini without disturbing comments or other sections.
    A value of None removes the key. Creates the section (and the file) if needed."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == f"[{section.lower()}]"), None)
    if start is None:
        add = [f"{k} = {v}" for k, v in values.items() if v is not None]
        if add:
            lines += ([""] if lines and lines[-1].strip() else []) + [f"[{section}]"] + add
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        body = lines[start + 1:end]
        done = set()
        new_body = []
        for ln in body:
            m = re.match(r"\s*([A-Za-z0-9_]+)\s*=", ln)
            if m and m.group(1) in values:
                key = m.group(1)
                if values[key] is not None and key not in done:
                    new_body.append(f"{key} = {values[key]}")
                done.add(key)
                continue
            new_body.append(ln)
        while new_body and not new_body[-1].strip():
            new_body.pop()
        new_body += [f"{k} = {v}" for k, v in values.items() if v is not None and k not in done]
        lines = lines[:start + 1] + new_body + ([""] if end < len(lines) else []) + lines[end:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\n".join(lines).rstrip("\n") + "\n").encode("utf-8"))
