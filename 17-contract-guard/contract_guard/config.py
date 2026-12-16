"""Settings: who you are, your playbook (the standards each contract is checked against) and where contracts come from.

Secrets never live here. They go to the .env file (readable only by you).
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "Contract Guard"
DEFAULT_PORT = 8717
TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
PLUGIN_DIR = TOOL_DIR / "connectors"
MY_DATA = TOOL_DIR / "my_data"
OUTPUT_ENV = "CONTRACT_GUARD_OUTPUT_DIR"  # evals only: write output somewhere temporary
DEMO_TODAY = date(2026, 11, 11)
STATIC_PAGES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css"}
SMOKE_PATHS = ("/api/status", "/api/contracts")

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

STANDARDS = {  # key: (label, unit, help)
    "liability_cap_months": ("Liability cap", "months of fees", "Your liability capped at the fees of this many months (or less)."),
    "payment_days": ("Payment terms", "days", "The longest payment terms you accept."),
    "termination_notice_days": ("Notice to end for convenience", "days", "The shortest notice the other side may give to end the contract."),
    "renewal_notice_days": ("Notice to stop a renewal", "days", "The longest notice needed to stop an auto-renewal."),
    "non_solicit_months": ("Non-solicitation", "months", "The longest no-hiring period you accept."),
    "warranty_days": ("Warranty", "days", "The longest free bug-fixing period you offer."),
}


@dataclass
class Settings:
    your_name: str = ""
    company: str = ""
    side: str = "supplier"
    symbol: str = "$"
    liability_cap_months: int = 12
    payment_days: int = 30
    renewal_notice_days: int = 60
    termination_notice_days: int = 30
    non_solicit_months: int = 12
    warranty_days: int = 90
    contracts_folder: Optional[Path] = None
    notion_pages: List[str] = field(default_factory=list)
    confluence_pages: List[str] = field(default_factory=list)
    connectors: List[str] = field(default_factory=list)
    model: str = "claude-sonnet-5-5"
    port: int = DEFAULT_PORT
    demo: bool = False

    def standards(self) -> Dict[str, int]:
        return {k: int(getattr(self, k)) for k in STANDARDS}


def demo_settings() -> Settings:
    return Settings(your_name="Jordan Ellis", company="Brightwork Studio", contracts_folder=DEMO_DIR / "contracts", demo=True)


def _path(value: str) -> Optional[Path]:
    value = (value or "").strip()
    if not value:
        return None
    p = Path(value).expanduser()
    return p if p.is_absolute() else TOOL_DIR / p


def _list(value: str) -> List[str]:
    return [x.strip() for x in (value or "").replace("\n", ",").split(",") if x.strip()]


def load_settings(path: Path) -> Settings:
    s = Settings(contracts_folder=MY_DATA / "contracts")
    if not path.is_file():
        return s
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.read(path, encoding="utf-8")

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default)

    s.your_name = get("you", "your_name").strip()
    s.company = get("you", "company").strip()
    side = get("you", "usual_side", "supplier").strip().lower()
    s.side = "customer" if side.startswith(("cust", "client", "buy")) else "supplier"
    s.symbol = get("you", "currency_symbol", "$").strip() or "$"
    for attr in STANDARDS:
        raw = "".join(ch for ch in get("standards", attr) if ch.isdigit())
        if raw:
            setattr(s, attr, int(raw))
    s.contracts_folder = _path(get("data", "contracts_folder", "my_data/contracts"))
    s.notion_pages = _list(get("data", "notion_pages"))
    s.confluence_pages = _list(get("data", "confluence_pages"))
    s.connectors = _list(get("data", "connectors"))
    s.model = get("analysis", "model", s.model).strip() or s.model
    try:
        s.port = int(get("app", "port", str(DEFAULT_PORT)))
    except ValueError:
        pass
    return s


def write_standards(values: Dict[str, int], path: Path) -> None:
    """Updates the [standards] section of settings.ini in place (creating it from the example if needed), keeping comments."""
    src = path if path.is_file() else TOOL_DIR / "settings.example.ini"
    lines = src.read_text(encoding="utf-8").splitlines() if src.is_file() else ["[standards]"]
    section, done, out = "", set(), []
    for line in lines:
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            section = st[1:-1]
        elif section == "standards" and "=" in st and not st.startswith("#"):
            key = st.split("=", 1)[0].strip()
            if key in values:
                line = f"{key} = {values[key]}"
                done.add(key)
        out.append(line)
    if "[standards]" not in [x.strip() for x in out]:
        out += ["", "[standards]"]
    idx = next(i for i, x in enumerate(out) if x.strip() == "[standards]")
    for key, value in values.items():
        if key not in done:
            out.insert(idx + 1, f"{key} = {value}")
    path.write_bytes(("\n".join(out) + "\n").encode("utf-8"))


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV, "").strip()
    return Path(env) if env else TOOL_DIR / "output"
