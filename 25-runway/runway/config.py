from __future__ import annotations

import configparser
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

TOOL_DIR = Path(__file__).resolve().parent.parent
DEMO_DIR = TOOL_DIR / "demo_data"
DEMO_AS_OF = date(2026, 10, 30)
SETTINGS_FILE = TOOL_DIR / "settings.ini"
MY_DATA = TOOL_DIR / "my_data"

# Prices per million tokens (input, output), used only for the cost estimate.
MODEL_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


@dataclass
class Settings:
    currency: str = "USD"
    symbol: str = "$"
    cash_buffer: Optional[float] = None  # None = one month of fixed costs
    cash_in_bank: Optional[float] = None  # the last balance you entered
    cash_as_of: Optional[date] = None
    payment_terms_days: int = 30
    weeks: int = 13
    uncollected_after_days: int = 90
    history_months: int = 12
    fx: Dict[str, float] = field(default_factory=dict)  # 1 unit of this currency = x of the main currency
    invoices_folder: Optional[Path] = None
    expenses_file: Optional[Path] = None
    payroll_folder: Optional[Path] = None
    schedule_file: Optional[Path] = None
    pipeline_file: Optional[Path] = None
    clients_file: Optional[Path] = None
    sentiment_file: str = "auto"  # auto, none, or a path to a client health scores CSV (client, status, score)
    date_order: str = "MDY"
    accounting: str = "none"  # none, xero, quickbooks, freshbooks
    read_bills: bool = True
    read_bank_balance: bool = True
    stripe: bool = False
    crm: str = "none"  # none, hubspot, pipedrive
    custom_connectors: List[str] = field(default_factory=list)
    your_name: str = ""
    your_company: str = ""
    final_mentions_late_fees: bool = False
    late_fee_text: str = ""
    final_mentions_pausing_work: bool = False
    model: str = "claude-sonnet-5-5"
    max_cost_usd: float = 1.00
    as_of: Optional[date] = None
    demo: bool = False


def demo_settings() -> Settings:
    return Settings(
        invoices_folder=DEMO_DIR / "invoices",
        expenses_file=DEMO_DIR / "expenses.csv",
        payroll_folder=DEMO_DIR / "payroll",
        schedule_file=DEMO_DIR / "schedule.csv",
        clients_file=DEMO_DIR / "clients.csv",
        sentiment_file=str(DEMO_DIR / "sentiment_scores.csv"),
        accounting="xero", stripe=True, crm="hubspot",
        fx={"GBP": 1.27},
        your_name="Jordan Ellis", your_company="Brightwork Studio",
        as_of=DEMO_AS_OF, demo=True,
    )


def _path(value: str) -> Optional[Path]:
    value = (value or "").strip()
    if not value:
        return None
    p = Path(value).expanduser()
    return p if p.is_absolute() else TOOL_DIR / p


def _yes(value: str) -> bool:
    return (value or "").strip().lower() in {"yes", "y", "true", "1", "on"}


def parse_amount(value: str) -> Optional[float]:
    text = "".join(ch for ch in (value or "") if ch.isdigit() or ch in ".-")
    try:
        return float(text) if text not in ("", "-", ".") else None
    except ValueError:
        return None


def load_settings(path: Path) -> Settings:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    cp.optionxform = str  # keep currency codes in [fx] as written
    cp.read(path, encoding="utf-8")

    def get(section: str, key: str, default: str = "") -> str:
        return cp.get(section, key, fallback=default)

    s = Settings()
    s.currency = get("money", "currency", "USD").strip().upper() or "USD"
    s.symbol = get("money", "symbol", "$").strip() or "$"
    s.cash_buffer = parse_amount(get("money", "cash_buffer"))
    s.cash_in_bank = parse_amount(get("money", "cash_in_bank"))
    try:
        s.cash_as_of = date.fromisoformat(get("money", "cash_as_of").strip())
    except ValueError:
        pass
    for attr, sec, key, lo, hi in (("payment_terms_days", "money", "default_payment_terms_days", 0, 180),
                                   ("uncollected_after_days", "forecast", "treat_as_uncollected_after_days_overdue", 30, 365),
                                   ("weeks", "forecast", "weeks", 4, 26),
                                   ("history_months", "forecast", "learn_from_months", 3, 36)):
        try:
            setattr(s, attr, max(lo, min(hi, int(get(sec, key, str(getattr(s, attr))).strip()))))
        except ValueError:
            pass
    if cp.has_section("fx"):
        for code, value in cp.items("fx"):
            rate = parse_amount(value)
            if rate and rate > 0 and len(code.strip()) == 3:
                s.fx[code.strip().upper()] = rate
    s.invoices_folder = _path(get("data", "invoices_folder", "my_data/invoices"))
    s.expenses_file = _path(get("data", "expenses_file", "my_data/expenses.csv"))
    s.payroll_folder = _path(get("data", "payroll_folder", "my_data/payroll"))
    s.schedule_file = _path(get("data", "schedule_file", "my_data/schedule.csv"))
    s.pipeline_file = _path(get("data", "pipeline_file", "my_data/pipeline.csv"))
    s.clients_file = _path(get("data", "clients_file", "my_data/clients.csv"))
    s.sentiment_file = get("data", "sentiment_scores", "auto").strip() or "auto"
    s.date_order = get("data", "date_order", "MDY").strip().upper() or "MDY"
    s.accounting = get("accounting", "connect", "none").strip().lower() or "none"
    s.read_bills = _yes(get("accounting", "read_bills", "yes"))
    s.read_bank_balance = _yes(get("accounting", "read_bank_balance", "yes"))
    s.stripe = _yes(get("stripe", "connect", "no"))
    s.crm = get("crm", "connect", "none").strip().lower() or "none"
    s.custom_connectors = [c.strip() for c in get("custom", "connectors").replace(";", ",").split(",") if c.strip()]
    s.your_name = get("reminders", "your_name").strip()
    s.your_company = get("reminders", "your_company").strip()
    s.final_mentions_late_fees = _yes(get("reminders", "final_reminder_mentions_late_fees", "no"))
    s.late_fee_text = get("reminders", "late_fee_terms").strip()
    s.final_mentions_pausing_work = _yes(get("reminders", "final_reminder_mentions_pausing_work", "no"))
    s.model = get("analysis", "model", s.model).strip() or s.model
    try:
        s.max_cost_usd = float(get("analysis", "max_cost_usd", "1.00"))
    except ValueError:
        pass
    return s


def write_settings(values: dict, path: Path = SETTINGS_FILE) -> None:
    """Updates settings.ini in place (creating it from the example if needed), keeping comments."""
    lines = (path if path.is_file() else TOOL_DIR / "settings.example.ini").read_text(encoding="utf-8").splitlines()
    section, done, out = "", set(), []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
        elif "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if (section, key) in values:
                line = f"{key} = {values[(section, key)]}"
                done.add((section, key))
        out.append(line)
    for (section, key), value in values.items():
        if (section, key) in done:
            continue
        header = next((i for i, l in enumerate(out) if l.strip() == f"[{section}]"), None)
        if header is None:
            out += ["", f"[{section}]", f"{key} = {value}"]
        else:
            out.insert(header + 1, f"{key} = {value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- the v2 web app
import os  # noqa: E402

WEB_DIR = TOOL_DIR / "web"
TEMPLATES_DIR = TOOL_DIR / "templates"
OUTPUT_ENV = "RUNWAY_OUTPUT_DIR"  # evals only: write output somewhere temporary
APP_NAME = "Runway"
DEFAULT_PORT = 8773


def output_dir() -> Path:
    env = os.environ.get(OUTPUT_ENV)
    return Path(env) if env else TOOL_DIR / "output"


def server_port(path: Path) -> int:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
    if path.is_file():
        cp.read(path, encoding="utf-8")
    try:
        return int(cp.get("server", "port", fallback=str(DEFAULT_PORT)))
    except ValueError:
        return DEFAULT_PORT
