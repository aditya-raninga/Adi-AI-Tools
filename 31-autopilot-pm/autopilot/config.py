"""Paths, settings (settings.ini) and the weekly cadence definitions."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

APP_NAME = "Autopilot PM"
TOOL_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = TOOL_DIR.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "AUTOPILOT_OUTPUT_DIR"
SIBLINGS_ENV = "AUTOPILOT_SIBLINGS_DIR"  # evals only: look for sibling tools somewhere else

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Each cadence: what it is for, the words that make a sibling tool relevant, and the question it asks siblings that take one.
CADENCES: Dict[str, dict] = {
    "monday": {
        "title": "Monday plan", "when": "Mondays 09:00",
        "goal": "Set the week's priorities: what needs doing first, who has capacity, which issues and milestones matter this week.",
        "keywords": ["next steps", "priorit", "plan", "workload", "capacity", "cycle", "issues", "milestone", "schedule", "follow", "action",
                     "support", "overview", "thread", "inbox"],
        "question": "What are the most important things to get done this week?",
    },
    "midweek": {
        "title": "Mid-week risk sweep", "when": "Wednesdays 13:00",
        "goal": "Sweep every system for risk: alerts, blockers, stalled deals, margin leaks, scope creep, escalations and bottlenecks.",
        "keywords": ["risk", "alert", "blocked", "stall", "leak", "scope", "escalat", "bottleneck", "overdue", "health", "flag", "churn",
                     "rework", "upcoming", "renewal", "critical"],
        "question": "What are the biggest risks right now?",
    },
    "friday": {
        "title": "Friday report", "when": "Fridays 15:00",
        "goal": "Report the week: delivery metrics, portfolio and account health, forecast, roadmap and what changed.",
        "keywords": ["report", "dora", "metric", "portfolio", "forecast", "roadmap", "trend", "briefing", "summary", "projects",
                     "invoice", "timesheet", "health", "overview"],
        "question": "What happened this week and what should the client hear about?",
    },
}


@dataclass
class Settings:
    port: int = 8773
    model: str = "claude-sonnet-5-5"
    siblings_dir: Path = REPO_DIR
    max_siblings: int = 8
    call_timeout: float = 120.0
    include: List[str] = field(default_factory=list)  # folder names to use; empty = every sibling found
    exclude: List[str] = field(default_factory=list)


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    s = Settings()

    def get(sec: str, key: str, default: str = "") -> str:
        return cp.get(sec, key, fallback=default).strip()

    try:
        s.port = int(get("server", "port", "8773"))
        s.max_siblings = max(1, int(get("autopilot", "max_siblings", "8")))
        s.call_timeout = max(5.0, float(get("autopilot", "call_timeout_seconds", "120")))
    except ValueError:
        pass
    s.model = get("ai", "model", s.model) or s.model
    s.include = [x.strip() for x in get("autopilot", "include").split(",") if x.strip()]
    s.exclude = [x.strip() for x in get("autopilot", "exclude").split(",") if x.strip()]
    override = os.environ.get(SIBLINGS_ENV, "").strip() or get("autopilot", "siblings_dir")
    if override:
        s.siblings_dir = Path(override).expanduser()
    return s
