"""What you did with each action: done, snoozed (until when) or dismissed. Stored locally only.

Done and dismissed actions stay hidden. Snoozed actions come back when the snooze ends.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, time
from pathlib import Path
from typing import Dict, Optional

from .models import add_working_days, iso, parse_dt

STATES = ("open", "done", "snoozed", "dismissed")


class ActionState:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data: Dict[str, dict] = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.data = {k: v for k, v in (raw.get("actions") or {}).items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self.data = {}

    def get(self, action_id: str, now: datetime) -> str:
        rec = self.data.get(action_id)
        if not rec:
            return "open"
        st = rec.get("state", "open")
        if st == "snoozed":
            until = parse_dt(rec.get("until"))
            if until is None or until <= now:
                return "open"
        return st if st in STATES else "open"

    def set(self, action_id: str, state: str, now: datetime, until: Optional[datetime] = None) -> None:
        if state not in STATES:
            raise ValueError(f"state must be one of {', '.join(STATES)}")
        with self._lock:
            if state == "open":
                self.data.pop(action_id, None)
            else:
                rec = {"state": state, "at": iso(now)}
                if state == "snoozed":
                    if until is None:  # default: back at 8:00 on the next working day
                        until = datetime.combine(add_working_days(now.date(), 1), time(8, 0), tzinfo=now.tzinfo)
                    rec["until"] = iso(until)
                self.data[action_id] = rec
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(json.dumps({"actions": self.data}, indent=2, sort_keys=True).encode("utf-8"))
        tmp.replace(self.path)

