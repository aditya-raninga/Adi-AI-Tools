"""Your own systems: any .py file in the connectors/ folder that exposes NAME and fetch(settings, since).

fetch returns a list of dicts with "kind" ("message", "task" or "deal") and the normalised fields
(see connectors/README.md). settings is the [plugin:<file name>] section of settings.ini.
Files starting with "example" or "_" are templates and are not run.
"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from ..models import Client
from .common import record_from_dict


def discover(folder: Path) -> List[Tuple[str, Path]]:
    if not folder.is_dir():
        return []
    return [(p.stem, p) for p in sorted(folder.glob("*.py")) if not p.name.startswith(("_", "example"))]


def load(path: Path):
    spec = importlib.util.spec_from_file_location(f"sentinel_plugin_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    if not callable(getattr(module, "fetch", None)):
        raise ValueError("it has no fetch(settings, since) function")
    return module


def run(pid: str, path: Path, settings: Dict[str, str], clients: List[Client], since: datetime) -> Tuple[str, List[object], str]:
    """(display name, records, detail). Errors become the detail, never a crash."""
    try:
        module = load(path)
    except Exception as exc:
        return pid, [], f"Could not load {path.name}: {type(exc).__name__}: {exc}"
    name = str(getattr(module, "NAME", pid))
    try:
        items = module.fetch(dict(settings), since) or []
    except Exception as exc:
        return name, [], f"fetch() failed: {type(exc).__name__}: {exc}"
    out: List[object] = []
    skipped = 0
    for i, d in enumerate(items):
        rec = record_from_dict(d, "plugin", clients, f"{pid}:{d.get('id', i) if isinstance(d, dict) else i}") if isinstance(d, dict) else None
        if rec is None:
            skipped += 1
            continue
        rec.id = f"plugin:{pid}:{rec.id.split(':', 1)[1]}"
        out.append(rec)
    detail = f"{len(out)} record(s) read" + (f"; {skipped} skipped (unknown client or missing fields)" if skipped else "")
    return name, out, detail
