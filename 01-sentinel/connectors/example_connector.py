"""Template for your own Sentinel connector. Copy this file to a new name (for example my_system.py) and edit it.

Files whose names start with "example" are not run, so this template is safe to keep here.
See README.md in this folder for every field.
"""
from datetime import datetime, timedelta, timezone

NAME = "My system"


def fetch(settings, since):
    """Return a list of dicts. settings is the [plugin:<file name>] section of settings.ini.
    Read only: never send, post, change or delete anything."""
    now = datetime.now(timezone.utc)
    return [
        {"kind": "message", "id": "m1", "client": "Example Client Co", "when": (now - timedelta(days=3)).isoformat(),
         "sender": "Jane Client", "side": "client", "subject": "Timeline", "text": "Can you send the revised timeline?",
         "to_me": "yes", "replied": "no"},
        {"kind": "task", "id": "t1", "client": "Example Client Co", "key": "EX-1", "title": "Draft the Q1 plan",
         "status": "Open", "due": (now - timedelta(days=1)).date().isoformat(), "assignee": "Sam"},
        {"kind": "deal", "id": "d1", "client": "Example Client Co", "name": "Phase 2", "stage": "Proposal", "amount": 48000,
         "close_date": (now + timedelta(days=10)).date().isoformat(), "last_activity": (now - timedelta(days=9)).date().isoformat()},
    ]
