# Add your own system

Sentinel reads Slack, Gmail, Jira, Salesforce, HubSpot and a CSV/JSON file drop out of the box. For anything else, either:

1. **Export and drop.** Put CSV or JSON exports in `my_data/inbox/` using the templates in `templates/` (messages, tasks, deals, clients), then press Refresh.
2. **Write a small connector.** Copy `example_connector.py` in this folder to a new name, for example `my_system.py`, and edit it. Sentinel runs every `.py` file here on each refresh, except files whose names start with `example` or `_`.

A connector needs two things:

- `NAME`: the name shown on the Connect screen.
- `fetch(settings, since)`: returns a list of dicts. `settings` is the `[plugin:my_system]` section of `settings.ini` (put addresses there; put secrets in `.env` and read them yourself). `since` is a timezone-aware datetime: return records from then on.

Each dict has `"kind"` and the fields for that kind. `client` must match a client name in `settings.ini`.

| kind | required | optional |
|---|---|---|
| `message` | `client`, `when`, `text` | `id`, `sender`, `side` (`client` or `team`), `subject`, `thread`, `to_me` (yes/no), `replied` (yes/no), `url` |
| `task` | `client`, `title` | `id`, `key`, `status`, `type` (task, bug, case, invoice...), `due`, `assignee`, `estimate`, `sprint`, `sprint_end`, `blocked`, `done`, `updated`, `created`, `url`, `description` |
| `deal` | `client`, `name` | `id`, `stage`, `amount`, `close_date`, `close_date_history` (dates separated by `;`), `last_activity`, `stage_since`, `owner`, `status` (open, won, lost), `deal_kind` (new, renewal), `url`, `notes` |

Dates can be `YYYY-MM-DD` or ISO date-times. Records for unknown clients are skipped and counted on the Connect screen.

Keep connectors read-only. Sentinel's promise is that it never sends, posts, changes or deletes anything.
