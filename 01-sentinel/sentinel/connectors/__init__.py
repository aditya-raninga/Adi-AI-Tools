"""Built-in, read-only connectors. Each exposes ID, NAME, FIELDS, SCOPES, needs(), test(cfg) and fetch(cfg, clients, since)."""
from __future__ import annotations

from . import files, gmail, hubspot, jira, salesforce, slack

BUILTIN = [slack, gmail, jira, salesforce, hubspot, files]
BY_ID = {m.ID: m for m in BUILTIN}
