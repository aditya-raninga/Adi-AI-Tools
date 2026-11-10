"""File drop: any system that can export. CSV or JSON files (and .mbox email exports) in my_data/inbox/.

Start from the CSV templates in templates/: messages, tasks, deals and clients. JSON files hold a list
of records with "kind": "message", "task" or "deal" and the same column names.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from ..models import Client, money, parse_day, split_list
from .common import record_from_dict
from .gmail import read_mbox

ID = "files"
NAME = "File drop (CSV, JSON, mbox)"
FIELDS = [
    {"name": "folder", "label": "Inbox folder", "secret": False,
     "help": "Drop exports here: messages.csv, tasks.csv, deals.csv, clients.csv (see the templates), JSON lists, or .mbox email exports.",
     "where": "Leave blank for my_data/inbox inside this tool's folder. Download the templates from the Connect screen."},
]
SCOPES = ["Reads files you put in the inbox folder. Nothing else on your computer."]
KIND_BY_NAME = {"messages": "message", "tasks": "task", "deals": "deal"}


def needs() -> str:
    return ""


def folder(cfg: Dict[str, str]) -> Path:
    tool = Path(cfg.get("_tool_dir", "."))
    name = (cfg.get("folder") or "my_data/inbox").strip()
    p = Path(name).expanduser()
    return p if p.is_absolute() else tool / p


def _rows(path: Path) -> List[dict]:
    return list(csv.DictReader(path.read_text(encoding="utf-8-sig", errors="replace").splitlines()))


def _kind_for(path: Path) -> str:
    stem = path.stem.lower()
    return next((k for name, k in KIND_BY_NAME.items() if name in stem), "")


def load_clients(path: Path) -> List[Client]:
    """clients.csv in the inbox adds to (never replaces) the clients in settings.ini."""
    out: List[Client] = []
    target = path / "clients.csv"
    if not target.is_file():
        return out
    for row in _rows(target):
        name = (row.get("client") or row.get("name") or "").strip()
        if not name:
            continue
        out.append(Client(name=name, domains=[d.lower().lstrip("@") for d in split_list(row.get("email_domains", ""))],
                          slack_channels=[c.lstrip("#") for c in split_list(row.get("slack_channels", ""))],
                          jira_projects=[p.upper() for p in split_list(row.get("jira_projects", ""))], crm_ids=split_list(row.get("crm_ids", "")),
                          monthly_value=money(row.get("monthly_value")), lead=(row.get("lead") or "").strip(),
                          renewal_date=parse_day(row.get("renewal_date")), prospect=(row.get("prospect") or "").strip().lower() in ("yes", "true", "1")))
    return out


def fetch(cfg: Dict[str, str], clients: List[Client], since: datetime) -> List[object]:
    base = folder(cfg)
    if not base.is_dir():
        return []
    out: List[object] = []
    team = [d for d in (cfg.get("_email_domains") or "").split(",") if d]
    for path in sorted(base.iterdir()):
        suffix = path.suffix.lower()
        if suffix == ".csv" and path.stem.lower() != "clients":
            kind = _kind_for(path)
            for i, row in enumerate(_rows(path)):
                rec = record_from_dict({"kind": kind, **row}, "files", clients, f"{path.stem}:{i + 1}")
                if rec is not None:
                    out.append(rec)
        elif suffix == ".json":
            items = json.loads(path.read_text(encoding="utf-8"))
            for i, d in enumerate(items if isinstance(items, list) else []):
                if isinstance(d, dict):
                    rec = record_from_dict(d, "files", clients, f"{path.stem}:{i + 1}")
                    if rec is not None:
                        out.append(rec)
        elif suffix == ".mbox":
            out.extend(read_mbox(path, clients, team, cfg.get("_user_email", ""), since))
    return [r for r in out if getattr(r, "when", since) >= since]


def from_fixture(path: Path, clients: List[Client], since: datetime, cfg: Dict[str, str]) -> List[object]:
    return fetch({**cfg, "folder": str(path)}, clients, since)


def test(cfg: Dict[str, str]) -> Tuple[bool, str]:
    base = folder(cfg)
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, f"Could not create the folder: {exc}."
    found = [p.name for p in sorted(base.iterdir()) if p.suffix.lower() in (".csv", ".json", ".mbox")]
    shown = cfg.get("folder") or "my_data/inbox"
    if not found:
        return True, f"Watching {shown}. It is empty for now: drop CSV, JSON or .mbox exports there, then press Refresh."
    return True, f"Watching {shown}: {len(found)} file(s) ({', '.join(found[:5])}{'...' if len(found) > 5 else ''})."
