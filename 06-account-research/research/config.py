"""Paths, the demo clock, model prices and settings.ini. Secrets never live here."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "RESEARCH_OUTPUT_DIR"  # evals only
DEMO_TODAY = date(2026, 11, 10)
APP_NAME = "Account Research"
TOKEN_HEADER = "X-Session-Token"

MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    your_name: str = ""
    company: str = ""
    what_you_sell: str = ""
    port: int = 8765
    model: str = "claude-sonnet-5-5"
    cache_days: int = 7
    max_pages: int = 12


def output_dir() -> Path:
    override = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(override) if override else TOOL_DIR / "output"


def demo_settings() -> Settings:
    return Settings(your_name="Aditya", company="Brightwork Studio",
                    what_you_sell="Product design and engineering for client portals and internal tools")


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    g = lambda s, k, d="": cp.get(s, k, fallback=d).strip()  # noqa: E731
    s = Settings(your_name=g("you", "name"), company=g("you", "company"), what_you_sell=g("you", "what_you_sell"))
    try:
        s.port = int(g("server", "port", "8765"))
        s.cache_days = max(0, int(g("research", "cache_days", "7")))
        s.max_pages = max(1, min(30, int(g("research", "max_pages", "12"))))
    except ValueError:
        pass
    s.model = g("ai", "model", s.model) or s.model
    return s
