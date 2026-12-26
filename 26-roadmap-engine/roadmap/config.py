"""Paths, settings (settings.ini) and prices. Secrets never live here: they go to the .env file (readable only by you)."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict

APP_NAME = "Roadmap Engine"
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "ROADMAP_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_TODAY = "2026-11-11"

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

LANES = ["now", "next", "later", "shipped"]


@dataclass
class Settings:
    product: str = "Your product"
    port: int = 8765
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    capacity: Dict[str, float] = field(default_factory=lambda: {"now": 12.0, "next": 16.0, "later": 0.0})  # person-weeks; 0 = no limit
    jira: Dict[str, str] = field(default_factory=dict)


def output_dir() -> Path:
    return Path(os.environ.get(OUTPUT_ENV) or (TOOL_DIR / "output"))


def load_settings(path: Path) -> Settings:
    s = Settings()
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    s.product = cp.get("product", "name", fallback=s.product).strip() or s.product
    s.port = cp.getint("server", "port", fallback=s.port)
    s.model = cp.get("ai", "model", fallback=s.model).strip() or s.model
    s.max_cost_usd = cp.getfloat("ai", "max_cost_usd", fallback=s.max_cost_usd)
    for lane in ("now", "next", "later"):
        s.capacity[lane] = cp.getfloat("roadmap", f"{lane}_capacity_weeks", fallback=s.capacity[lane])
    if cp.has_section("jira"):
        s.jira = {k: v.strip() for k, v in cp.items("jira")}
    return s


def demo_settings() -> Settings:
    return Settings(product="Brightwork Client Hub")


def save_jira(path: Path, values: Dict[str, str]) -> None:
    """Keeps every other line of settings.ini; replaces only the [jira] section's non-secret values."""
    cp = configparser.ConfigParser(interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    if not cp.has_section("jira"):
        cp.add_section("jira")
    for k, v in values.items():
        cp.set("jira", k, v)
    with open(path, "w", encoding="utf-8") as f:
        cp.write(f)
